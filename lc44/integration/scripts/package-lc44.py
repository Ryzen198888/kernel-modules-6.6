#!/usr/bin/env python3
"""Sign the reviewed SPI0-only overlay using the established DTBO signer."""
import os, runpy, shutil
from pathlib import Path as P
legacy=runpy.run_path(str(P(__file__).with_name('package-lc39.py')))
R,sha,read,save,sign=[legacy[k] for k in ('R','sha','load','save','sign')]
os.chdir(R)
name='lc44-spi0-20261214'
out=P('scratch')/name/'combined'
manifest=P('manifests')/(name+'.json')
binding=P('reports/lc44-development-validation-binding-20261214.json')
parent=P('manifests/lc43-input-vendor-20261213.json')
validation=P('reports/lc43-development-validation-binding-20261214.json')
dt=P('reports/lc44-spi0-dt-20261214.json')
assert __debug__ and not any(p.exists() for p in [out,manifest,binding])
assert shutil.disk_usage(R).free > 16 << 30
assert sha(dt)=='db0a9216b0d0402a3767393d91cd94aeaf4a3c796e3e6d92b0dcbec039a001f9'
assert sha(validation)=='73c737138a99480175ee9c8e125dbbe990b04b12d25af3ab9e52317da91c76a1'
assert read(validation)['manifest_sha256']==sha(parent) and read(validation)['status']=='PASS-offline-only'
stage=read(parent)
pins=read(dt)['inputs']|read(dt)['outputs']
for p,h in pins.items():assert sha(p)==h,p
for p in [dt,validation,*[P('scripts')/s for s in ('package-lc44.py','package-lc39.py','spec-lc39.py','sign-integration-candidate.py','pack-dtbo-diagnostic.py')]]:pins[str(p)]=sha(p)
out.mkdir()
save(out/'status.json',dict(status='signing-host-only'))
(out/'combined.dtbo').symlink_to((out.parent/'dt/candidate.dtbo').resolve())
sign.__globals__.update(O=out.resolve(),prep=out.resolve())
images=sign(stage)
changed=['dtbo','vbmeta']
assert {n for n in images if images[n]['sha256']!=stage['images'][n]['sha256']}==set(changed)
evidence=[dt,validation,out/'signed/recursive-avb.log',out/'reproduction-signed/recursive-avb.log',out/'negative/rejection.log']
save(manifest,dict(schema=1,name=name,parent=str(parent),images=images,only_changed_images=changed,
    changed_filesystem_paths={},inputs_sha256=pins,status='signed-offline-validated-runtime-unaccepted',
    kernel_rebuilt=False,modules_rebuilt=False,dt_review=str(dt),validation=str(binding),
    installation_authorized=False,restoration_authorized=False,boot_authorized=False,
    hardware_verified=False,full_LOS24_verified=False,expected_peak_generated_bytes=1<<30,reserve_bytes=15<<30,
    runtime_scope='Test SPI0 default state and genuine FT8719P ID, then physical Settings and keys',
    limitations=['Pin modes during transfers and actual FT response unverified. Fresh recovery measurements and authorization required.']))
save(binding,dict(status='PASS-offline-only',candidate=name,manifest_sha256=sha(manifest),hardware_verified=False,
    recursive_AVB=True,dtbo_corruption_rejected=True,dtbo_signing_reproduced=True,baseline_reproduced=True,
    filesystem_changes=False,inherited_validation=str(validation),evidence_sha256={str(p):sha(p) for p in evidence}))
save(out/'status.json',dict(status='PASS-offline-only',manifest=str(manifest),validation=str(binding)))
print('LC44 offline PASS',sha(manifest))
