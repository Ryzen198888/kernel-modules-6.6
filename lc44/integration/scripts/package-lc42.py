#!/usr/bin/env python3
"""Bind the validated LC42 vendor delta to its matching signed FT overlay."""
import hashlib, os, runpy, shutil, struct, subprocess
from pathlib import Path as P

legacy = runpy.run_path(str(P(__file__).with_name('package-lc39.py')))
R, sha, read, save, sign = [legacy[k] for k in ('R','sha','load','save','sign')]
os.chdir(R)
name = 'lc42-touch-20261213'
manifest = P('manifests')/(name+'.json')
binding = P('reports/lc42-development-validation-binding-20261213.json')
child = P('manifests/lc42-touch-vendor-20261213.json')
stage = read(child)
parent = read(stage['parent'])
root = P('scratch')/name
out = root/'combined'
assert __debug__ and not manifest.exists() and not binding.exists() and not out.exists()
assert shutil.disk_usage(R).free > 16 << 30
assert stage['only_changed_images'] == ['vbmeta_vendor','vendor']
assert stage['full_filesystem_inventory_passed'] and stage['fsck_readonly_passed'] and stage['recursive_AVB']
pins = stage['inputs_sha256'].copy()
for path,digest in pins.items():
    assert sha(path) == digest, path
vendor = P('scratch')/stage['name']
review = P('reports/lc42-module-review-20261213.json')
dt = P('reports/lc42-touch-dt-20261213.json')
inv = vendor/'vendor-inventory.json'
old = read('scratch/lc41-usb-pmic-20261213/vendor-inventory.json')
new = read(inv)
files = {d['target']:d['source'] for d in stage['changed_filesystem_paths']['vendor']}
assert len(files) == 4 and old.keys() == new.keys()
assert {p for p in old if old[p]!=new[p]} == files.keys()
firmware = '/firmware/focaltech_ts_fw_huaxing.bin'
for target in [*files,firmware]:
    data = subprocess.check_output(['/usr/sbin/debugfs','-R','cat '+target,stage['images']['vendor']['path']], stderr=subprocess.DEVNULL)
    assert hashlib.sha256(data).hexdigest() == new[target]['sha256']
    if target in files:
        assert new[target]['sha256'] == sha(files[target])
assert len(data)==131072 and new[firmware]['sha256']==read(review)['firmware_sha256']
size, invsize = struct.unpack_from('>HH',data,256)
assert size == 65424 and size+invsize==65535
ecc=0
for word, in struct.iter_unpack('>H',data[:size]):
    ecc ^= word
    for _ in range(16):
        ecc = (ecc>>1) ^ (0x8408 if ecc & 1 else 0)
assert ecc==0x68ec and data[0x10e]==0x0f
out.mkdir()
save(out/'status.json',dict(status='signing-host-only'))
(out/'combined.dtbo').symlink_to((root/'dt-r2/candidate.dtbo').resolve())
# Reuse the existing signer with this invocation's own input and output paths.
sign.__globals__.update(O=out.resolve(), prep=out.resolve())
images=sign(stage)
changed=['vendor','dtbo','vbmeta_vendor','vbmeta']
assert {n for n in images if images[n]!=parent['images'][n]}==set(changed)
evidence=[child,review,dt,inv,vendor/'vendor-fsck.log',vendor/'vendor-diff.json',vendor/'recursive-AVB.log',
          out/'signed/recursive-avb.log',out/'reproduction-signed/recursive-avb.log',out/'negative/rejection.log',
          P('reports/lc42-observer-tests-r2-20261213.log'),P('scripts/collect-lc42-runtime.py')]
for p in evidence+[P('scripts')/s for s in ('package-lc42.py','package-lc39.py','spec-lc39.py','pack-dtbo-diagnostic.py','inspect-android-inputs.py')]:
    pins[str(p)]=sha(p)
save(manifest,dict(schema=1,name=name,parent=stage['parent'],vendor_stage=str(child),images=images,
    only_changed_images=changed,changed_filesystem_paths=stage['changed_filesystem_paths'],inputs_sha256=pins,
    status='signed-offline-validated-runtime-unaccepted',kernel_rebuilt=False,modules_rebuilt=read(review)['modules'],
    dt_review=str(dt),validation=str(binding),installation_authorized=False,restoration_authorized=False,boot_authorized=False,
    hardware_verified=False,full_LOS24_verified=False,expected_peak_generated_bytes=4<<30,reserve_bytes=15<<30,
    runtime_scope='Physical Settings navigation and sleep/wake with LC41 functionality retained',limitations=stage['limitations']))
save(binding,dict(status='PASS-offline-only',candidate=name,manifest_sha256=sha(manifest),hardware_verified=False,
    recursive_AVB=True,dtbo_corruption_rejected=True,dtbo_signing_reproduced=True,fsck_readonly=True,full_vendor_inventory=True,
    signed_vendor_payloads=list(files),firmware_sha256=new[firmware]['sha256'],pram_length=size,host_ecc=hex(ecc),
    module_crcs=sum(row['imports'] for row in read(review)['modules'].values()),evidence_sha256={str(p):pins[str(p)] for p in evidence}))
save(out/'status.json',dict(status='PASS-offline-only',manifest=str(manifest),validation=str(binding)))
print('LC42 offline PASS',sha(manifest))
