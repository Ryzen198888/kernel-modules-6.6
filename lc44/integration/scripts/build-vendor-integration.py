#!/usr/bin/env python3
"""Clone/resize exact vendor, apply reviewed module delta, independently read back.

Only project scratch outputs are writable. Requires sudo for temporary read-only
loop mounts; never opens a device or edits input images. No signing or cleanup.
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess

ROOT = Path(__file__).resolve().parents[1]
EPOCH = 1795024272
FS_BYTES = 656 << 20  # sixth inode group; original has only 39 free inodes
PARTITION_BYTES = 672 << 20


def sha(p):
    with Path(p).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def save(p, value):
    p.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def run(cmd, log, allowed=(0,)):
    r = subprocess.run(list(map(str, cmd)), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       env={**os.environ, 'E2FSPROGS_FAKE_TIME': str(EPOCH)})
    log.write_bytes(r.stdout)
    if r.returncode not in allowed:
        raise RuntimeError(f'{cmd[0]} exit {r.returncode}; see {log}')
    return r.stdout.decode(errors='replace')


def inventory(root):
    result = {}
    def visit(p):
        s = p.lstat()
        row = dict(type=stat.S_IFMT(s.st_mode), mode=stat.S_IMODE(s.st_mode),
                   uid=s.st_uid, gid=s.st_gid, nlink=s.st_nlink,
                   mtime_ns=s.st_mtime_ns, atime_ns=s.st_atime_ns, ctime_ns=s.st_ctime_ns,
                   xattrs={k: os.getxattr(p, k, follow_symlinks=False).hex()
                           for k in sorted(os.listxattr(p, follow_symlinks=False))})
        if stat.S_ISREG(s.st_mode):
            row.update(size=s.st_size, sha256=sha(p))
        elif stat.S_ISLNK(s.st_mode):
            row['target'] = os.readlink(p)
        elif not stat.S_ISDIR(s.st_mode):
            raise ValueError(f'Unexpected special file: {p}')
        result['/' if p == root else '/' + p.relative_to(root).as_posix()] = row
        if stat.S_ISDIR(s.st_mode):
            for child in sorted(p.iterdir()):
                visit(child)
    visit(root)
    return result


def readback(image, mountpoint):
    subprocess.run(['mount', '-o', 'ro,noload,loop', str(image), str(mountpoint)], check=True)
    try:
        return inventory(mountpoint)
    finally:
        subprocess.run(['umount', str(mountpoint)], check=True)


def geometry():
    """Parse and checksum the exact liblp serialized geometry/header/tables."""
    path = ROOT / 'scratch/lineage24-20261205/unsparse_super_empty.img'
    b = path.read_bytes()
    magic, size = struct.unpack_from('<II', b)
    assert magic == 0x616c4467 and size == 52
    g = bytearray(b[:size]); g[8:40] = bytes(32)
    assert hashlib.sha256(g).digest() == b[8:40]
    max_size, slots, logical_block = struct.unpack_from('<III', b, 40)
    p = 4096
    magic, major, minor, hs = struct.unpack_from('<IHHI', b, p)
    assert (magic, major, minor, hs) == (0x414c5030, 10, 0, 128)
    h = bytearray(b[p:p+hs]); h[12:44] = bytes(32)
    assert hashlib.sha256(h).digest() == b[p+12:p+44]
    ts = struct.unpack_from('<I', b, p+44)[0]
    tables = b[p+hs:p+hs+ts]
    assert hashlib.sha256(tables).digest() == b[p+48:p+80]
    off, count, entry_size = struct.unpack_from('<III', b, p+116)
    assert count == 1 and entry_size == 64
    sector, alignment, alignment_offset, device_size, name, flags = struct.unpack_from('<QIIQ36sI', tables, off)
    assert name.rstrip(b'\0') == b'super' and device_size == 7516192768
    op = ROOT / 'scratch/lineage24-20261205/dynamic_partitions_op_list'
    text = op.read_text()
    group = int(re.search(r'^add_group main (\d+)$', text, re.M)[1])
    allocations = {n: int(v) for n, v in re.findall(r'^resize (\w+) (\d+)$', text, re.M)}
    original = sum(allocations.values())
    allocations['vendor'] = PARTITION_BYTES
    total = sum(allocations.values())
    assert total < group <= device_size - sector*512
    assert PARTITION_BYTES % alignment == 0 and FS_BYTES % logical_block == 0
    return dict(source=str(path.relative_to(ROOT)), sha256=sha(path),
                geometry_checksums_valid=True, metadata_max_size=max_size,
                metadata_slots=slots, logical_block_size=logical_block,
                first_logical_sector=sector, alignment=alignment,
                alignment_offset=alignment_offset, super_bytes=device_size,
                group_max_bytes=group, original_allocated_bytes=original,
                proposed_allocations=allocations, proposed_allocated_bytes=total,
                group_headroom_bytes=group-total, current_device_geometry_verified=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output', type=Path, default=ROOT/'scratch/vendor-integration-final')
    ap.add_argument('--review', type=Path, default=ROOT/'scratch/lancelot-boot-review-current')
    ap.add_argument('--selection', type=Path, default=ROOT/'reports/lancelot-selected-modules-current.json')
    a = ap.parse_args()
    assert os.geteuid() == 0, 'Run sudo -n python3 scripts/build-vendor-integration.py'
    out = a.output.resolve()
    assert out.is_relative_to(ROOT/'scratch') and not out.exists(), 'Use a new explicit scratch destination'
    assert shutil.disk_usage(ROOT).free > (15+3)*1024**3
    geom = geometry()  # validate capacity before increasing an image
    source = (ROOT/'scratch/lineage24-20261205/vendor.img').resolve()
    exact = json.loads((ROOT/'reports/lineage24-exact-zip.json').read_text())
    identity = next(x for x in exact['partitions'] if x['name'] == 'vendor')
    assert sha(source) == identity['retained_sha256'] and identity['byte_identical']
    delta = a.review/'vendor-delta'
    deployment = json.loads((delta.parent/'deployment.json').read_text())
    selection = json.loads(a.selection.read_text())
    assert deployment['later']['modules'] == selection['later'] and not selection['errors']
    payload = {('/'+p.relative_to(delta).as_posix()): p for p in delta.rglob('*') if p.is_file()}
    assert len([p for p in payload if p.endswith('.ko')]) == len(selection['later'])
    for name in deployment['later']['modules']:
        p = payload[deployment['later']['directory'].removeprefix('/vendor')+'/'+name+'.ko']
        assert sha(p) == selection['modules'][name]['bundled_sha256']
    out.mkdir(parents=True)
    # Non-GKI uname has no Android FCM suffix. Without an explicit kernel FCM,
    # libvintf falls back to HAL level7, which has no Linux6.6 matrix. Select the
    # exact shipped matrix202404 independently of unchanged HAL target-level7.
    original_manifest = ROOT/'scratch/lineage24-20261205/contracts/vendor/etc/vintf/manifest.xml'
    original_xml = original_manifest.read_bytes()
    import xml.etree.ElementTree as ET
    parsed = ET.fromstring(original_xml)
    assert parsed.attrib == {'version':'9.0','type':'device','target-level':'7'}
    assert parsed.find('kernel') is None
    anchor = b'<manifest version="9.0" type="device" target-level="7">'
    assert original_xml.count(anchor) == 1
    new_xml = original_xml.replace(anchor, anchor+b'\n    <kernel target-level="202404"/>', 1)
    p = out/'manifest.xml'; p.write_bytes(new_xml)
    payload['/etc/vintf/manifest.xml'] = p
    save(out/'geometry.json', geom)
    mount = out/'readback'; mount.mkdir()
    baseline = readback(source, mount)
    save(out/'baseline-inventory.json', baseline)
    expected = copy.deepcopy(baseline)
    changed = []
    newdirs = sorted({str(Path(p).parent) for p in payload if str(Path(p).parent) not in baseline})
    for p in newdirs:
        assert str(Path(p).parent) in expected
        expected[p] = dict(type=stat.S_IFDIR, mode=0o755, uid=0, gid=0, nlink=2,
                           mtime_ns=EPOCH*10**9, atime_ns=EPOCH*10**9, ctime_ns=EPOCH*10**9,
                           xattrs=copy.deepcopy(baseline['/lib/modules']['xattrs']))
        expected[str(Path(p).parent)]['nlink'] += 1
    for p, f in sorted(payload.items()):
        if p in baseline:
            assert p in ('/etc/init/init.wmt_drv.rc', '/etc/init/init.wlan_drv.rc', '/etc/vintf/manifest.xml')
            if p == '/etc/vintf/manifest.xml':
                assert baseline[p]['sha256'] == sha(original_manifest)
            else:
                assert baseline[p]['sha256'] == deployment['old_vendor_init_sha256'][Path(p).name]
            row = copy.deepcopy(baseline[p])
        else:
            attrs = baseline['/etc/init/init.wmt_drv.rc' if p.startswith('/etc/init/') else '/lib/modules/kheaders.ko']['xattrs']
            row = dict(type=stat.S_IFREG, mode=0o644, uid=0, gid=0, nlink=1,
                       mtime_ns=EPOCH*10**9, atime_ns=EPOCH*10**9, ctime_ns=EPOCH*10**9,
                       xattrs=copy.deepcopy(attrs))
        row.update(size=f.stat().st_size, sha256=sha(f)); expected[p] = row
        changed.append(dict(path=p, before=baseline.get(p), after=row))
    image = out/'vendor.ext4.img'
    # Copy only filesystem bytes: never carry the old tree/FEC/footer into resize.
    with source.open('rb') as src:
        src.seek(1024); sb = src.read(1024)
        block_count = struct.unpack_from('<I', sb, 4)[0]
        block_size = 1024 << struct.unpack_from('<I', sb, 24)[0]
        source_fs_bytes = block_count*block_size
        assert source_fs_bytes == 603967488
        src.seek(0)
        with image.open('xb') as dst:
            left = source_fs_bytes
            while left:
                b = src.read(min(left, 4<<20)); assert b
                dst.write(b); left -= len(b)
    run(['/usr/sbin/e2fsck', '-fn', image], out/'source-fsck.log')
    run(['/usr/sbin/resize2fs', image, str(FS_BYTES//4096)], out/'resize.log')
    commands = [f'set_current_time {EPOCH}'] + ['mkdir '+p for p in newdirs]
    for p, f in sorted(payload.items()):
        if p in baseline: commands.append('rm '+p)
        commands.append('write '+str(f)+' '+p)
    for i, p in enumerate(newdirs + sorted(payload)):
        row = expected[p]
        commands += [f'sif {p} mode 0{(row["type"]|row["mode"]):o}',
                     f'sif {p} uid {row["uid"]}', f'sif {p} gid {row["gid"]}']
        for j, (key, value) in enumerate(row['xattrs'].items()):
            attr = out/f'xattr-{i}-{j}'; attr.write_bytes(bytes.fromhex(value))
            commands.append(f'ea_set -f {attr} {p} {key}')
    parents = {str(Path(p).parent) for p in newdirs + sorted(payload)}
    for p in sorted(set(newdirs)|set(payload)|parents):
        for field in ('atime', 'mtime', 'ctime'):
            ns = expected[p][field+'_ns']; seconds, nano = divmod(ns, 10**9)
            commands += [f'sif {p} {field} {hex(seconds & 0xffffffff)}',
                         f'sif {p} {field}_extra {hex((nano<<2)|((seconds>>32)&3))}']
        # Existing crtime preserved from exact inode fields, including replaced files.
        if p in baseline:
            text = subprocess.check_output(['/usr/sbin/debugfs', '-R', 'stat '+p, str(source)], stderr=subprocess.DEVNULL, text=True)
            m = re.search(r'crtime: (0x[0-9a-f]+):([0-9a-f]+)', text); assert m
            commands += [f'sif {p} crtime {m[1]}', f'sif {p} crtime_extra 0x{m[2]}']
        else:
            commands += [f'sif {p} crtime {EPOCH}', f'sif {p} crtime_extra 0']
    batch = out/'debugfs.commands'; batch.write_text('\n'.join(commands)+'\n')
    text = run(['/usr/sbin/debugfs', '-w', '-f', batch, image], out/'debugfs.log')
    assert not re.search(r'Could not|not found|No space|Usage:|File exists|error|while ', text, re.I), 'debugfs failure; see log'
    run(['/usr/sbin/e2fsck', '-fn', image], out/'final-fsck.log')
    actual = readback(image, mount)
    save(out/'readback-inventory.json', actual)
    differences = [p for p in actual.keys()|expected.keys() if actual.get(p) != expected.get(p)]
    save(out/'readback-differences.json', {p:dict(expected=expected.get(p),actual=actual.get(p)) for p in differences})
    assert not differences, f'Independent metadata/content readback differs: {differences[:8]}'
    assert sha(source) == identity['retained_sha256']
    receipt = dict(status='FILESYSTEM_INTEGRATED_OFFLINE_NOT_INSTALLER', source=str(source),
                   source_sha256=identity['retained_sha256'], source_fs_bytes=source_fs_bytes,
                   image=str(image.relative_to(ROOT)), bytes=image.stat().st_size, sha256=sha(image),
                   partition_bytes=PARTITION_BYTES, geometry=geom, paths=len(actual),
                   baseline_paths=len(baseline), changes=changed, added_directories=newdirs,
                   all_unrelated_content_metadata_xattrs_preserved=True,
                   full_content_uid_gid_modes_times_nlinks_symlinks_xattrs_readback=True,
                   e2fsck_read_only_passed=True, module_count=len(selection['later']), kernel_rebuilt=False,
                   selection_report=str(a.selection), selection_sha256=sha(a.selection),
                   deployment_sha256=sha(delta.parent/'deployment.json'),
                   policy_unchanged=True, signed=False, runtime_verified=False,
                   kernel_fcm=202404, hal_target_level=7,
                   builder_sha256=sha(Path(__file__)))
    save(out/'receipt.json', receipt)
    print(json.dumps({k:receipt[k] for k in ('status','image','bytes','sha256','paths','module_count')}))


if __name__ == '__main__':
    main()
