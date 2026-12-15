#!/usr/bin/env python3
"""Offline LC46 evidence comparison and unsigned embedded-overlay prototype.

No device commands, signing, input mutation or installation capability.
"""
from pathlib import Path
import hashlib
import json
import re
import runpy
import shlex
import struct
import subprocess

R = Path(__file__).resolve().parents[1]
O = R / 'scratch/lc46-transition-prototype-r2-20261215'
TOOLS = Path('/home/justablock/Dev/android/recovery_workspace/AERA_16.0/system/tools/mkbootimg')


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main():
    O.mkdir(exist_ok=False)
    inspect = runpy.run_path(str(R/'scripts/inspect-android-inputs.py'))['inspect']
    parse = runpy.run_path(str(R/'scripts/validate-lancelot-dt.py'))['read_fdt']
    decode = runpy.run_path(str(R/'scripts/inspect-expdb.py'))['decode_sections']
    manifest = R/'manifests/lc46-suspend-null-guard-20261214.json'
    images = json.loads(manifest.read_text())['images']
    boot, overlay_image = (R/images[k]['path'] for k in ('boot', 'dtbo'))
    for k, p in [('boot', boot), ('dtbo', overlay_image)]:
        assert sha(p) == images[k]['sha256']
    lk = R/'scratch/lineage24-20261205/lk.img'
    assert sha(lk) == 'c00a7a317e9676cb5d168f5079bb42c9ad62ca894d56f9eb432df9168c1922ec'
    raw = lk.read_bytes(); offset = 0xfeb00
    size = struct.unpack_from('>I', raw, offset+4)[0]
    lkdt = O/'lk-main.dtb'; lkdt.write_bytes(raw[offset:offset+size])
    assert size == 110298
    original_dtbo = R/'scratch/eleven-original-four-restoration-20261211/dtbo.img'
    assert sha(original_dtbo) == 'a8346bbe3cb99329e3ceda8dd225e6329f77ea5417fb4e0d7a7f84c8e6f3b5e2'
    overlays = {}
    for name, p in [('original', original_dtbo), ('lc46', overlay_image)]:
        entry, = inspect(p)['entries']
        payload = p.read_bytes()[entry['dt_offset']:entry['dt_offset']+entry['dt_size']]
        out = O/(name+'.dtbo'); out.write_bytes(payload); overlays[name] = out
    merger = R/'scratch/lancelot/kernel-6.6/scripts/dtc/fdtoverlay'
    assert sha(merger) == '2dbce1bb797b21ddf5e81bf0dd24602cbb1a3752c6b8e80b2ae478956fa93146'
    merge_results = {}
    for name, overlay in overlays.items():
        p = subprocess.run([str(merger), '-i', str(lkdt), '-o', str(O/(name+'-lk.dtb')), str(overlay)], capture_output=True)
        (O/(name+'-lk.log')).write_bytes(p.stdout+p.stderr)
        merge_results[name] = dict(returncode=p.returncode, log=p.stderr.decode())
    assert merge_results['original']['returncode'] == 0
    assert merge_results['lc46']['returncode'] != 0
    missing = sorted(set(parse(overlays['lc46'])['/__fixups__'])-set(parse(lkdt)['/__symbols__']))
    # Use the existing packers, preserving all boot parameters and payloads.
    table = O/'lc46.dtbo-table'
    with (O/'table.log').open('w') as f:
        subprocess.run(['python3', str(R/'scripts/pack-dtbo-diagnostic.py'), '--reference', str(overlay_image), '--overlay', str(overlays['lc46']), '--output', str(table)], stdout=f, check=True)
    args = shlex.split(subprocess.check_output(['python3', str(TOOLS/'unpack_bootimg.py'), '--boot_img', str(boot), '--out', str(O/'components'), '--format', 'mkbootimg'], text=True))
    assert '--recovery_dtbo' not in args
    result = O/'embedded-overlay.unsigned-boot'
    subprocess.run(['python3', str(TOOLS/'mkbootimg.py'), *args, '--recovery_dtbo', str(table), '--output', str(result)], check=True)
    before, after = inspect(boot), inspect(result)
    assert after['header']['recovery_dtbo_size'] == table.stat().st_size
    for name in ('kernel', 'ramdisk', 'dtb'):
        assert before['components'][name]['sha256'] == after['components'][name]['sha256']
    assert {k:v for k,v in before['header'].items() if k not in ('recovery_dtbo_size','recovery_dtbo_offset')} == {k:v for k,v in after['header'].items() if k not in ('recovery_dtbo_size','recovery_dtbo_offset')}
    co = after['components']['recovery_dtbo']; b = result.read_bytes()
    assert b[co['offset']:co['offset']+co['bytes']] == table.read_bytes()
    # Normal v2 DTB location formula traced in LK includes padded overlay size.
    page = after['header']['page_size']; h = after['header']
    align = lambda n: (n+page-1)//page*page
    assert after['components']['dtb']['offset'] == page+sum(align(h[k]) for k in ('kernel_size','ramdisk_size','second_size','recovery_dtbo_size'))
    base = O/'components/dtb'
    subprocess.run([str(merger), '-i', str(base), '-o', str(O/'normal-kernel.dtb'), str(overlays['lc46'])], check=True)
    expected = R/'scratch/lc44-spi0-20261214/dt/candidate.merged.dtb'
    assert parse(O/'normal-kernel.dtb') == parse(expected)
    fresh = Path('/home/justablock/Downloads/dumps/lc46/expdb.bin')
    old = Path('/home/justablock/Downloads/dumps/lc44-overnight/expdb.bin')
    _, entries, parts, _ = decode(fresh.read_bytes()); _, _, prev, _ = decode(old.read_bytes())
    changed = [k for k,v in parts.items() if v != prev.get(k)]
    tail = fresh.read_bytes()[0x1200000:]
    lines = [{'offset':0x1200000+m.start(),'text':m.group().decode()} for m in re.finditer(rb'[\x20-\x7e\t]{6,}',tail)]
    (O/'tail-offsets.json').write_text(json.dumps(lines,indent=2)+'\n')
    evidence = dict(status='offline-prototype-only-not-installable', inputs={str(p):sha(p) for p in [manifest,boot,overlay_image,original_dtbo,lk,fresh,old,merger,TOOLS/'mkbootimg.py',TOOLS/'unpack_bootimg.py',Path(__file__)]}, changed_active_expdb_sections=changed, active_expdb_sections=entries, missing_lk_symbols=missing, lk_merge=merge_results, prototype=after, normal_kernel_tree_semantically_equal=True, vendor_unchanged=True, device_commands=0, runtime_verified=False, limitations=['Tail logs lack boot UUID/time binding; three recovery starts are not three proven LC46 reboot commands.', 'libfdt host merge is not live LK ufdt execution.', 'Embedded overlay acceptance in normal boot is static loader evidence only.', 'Raw current BCB and pstore unreadable with current uid2000 adbd; no root restart requested.', 'No observation of failed-transition USB enumeration; no LK fastboot initialization proof.'])
    (R/'reports/lc46-transition-investigation-20261215.json').write_text(json.dumps(evidence,indent=2)+'\n')
    print('PASS: original/LK merge, LC46/LK rejection, embedded table roundtrip, unchanged boot payloads/header fields, exact normal kernel DT semantics; unsigned only')


if __name__ == '__main__':
    main()
