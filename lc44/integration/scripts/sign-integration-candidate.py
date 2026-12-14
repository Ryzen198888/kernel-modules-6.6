#!/usr/bin/env python3
"""Create reproducible development-signed offline images; never install/admit.

Only avbtool is elevated, only for the established external signer operation.
Private key bytes are never opened, copied, hashed or printed by this script.
"""
from pathlib import Path
import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
AERA = Path('/home/justablock/Dev/android/recovery_workspace/AERA_16.0')
AVB = AERA / 'external/avb/avbtool.py'
FEC = AERA / 'out/host/linux-x86/bin/fec'
KEY = ROOT.parent / 'coloros15-lancelot/work/direct8-v11/avb/DEVELOPMENT_TEST_KEY_NOT_TRUSTED.pem'
PUBLIC_SHA = '462a488e7978b4be935eab945c317c24edc4756164f0d46ad6d3d10e680da511'
TOOLS = {AVB: 'e5a664a38db623da00f080219bc0ee60a640a9dc4a872803616fae4938ac749b',
         FEC: '94945191731e284f5b52e44e034e6c24aae6862356b0d422791461cf8d958e18'}
BASE = ROOT / 'scratch/lineage24-20261205'


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path, obj):
    Path(path).write_text(json.dumps(obj, indent=2, sort_keys=True) + '\n')


spec = importlib.util.spec_from_file_location('integration_avb', AVB)
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)


def parse(path):
    return a.Avb()._parse_image(a.ImageHandler(str(path), read_only=True))


def avb(*args, log, sign=False, expect_failure=False):
    command = [sys.executable, str(AVB), *map(str, args)]
    if sign and os.geteuid() != 0:
        command = ['sudo', '-n', *command]
    env = dict(os.environ, PATH=str(FEC.parent) + ':' + os.environ.get('PATH', ''))
    result = subprocess.run(command, env=env, capture_output=True)
    Path(log).write_bytes(result.stdout + result.stderr)
    if (result.returncode != 0) != expect_failure:
        raise RuntimeError('Unexpected avbtool result; see ' + str(log))
    return result.stdout.decode().strip()


def props(path):
    return [d for d in parse(path)[2] if isinstance(d, a.AvbPropertyDescriptor)]


def prop_args(path):
    return [v for d in props(path) for v in ['--prop', d.key + ':' + d.value.decode()]]


def copy_pad(source, target, size):
    shutil.copyfile(source, target)
    if target.stat().st_size > size:
        raise ValueError('Partition overflow: ' + str(target))
    with target.open('r+b') as stream:
        stream.truncate(size)


def header_contract(original, new, algorithm=None):
    _, h0, _, _ = parse(original)
    _, h1, _, _ = parse(new)
    for name in ['flags', 'rollback_index', 'rollback_index_location']:
        assert getattr(h0, name) == getattr(h1, name), name
    assert [d.encode() for d in props(original)] == [d.encode() for d in props(new)]
    if algorithm is not None:
        assert h1.algorithm_type == algorithm


