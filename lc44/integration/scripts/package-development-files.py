#!/usr/bin/env python3
"""Apply a pinned file delta to existing development images; host only.

Reuse the established inventory, filesystem and AVB implementations. Preserve
parent images, metadata, unrelated descriptors, failure logs and rollback inputs.
This packages files only: it never accesses a phone or authorizes installation.
"""
import argparse
import copy
import datetime
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess

R = Path(__file__).resolve().parents[1]


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('spec', type=Path)
    args = ap.parse_args()
    spec_path = args.spec.resolve()
    spec = json.loads(spec_path.read_text())
    out = R / 'scratch' / spec['name']
    manifest = R / 'manifests' / (spec['name'] + '.json')
    require(not out.exists() and not manifest.exists(), 'Preserve existing outputs')
    require(re.fullmatch(r'lc[0-9]+-[a-z0-9-]+', spec['name']), 'Invalid output name')
    peak = spec.get('max_generated_bytes', 6 << 30)
    require(type(peak) is int and peak > 0, 'Explicit positive allocation budget')
    require(shutil.disk_usage(R).free > (15 << 30) + peak, 'Peak allocation plus15GiB reserve')
    s = runpy.run_path(str(R / 'scripts/sign-integration-candidate.py'))
    h = runpy.run_path(str(R / 'scripts/build-vendor-integration.py'))
    sha, parse, avb, a = [s[k] for k in ('sha', 'parse', 'avb', 'a')]
    parent_path = R / spec['parent']
    parent = json.loads(parent_path.read_text())
    parent_images = copy.deepcopy(parent['images'])
    additions = spec.get('additional_images', {})
    require(set(additions) <= {'product'}, 'Only original product may extend parent image scope')
    for name, row in additions.items():
        require(name not in parent_images, 'Do not replace an inherited image')
        original = s['BASE'] / (name + '.img')
        require((R / row['path']).resolve() == original.resolve() and
                original.stat().st_size == row['partition_bytes'] and sha(original) == row['sha256'],
                'Additional image must be the verified original product')
        parent_images[name] = row
    pins = {str(spec_path.relative_to(R)): sha(spec_path),
            spec['parent']: sha(parent_path),
            str(Path(__file__).relative_to(R)): sha(Path(__file__))}
    pins.update(spec['inputs_sha256'])
    for tool, digest in s['TOOLS'].items():
        pins[str(tool)] = digest
    for path in ['scripts/sign-integration-candidate.py', 'scripts/build-vendor-integration.py']:
        pins[path] = sha(R / path)
    for path, digest in pins.items():
        require(sha(R / path) == digest, 'Input drift: ' + path)
    changed = set(spec['changes'])
    require(bool(changed) and changed <= {'system', 'vendor', 'product'}, 'Reviewed logical file deltas only')
    require(changed <= parent_images.keys(), 'Missing parent image identity')
    child_for = {name: 'vbmeta_vendor' if name == 'vendor' else 'vbmeta_system' for name in changed}
    changed_children = set(child_for.values())
    out.mkdir()
    save(out / 'status.json', {'status': 'started-host-only', 'spec': str(spec_path)})
    signed = out / 'signed'
    signed.mkdir()

    def run(command, name):
        return h['run'](command, out / name)

    for name, changes in spec['changes'].items():
        old = R / parent_images[name]['path']
        child = R / parent_images[child_for[name]]['path']
        inventory_path = R / spec['inventories'][name]
        require(str(inventory_path.relative_to(R)) in pins, 'Inventory must be pinned')
        baseline = json.loads(inventory_path.read_text())
        expected = copy.deepcopy(baseline)
        desc = next(d for d in parse(child)[2]
                    if isinstance(d, a.AvbHashtreeDescriptor) and d.partition_name == name)
        image = signed / (name + '.img')
        shutil.copyfile(old, image)
        with image.open('r+b') as stream:
            stream.truncate(desc.image_size)
        # debugfs parses an unprefixed integer as a date string. Hex is epoch seconds.
        commands = ['set_current_time ' + hex(h['EPOCH'])]
        targets = set()
        for i, change in enumerate(changes):
            target, source = change['target'], R / change['source']
            require(target not in targets and target.startswith('/') and '..' not in Path(target).parts,
                    'Invalid/duplicate target')
            require(change['source'] in pins, 'Payload must be pinned')
            targets.add(target)
            require(str(Path(target).parent) in baseline, 'New directories are outside this contract')
            row = copy.deepcopy(baseline.get(target, baseline[change.get('metadata_from', target)]))
            require(row['nlink'] == 1 and row['type'] == 0o100000, 'Regular single-link payload only')
            if target in baseline:
                dumped = out / f'{name}-preimage-{i}'
                run(['/usr/sbin/debugfs', '-R', f'dump {target} {dumped}', old], f'{name}-dump-{i}.log')
                require(sha(dumped) == row['sha256'], 'Preimage/inventory mismatch')
                commands.append('rm ' + target)
            row.update(size=source.stat().st_size, sha256=sha(source))
            expected[target] = row
            commands.extend([f'write {source} {target}', f'sif {target} mode 0{row["type"] | row["mode"]:o}',
                             f'sif {target} uid {row["uid"]}', f'sif {target} gid {row["gid"]}'])
            for j, (key, value) in enumerate(row['xattrs'].items()):
                attr = out / f'{name}-xattr-{i}-{j}'
                attr.write_bytes(bytes.fromhex(value))
                commands.append(f'ea_set -f {attr} {target} {key}')
        for i, path in enumerate(sorted(targets | {str(Path(t).parent) for t in targets})):
            row = expected[path]
            for field in ['mtime', 'atime', 'ctime']:
                seconds, ns = divmod(row[field + '_ns'], 10**9)
                commands.extend([f'sif {path} {field} {hex(seconds & 0xffffffff)}',
                                 f'sif {path} {field}_extra {hex((ns << 2) | ((seconds >> 32) & 3))}'])
            birth_path = path if path in baseline else next(c['metadata_from'] for c in changes if c['target'] == path)
            info = run(['/usr/sbin/debugfs', '-R', 'stat ' + birth_path, old], f'{name}-birth-{i}.log')
            birth = re.search(r'crtime: (0x[0-9a-f]+):([0-9a-f]+)', info)
            require(birth, 'Missing original birth fields')
            commands.extend([f'sif {path} crtime {birth[1]}', f'sif {path} crtime_extra 0x{birth[2]}'])
        batch = out / (name + '-debugfs.commands')
        batch.write_text('\n'.join(commands) + '\n')
        log = run(['/usr/sbin/debugfs', '-w', '-f', batch, image], name + '-debugfs.log')
        require(not re.search(r'Could not|not found|No space|Usage:|File exists|error|while ', log, re.I), 'debugfs failure')
        run(['/usr/sbin/e2fsck', '-fn', image], name + '-fsck.log')
        mount = out / (name + '-readonly')
        mount.mkdir()
        actual_path = out / (name + '-inventory.json')
        code = "import runpy,json,pathlib,sys;m=runpy.run_path(sys.argv[1]);x=m['readback'](pathlib.Path(sys.argv[2]),pathlib.Path(sys.argv[3]));pathlib.Path(sys.argv[4]).write_text(json.dumps(x))"
        run(['sudo', '-n', 'python3', '-c', code, R / 'scripts/build-vendor-integration.py', image, mount, actual_path], name + '-inventory.log')
        actual = json.loads(actual_path.read_text())
        diff = [p for p in sorted(expected.keys() | actual.keys()) if expected.get(p) != actual.get(p)]
        save(out / (name + '-diff.json'), diff)
        require(not diff, 'Unexpected filesystem delta: ' + str(diff[:5]))
        avb('add_hashtree_footer', '--image', image, '--partition_name', name,
            '--partition_size', parent_images[name]['partition_bytes'], '--hash_algorithm', desc.hash_algorithm,
            '--salt', desc.salt.hex(), '--block_size', desc.data_block_size, '--fec_num_roots', desc.fec_num_roots,
            *s['prop_args'](old), log=out / (name + '-hashtree.log'))
    for name, row in parent_images.items():
        if name not in changed | changed_children:
            (signed / (name + '.img')).symlink_to(R / row['path'])
    for name in ['system_ext', 'product']:
        if not (signed / (name + '.img')).exists():
            (signed / (name + '.img')).symlink_to(s['BASE'] / (name + '.img'))
    for name, includes, key in [('system', ['product', 'system', 'system_ext'], s['AERA'] / 'external/avb/test/data/testkey_rsa2048.pem'),
                                ('vendor', ['vendor'], s['KEY'])]:
        child_name = 'vbmeta_' + name
        if child_name not in changed_children:
            continue
        old = R / parent_images[child_name]['path']
        head = parse(old)[1]
        child = signed / ('vbmeta_' + name + '.img')
        avb('make_vbmeta_image', '--output', child, '--algorithm', 'SHA256_RSA2048', '--key', key,
            '--flags', head.flags, '--rollback_index', head.rollback_index,
            '--rollback_index_location', head.rollback_index_location,
            *[v for n in includes for v in ['--include_descriptors_from_image', signed / (n + '.img')]],
            log=out / (name + '-sign.log'), sign=True)
        subprocess.run(['sudo', '-n', 'chown', f'{os.getuid()}:{os.getgid()}', str(child)], check=True)
        s['header_contract'](old, child, algorithm=1)
        s['copy_pad'](child, signed / ('vbmeta_' + name + '.padded.img'), parent_images[child_name]['partition_bytes'])
        oldds, newds = parse(old)[2], parse(child)[2]
        affected = changed & set(includes)
        require([d.encode() for d in oldds if getattr(d, 'partition_name', None) not in affected] ==
                [d.encode() for d in newds if getattr(d, 'partition_name', None) not in affected], 'Unrelated descriptor drift')
        for member in affected:
            before = next(d for d in oldds if isinstance(d, a.AvbHashtreeDescriptor) and d.partition_name == member)
            after = next(d for d in newds if isinstance(d, a.AvbHashtreeDescriptor) and d.partition_name == member)
            for field in ['image_size', 'tree_offset', 'tree_size', 'data_block_size', 'hash_block_size',
                          'fec_num_roots', 'fec_offset', 'fec_size', 'hash_algorithm', 'partition_name', 'salt', 'flags']:
                require(getattr(before, field) == getattr(after, field), 'Descriptor drift: ' + field)
    public = R / 'scratch/lc20-watchdog-handoff-20261212-r2/signed/development-public.avbpubkey'
    require(sha(public) == s['PUBLIC_SHA'], 'Signer identity')
    avb('verify_image', '--image', signed / 'vbmeta.img', '--follow_chain_partitions',
        '--expected_chain_partition', 'vbmeta_system:2:' + str(s['BASE'] / 'vbmeta_system.avbpubkey'),
        '--expected_chain_partition', 'vbmeta_vendor:3:' + str(public), log=out / 'recursive-AVB.log')
    images = copy.deepcopy(parent_images)
    updated_images = sorted(changed | changed_children)
    for name in updated_images:
        path = signed / (name + ('.padded.img' if name.startswith('vbmeta_') else '.img'))
        images[name] = {'path': str(path.relative_to(R)), 'partition_bytes': path.stat().st_size, 'sha256': sha(path)}
    for path, digest in pins.items():
        require(sha(R / path) == digest, 'Input drift: ' + path)
    result = dict(schema=1, name=spec['name'], created_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  parent=spec['parent'], status='signed-offline-validated-runtime-unaccepted', images=images,
                  inputs_sha256=pins, changed_filesystem_paths=spec['changes'],
                  only_changed_images=updated_images,
                  original_metadata_preserved=True, full_filesystem_inventory_passed=True,
                  fsck_readonly_passed=True, recursive_AVB=True, root_vbmeta_byte_identical=True,
                  new_kernel_or_module_build=spec.get('new_kernel_or_module_build', True), installation_authorized=False, boot_authorized=False,
                  hardware_verified=False, full_LOS24_verified=False, expected_peak_generated_bytes=peak,
                  reserve_bytes=15 << 30, runtime_scope=spec['runtime_scope'], limitations=spec['limitations'],
                  validation_reused='Parent unchanged images, inventories, linker availability and negative controls',
                  retention='Keep parent, failure evidence, rollback and protected generations; no cleanup')
    save(manifest, result)
    save(out / 'status.json', {'status': 'completed-host-only', 'manifest': str(manifest.relative_to(R))})
    print('PASS host-only candidate:', manifest.relative_to(R))


if __name__ == '__main__':
    main()
