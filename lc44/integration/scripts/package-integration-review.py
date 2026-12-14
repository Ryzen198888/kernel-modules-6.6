#!/usr/bin/env python3
"""Deterministic signed integration archive, with no installer/device operations.

Requires prior filesystem/signing/placement receipts. Archive readback verifies
every byte independently and checks all six signed images and early modules.
"""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]
EPOCH = 1795024272


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT/'scratch/lancelot-integration-review')
    parser.add_argument('--signed-report', type=Path, default=ROOT/'reports/lancelot-signed-final.json')
    parser.add_argument('--vendor-receipt', type=Path, default=ROOT/'manifests/lancelot-vendor-integration.json')
    parser.add_argument('--lk-placement', type=Path, default=ROOT/'manifests/lancelot-lk-placement.json')
    parser.add_argument('--selection', type=Path, default=ROOT/'reports/lancelot-selected-modules-current.json')
    parser.add_argument('--review', type=Path, default=ROOT/'scratch/lancelot-boot-review-current')
    parser.add_argument('--report', type=Path, default=ROOT/'reports/lancelot-integration-package.json')
    parser.add_argument('--evidence', type=Path, action='append', default=[])
    parser.add_argument('--source-lock',type=Path,default=ROOT/'manifests/lancelot-sources.lock.json')
    parser.add_argument('--patch-series',type=Path,action='append')
    parser.add_argument('--policy',type=Path,default=ROOT/'manifests/lancelot-module-policy.json')
    parser.add_argument('--readme',type=Path)
    args = parser.parse_args()
    series=args.patch_series or [ROOT/'manifests/lancelot-patch-series.json']
    output = args.output.resolve()
    selected = json.loads(args.selection.read_text())
    assert not output.exists(), 'Preserve previous outputs; review before changing identity'
    output.mkdir()
    signed = json.loads(args.signed_report.read_text())
    vendor = json.loads(args.vendor_receipt.read_text())
    assert signed['recursive_verification_passed'] and signed['deterministic_reproduction_passed']
    assert vendor['full_content_uid_gid_modes_times_nlinks_symlinks_xattrs_readback']
    assert sha(args.vendor_receipt.resolve()) == signed['inputs'][signed['vendor_receipt']]
    placement = json.loads(args.lk_placement.read_text())
    assert signed['inputs'][placement['image']] == placement['sha256']
    assert vendor['module_count'] == len(selected['later'])
    if 'selection_sha256' in vendor:
        assert vendor['selection_sha256'] == sha(args.selection)
    files = {}
    for name, row in signed['images'].items():
        p = ROOT/row['path']; assert sha(p) == row['sha256']
        files['images/'+name+'.img'] = p
    for name in ([] if args.evidence else ['lancelot-signed-final.json', 'lancelot-signed-final.md',
                 'lancelot-lk-contract-final.md', 'lancelot-lk-placement-audit.json',
                 'lancelot-vendor-integration-final.md', 'lancelot-selinux-init-final.md',
                 'lancelot-selinux-init-final.json', 'lancelot-installation-policy-final.md',
                 'lancelot-first-hardware-test.md', 'lancelot-module-load-policy.json',
                 'lancelot-selected-modules-current.json', 'lancelot-vintf-config-subset.json',
                 'lancelot-runtime-contract-review.md']):
        files['evidence/'+name] = ROOT/'reports'/name
    for path in args.evidence:
        files['evidence/'+path.name] = path
    files['evidence/'+args.signed_report.name] = args.signed_report
    files['evidence/'+args.selection.name] = args.selection
    files['provenance/vendor-receipt.json'] = args.vendor_receipt
    for name in ([] if args.evidence else ['lancelot-full-vintf.json', 'lancelot-full-vintf.md']):
        p=ROOT/'reports'/name
        if p.exists(): files['evidence/'+name] = p
    for path in [args.source_lock,args.policy,*series]:
        files['provenance/'+path.name]=path
    files['provenance/lancelot-vendor-integration.json'] = args.vendor_receipt
    files['provenance/lancelot-lk-placement.json'] = args.lk_placement
    for patch in [patch for path in series for patch in json.loads(path.read_text())['apply_in_this_order_only']]:
        path=ROOT/patch['path']
        assert sha(path)==patch['sha256']
        files[patch['path']]=path
    for name in ['build-vendor-integration.py','prepare-lk-placement.py',
                 'sign-integration-candidate.py','package-integration-review.py',
                 'audit-lk-contract.py','audit-selinux-init.py','prepare-boot-review.py',
                 'verify-lancelot-inputs.py','prepare-protected-firstboot.py']:
        files['reproduction/'+name] = ROOT/'scripts'/name
    files['provenance/deployment.json'] = args.review/'deployment.json'
    files['provenance/public-development.avbpubkey'] = (ROOT / signed['images']['boot']['path']).parent/'development-public.avbpubkey'
    files['provenance/public-system.avbpubkey'] = ROOT/'scratch/lineage24-20261205/vbmeta_system.avbpubkey'
    readme = output/'README.txt'
    readme.write_text(f'''Lancelot Linux 6.6 / exact LOS24 20261205 integration review

SIGNED OFFLINE IMAGE SET. NOT AN INSTALLER. NOT ADMITTED FOR FLASH.
No automatic device detection, flashing, rebooting, formatting or firmware writes.
Read evidence/lancelot-first-hardware-test.md and
evidence/lancelot-installation-policy-final.md in the archive, or the matching
reports in the original workspace when using the baseline default evidence.

Contains actual modified vendor filesystem and {len(selected['early'])} early/{len(selected['later'])} later modules;
corrected 2MiB aligned LK kernel target; coherently development-signed AVB chain.
Original policy bytes, rollback fields and AVB flags retained. Development root
is RSA2048; it does not represent Lineage/OEM signer or locked-device trust.
system/product/system_ext are unchanged exact nightly prerequisites, not bundled.

Remaining admission: fresh actual LK identity/mblock-memory validation, current
LP layout and complete verified restoration, explicit encrypted-data handling
(original fstab includes formattable), full VINTF qualifications in evidence,
and separate user approval for any hardware access/write/reboot.
Never execute the original nightly updater as a scoped kernel-test installer:
it replaces firmware/LK/preloader and recreates all dynamic partition groups.
vbmeta carriers are 4096 bytes; complete 8MiB zero-tail readback contract is in
the signing report. Offline success never demonstrates Android boot/runtime.

Source/tools remain external pinned dependencies; reproduction snapshots assume
the original documented workspace layout. No private signing key is included.
''')
    if args.readme:
        readme.write_bytes(args.readme.read_bytes())
    files['README.txt'] = readme
    manifest = dict(status='SIGNED_OFFLINE_INTEGRATION_REVIEW_NOT_ADMITTED',
                    target_zip_sha256='a8d23c80a0e43601d84799507862ecc34fb487414d64154b26fa96f218395f1e',
                    installable=False, installer_included=False, runtime_verified=False,
                    files={n:dict(bytes=p.stat().st_size,sha256=sha(p)) for n,p in sorted(files.items())})
    path=output/'manifest.json'; path.write_text(json.dumps(manifest,indent=2,sort_keys=True)+'\n')
    files['manifest.json']=path
    sums=output/'SHA256SUMS'
    sums.write_text(''.join(sha(p)+'  '+n+'\n' for n,p in sorted(files.items())))
    files['SHA256SUMS']=sums
    def pack(path):
        with path.open('xb') as dest, gzip.GzipFile(filename='',mode='wb',fileobj=dest,mtime=0,compresslevel=9) as gz:
            with tarfile.open(fileobj=gz,mode='w|',format=tarfile.USTAR_FORMAT) as archive:
                for name,p in sorted(files.items()):
                    member=tarfile.TarInfo(name);member.size=p.stat().st_size
                    member.mode=0o644;member.mtime=EPOCH;member.uid=member.gid=0
                    with p.open('rb') as stream: archive.addfile(member,stream)
    archive=output.with_suffix('.tar.gz'); pack(archive)
    second=output/'reproduction.tar.gz'; pack(second)
    assert sha(archive)==sha(second)
    with tarfile.open(archive,'r:gz') as tar:
        members=tar.getmembers()
        assert len(members)==len(files) and {m.name for m in members}==set(files)
        for m in members:
            assert m.isfile() and m.uid==m.gid==0 and m.mode==0o644
            with tar.extractfile(m) as stream:
                assert hashlib.file_digest(stream,'sha256').hexdigest()==sha(files[m.name])
    inspect=runpy.run_path(str(ROOT/'scripts/inspect-android-inputs.py'))['inspect']
    boot=inspect(files['images/boot.img'])
    selected=json.loads(args.selection.read_text())
    entries={x['name']:x for x in boot['ramdisk_inventory']}
    for name in selected['early']:
        row=entries[f'lib/modules/{selected["kernel_release"]}/{name}.ko']
        assert row['sha256']==selected['modules'][name]['bundled_sha256'] and row['uid']==row['gid']==0
    assert {Path(n).stem for n in entries if n.endswith('.ko')}==set(selected['early'])
    assert boot['header']['kernel_address']==0x40000000
    body=files['images/boot.img'].read_bytes(); c=boot['components']['ramdisk']
    raw=gzip.decompress(body[c['offset']:][:c['bytes']])
    subprocess.run(['cpio','--quiet','-itv','--numeric-uid-gid'],input=raw,check=True,capture_output=True)
    report=dict(status=manifest['status'],archive=str(archive.relative_to(ROOT)) if archive.is_relative_to(ROOT) else str(archive),sha256=sha(archive),
                bytes=archive.stat().st_size,archive_members=len(members),
                archive_all_member_hashes_verified=True,independent_cpio_passed=True,
                early_modules=len(selected['early']),later_modules=len(selected['later']),archive_reproduction_identical=True,
                installable=False,runtime_verified=False)
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    archive.with_name(archive.name+'.sha256').write_text(report['sha256']+'  '+archive.name+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