def build(out, boot, vendor, partition_bytes, dtbo):
    out.mkdir()
    pub = out / 'development-public.avbpubkey'
    avb('extract_public_key', '--key', KEY, '--output', pub,
        log=out / 'public-key.log', sign=True)
    assert sha(pub) == PUBLIC_SHA, 'Unexpected development signer'
    # avbtool runs elevated only for signing, not image construction/checks.
    uid, gid = os.getuid(), os.getgid()
    subprocess.run(['sudo', '-n', 'chown', f'{uid}:{gid}', str(pub)], check=True)
    vendor_desc = next(d for d in parse(BASE / 'vbmeta_vendor.img')[2]
                       if isinstance(d, a.AvbHashtreeDescriptor))
    target = out / 'vendor.img'
    shutil.copyfile(vendor, target)
    avb('add_hashtree_footer', '--image', target, '--partition_name', 'vendor',
        '--partition_size', partition_bytes, '--hash_algorithm', vendor_desc.hash_algorithm,
        '--salt', vendor_desc.salt.hex(), '--block_size', vendor_desc.data_block_size,
        '--fec_num_roots', vendor_desc.fec_num_roots, *prop_args(BASE / 'vendor.img'),
        log=out / 'vendor-hashtree.log')
    for name, source, allocation in [('boot', boot, 64 << 20),
                                     ('dtbo', dtbo, 16 << 20)]:
        target = out / (name + '.img')
        shutil.copyfile(source, target)
        old = next(d for d in parse(BASE / 'vbmeta.img')[2]
                   if isinstance(d, a.AvbHashDescriptor) and d.partition_name == name)
        avb('add_hash_footer', '--image', target, '--partition_name', name,
            '--partition_size', allocation, '--hash_algorithm', old.hash_algorithm,
            '--salt', old.salt.hex(), *prop_args(BASE / (name + '.img')),
            log=out / (name + '-footer.log'))
    vendor_child = out / 'vbmeta_vendor.img'
    avb('make_vbmeta_image', '--output', vendor_child, '--algorithm', 'SHA256_RSA2048',
        '--key', KEY, '--flags', '0', '--rollback_index', '1', '--rollback_index_location', '0',
        '--include_descriptors_from_image', out / 'vendor.img', log=out / 'vendor-sign.log', sign=True)
    root = out / 'vbmeta.img'
    avb('make_vbmeta_image', '--output', root, '--algorithm', 'SHA256_RSA2048', '--key', KEY,
        '--flags', '1', '--rollback_index', '0', '--rollback_index_location', '0',
        '--chain_partition', 'vbmeta_system:2:' + str(BASE / 'vbmeta_system.avbpubkey'),
        '--chain_partition', 'vbmeta_vendor:3:' + str(pub),
        '--include_descriptors_from_image', out / 'boot.img',
        '--include_descriptors_from_image', out / 'dtbo.img', log=out / 'root-sign.log', sign=True)
    for f in [root, vendor_child]:
        subprocess.run(['sudo', '-n', 'chown', f'{uid}:{gid}', str(f)], check=True)
    # Root props are exactly the union of unchanged boot/DTBO footer props.
    header_contract(BASE / 'vbmeta.img', root, algorithm=1)
    header_contract(BASE / 'vbmeta_vendor.img', vendor_child, algorithm=1)
    for name in ['vbmeta', 'vbmeta_vendor']:
        with (out / (name + '.img')).open('r+b') as stream:
            stream.truncate(4096)
    copy_pad(BASE / 'vbmeta_system.img', out / 'vbmeta_system.img', 4096)
    # Reuse immutable exact system partitions rather than duplicating payloads.
    for name in ['system', 'system_ext', 'product']:
        (out / (name + '.img')).symlink_to(BASE / (name + '.img'))
    avb('verify_image', '--image', root, '--follow_chain_partitions',
        '--expected_chain_partition', 'vbmeta_system:2:' + str(BASE / 'vbmeta_system.avbpubkey'),
        '--expected_chain_partition', 'vbmeta_vendor:3:' + str(pub), log=out / 'recursive-verification.log')
    actual_root_key = parse(root)[3]
    # _parse_image's fourth result is image size, so read encoded public key
    # directly from authenticated auxiliary-block fields instead.
    _, h, _, _ = parse(root)
    blob = root.read_bytes()
    start = 256 + h.authentication_data_block_size + h.public_key_offset
    assert hashlib.sha256(blob[start:start + h.public_key_size]).hexdigest() == PUBLIC_SHA
    chains = {d.partition_name: d for d in parse(root)[2] if isinstance(d, a.AvbChainPartitionDescriptor)}
    assert {n:d.rollback_index_location for n,d in chains.items()} == {'vbmeta_system':2,'vbmeta_vendor':3}
    assert chains['vbmeta_vendor'].public_key == pub.read_bytes()
    assert chains['vbmeta_system'].public_key == (BASE / 'vbmeta_system.avbpubkey').read_bytes()
    new_desc = next(d for d in parse(vendor_child)[2] if isinstance(d, a.AvbHashtreeDescriptor))
    assert new_desc.image_size == vendor.stat().st_size
    assert (new_desc.hash_algorithm, new_desc.salt, new_desc.fec_num_roots,
            new_desc.data_block_size, new_desc.hash_block_size) == (
            vendor_desc.hash_algorithm, vendor_desc.salt, vendor_desc.fec_num_roots,
            vendor_desc.data_block_size, vendor_desc.hash_block_size)
    # Signed metadata must bind actual payload bytes, independently of flags1.
    checks = {}
    for name in ['boot', 'dtbo', 'vendor', 'vbmeta', 'vbmeta_vendor', 'vbmeta_system']:
        f = out / (name + '.img')
        checks[name] = {'path': str(f.relative_to(ROOT)), 'bytes': f.stat().st_size, 'sha256':sha(f)}
    return checks


def negative_controls(out):
    for name in ['vbmeta', 'vbmeta_vendor']:
        source = out / (name + '.img')
        target = out / (name + '.corrupt-signature.img')
        data = bytearray(source.read_bytes()); data[256] ^= 1; target.write_bytes(data)
        avb('verify_image', '--image', target, log=out / (name + '-negative.log'), expect_failure=True)
    # A signed root must reject incorrect expected delegation location.
    avb('verify_image', '--image', out / 'vbmeta.img', '--follow_chain_partitions',
        '--expected_chain_partition', 'vbmeta_vendor:4:' + str(out / 'development-public.avbpubkey'),
        log=out / 'chain-slot-negative.log', expect_failure=True)
    # Corrupt a copy of boot, preserving originals and full failure evidence.
    check = out / 'negative-payload'; check.mkdir(exist_ok=True)
    for name in ['vendor','system','system_ext','product','dtbo','vbmeta','vbmeta_vendor','vbmeta_system']:
        link=check / (name + '.img')
        if link.is_symlink():
            assert link.resolve()==(out / (name + '.img')).resolve()
        else:
            link.symlink_to(out / (name + '.img'))
    shutil.copyfile(out / 'boot.img', check / 'boot.img')
    with (check / 'boot.img').open('r+b') as stream:
        stream.seek(4096); value = stream.read(1); stream.seek(4096); stream.write(bytes([value[0] ^ 1]))
    avb('verify_image', '--image', check / 'vbmeta.img', '--follow_chain_partitions',
        '--expected_chain_partition', 'vbmeta_system:2:' + str(BASE / 'vbmeta_system.avbpubkey'),
        '--expected_chain_partition', 'vbmeta_vendor:3:' + str(out / 'development-public.avbpubkey'),
        log=out / 'stale-payload-negative.log', expect_failure=True)


def main():
    if sys.flags.optimize:
        raise RuntimeError('Assertions must remain enabled')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', default='scratch/lancelot-signed-final')
    parser.add_argument('--vendor-receipt', default='scratch/vendor-integration-final/receipt.json')
    parser.add_argument('--report', default='reports/lancelot-signed-final.json')
    parser.add_argument('--boot', type=Path, default=ROOT/'scratch/lancelot-boot-placement/boot.img')
    parser.add_argument('--dtbo', type=Path, default=ROOT/'scratch/lancelot-boot-review-current/lancelot.dtbo-table')
    args = parser.parse_args()
    out = ROOT / args.output
    assert not out.exists(), 'Preserve existing output; choose a new explicit directory'
    assert shutil.disk_usage(ROOT).free > (18 << 30), '15GiB reserve plus <=3GiB allocation required'
    for p,h in TOOLS.items():
        assert sha(p) == h, 'Host tool identity drift'
    vendor_receipt = (ROOT / args.vendor_receipt).resolve()
    receipt = json.loads(vendor_receipt.read_text())
    assert receipt['full_content_uid_gid_modes_times_nlinks_symlinks_xattrs_readback']
    assert receipt['all_unrelated_content_metadata_xattrs_preserved'] and receipt['e2fsck_read_only_passed']
    assert receipt['policy_unchanged'] and receipt['geometry']['geometry_checksums_valid']
    vendor = (ROOT / receipt['image']).resolve()
    assert sha(vendor) == receipt['sha256']
    boot = args.boot.resolve()
    assert boot.is_file(), 'Wait for reviewed corrected boot-placement output'
    inputs = {str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p):sha(p) for p in [boot,vendor,vendor_receipt,
        BASE/'vbmeta.img',BASE/'vbmeta_vendor.img',BASE/'vbmeta_system.img',
        args.dtbo.resolve()]}
    first = build(out, boot, vendor, receipt['partition_bytes'], args.dtbo)
    negative_controls(out)
    second = build(out / 'reproduction', boot, vendor, receipt['partition_bytes'], args.dtbo)
    assert {n:(r['sha256'],r['bytes']) for n,r in first.items()} == {n:(r['sha256'],r['bytes']) for n,r in second.items()}
    for path,h in inputs.items():
        assert sha(ROOT/path) == h, 'Input changed during signing'
    record = {'schema':1,'status':'OFFLINE_INTEGRATION_NOT_ADMITTED','installable':False,
        'phone_access':False,'installer_included':False,'public_key_sha256':PUBLIC_SHA,
        'key_role':'established external development signer; not OEM trust',
        'algorithm_change':'root SHA256_RSA4096 to established development SHA256_RSA2048',
        'root_flags':1,'children_flags':0,'rollback_indices':{'vbmeta':0,'vbmeta_vendor':1,'vbmeta_system':1},
        'chain_locations':{'vbmeta_system':2,'vbmeta_vendor':3},'child_header_locations':0,
        'unchanged_system_chain':True,'deterministic_reproduction_passed':True,
        'recursive_verification_passed':True,'negative_controls_passed':4,
        'vendor_receipt':str(vendor_receipt.relative_to(ROOT)),'images':first,'inputs':inputs,
        'builder_sha256':sha(Path(__file__)),'tools':{str(p):h for p,h in TOOLS.items()},
        'expected_peak_allocation_bytes':3<<30,'retention':'offline integration and independent reproduction; no automatic cleanup',
        'blockers':['LK low512KiB runtime availability unestablished','runtime admission remains open','current device geometry and restoration require separately approved hardware session']}
    write_json(out / 'manifest.json', record)
    write_json(ROOT/args.report, record)
    (out/'SHA256SUMS').write_text(''.join(r['sha256']+'  '+n+'.img\n' for n,r in sorted(first.items())))
    print('PASS signed offline images, recursive chain, 4 negative controls, deterministic reproduction; NOT ADMITTED')


if __name__ == '__main__':
    main()
