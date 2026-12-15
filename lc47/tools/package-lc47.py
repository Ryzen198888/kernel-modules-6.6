#!/usr/bin/env python3
"""Recover and sign the existing LC47 embedded overlay prototype; host only."""
import copy,json,os,runpy,shutil,subprocess
from pathlib import Path
R=Path(__file__).resolve().parents[1];os.chdir(R)
s=runpy.run_path(str(R/'scripts/sign-integration-candidate.py'))
sha,parse,avb,a=[s[k] for k in ('sha','parse','avb','a')]
name='lc47-embedded-normal-overlay-20261215';O=R/'scratch'/name
mp=Path('manifests')/(name+'.json');vp=Path('reports/lc47-development-validation-binding-20261215.json')
parent=Path('manifests/lc46-suspend-null-guard-20261214.json');m=json.loads(parent.read_text())
prior=Path('reports/lc46-development-validation-binding-20261214.json');v=json.loads(prior.read_text())
assert v['manifest_sha256']==sha(parent) and v['status']=='PASS-offline-only'
assert not O.exists() and not mp.exists() and not vp.exists()
assert shutil.disk_usage(R).free > 16<<30
proto=Path('scratch/lc46-transition-prototype-r2-20261215');boot=proto/'embedded-overlay.unsigned-boot'
assert sha(boot)=='5a6e089ea7c23308362e31c3d55d5027f917421e1049908ac0c787e811b70c5b'
dtbo=Path('scratch/eleven-original-four-restoration-20261211/dtbo.img')
assert sha(dtbo)=='a8346bbe3cb99329e3ceda8dd225e6329f77ea5417fb4e0d7a7f84c8e6f3b5e2'
for p,h in s['TOOLS'].items():assert sha(p)==h
for row in m['images'].values():assert sha(row['path'])==row['sha256']
inspect=runpy.run_path('scripts/inspect-android-inputs.py')['inspect'];tree=runpy.run_path('scripts/validate-lancelot-dt.py')['read_fdt']
before=inspect(Path(m['images']['boot']['path']));after=inspect(boot)
for n in ('kernel','ramdisk','dtb'):assert before['components'][n]['sha256']==after['components'][n]['sha256']
assert tree(proto/'normal-kernel.dtb')==tree(Path('scratch/lc44-spi0-20261214/dt/candidate.merged.dtb'))
O.mkdir();(O/'status.json').write_text('{"status":"signing-host-only"}\n')
pub=R/'scratch/lc20-watchdog-handoff-20261212-r2/signed/development-public.avbpubkey';systempub=s['BASE']/'vbmeta_system.avbpubkey'
assert sha(pub)==s['PUBLIC_SHA']
chains=['--expected_chain_partition','vbmeta_system:2:'+str(systempub),'--expected_chain_partition','vbmeta_vendor:3:'+str(pub)]
oldroot=R/m['images']['vbmeta']['path'];head=parse(oldroot)[1]
for label in ('signed','reproduction-signed'):
 out=O/label;out.mkdir()
 for n,row in m['images'].items():
  if n not in ('boot','dtbo','vbmeta'):(out/(n+'.img')).symlink_to(R/row['path'])
 (out/'system_ext.img').symlink_to(s['BASE']/'system_ext.img')
 for n,source in [('boot',boot),('dtbo',dtbo)]:
  target=out/(n+'.img');shutil.copyfile(source,target)
  if n=='dtbo':avb('erase_footer','--image',target,log=out/'erase-dtbo-footer.log')
  d=next(d for d in parse(oldroot)[2] if isinstance(d,a.AvbHashDescriptor) and d.partition_name==n)
  avb('add_hash_footer','--image',target,'--partition_name',n,'--partition_size',m['images'][n]['partition_bytes'],'--hash_algorithm',d.hash_algorithm,'--salt',d.salt.hex(),*s['prop_args'](R/m['images'][n]['path']),log=out/(n+'-footer.log'))
 root=out/'vbmeta.img'
 avb('make_vbmeta_image','--output',root,'--algorithm','SHA256_RSA2048','--key',s['KEY'],'--flags',head.flags,'--rollback_index',head.rollback_index,'--rollback_index_location',head.rollback_index_location,'--chain_partition','vbmeta_system:2:'+str(systempub),'--chain_partition','vbmeta_vendor:3:'+str(pub),'--include_descriptors_from_image',out/'boot.img','--include_descriptors_from_image',out/'dtbo.img',log=out/'sign.log',sign=True)
 subprocess.run(['sudo','-n','chown',f'{os.getuid()}:{os.getgid()}',root],check=True)
 with root.open('r+b') as f:f.truncate(4096)
 s['header_contract'](oldroot,root,algorithm=1)
 keep=lambda p:[d.encode() for d in parse(p)[2] if getattr(d,'partition_name',None) not in ('boot','dtbo')]
 assert keep(oldroot)==keep(root)
 avb('verify_image','--image',root,'--follow_chain_partitions',*chains,log=out/'recursive-avb.log')
 s['copy_pad'](root,out/'vbmeta.padded.img',m['images']['vbmeta']['partition_bytes'])
for n in ('boot.img','dtbo.img','vbmeta.padded.img'):assert sha(O/'signed'/n)==sha(O/'reproduction-signed'/n)
# Authenticate embedded section and base DTB extent, then reject a changed overlay byte.
out=O/'signed';bd=next(d for d in parse(out/'vbmeta.img')[2] if isinstance(d,a.AvbHashDescriptor) and d.partition_name=='boot')
assert bd.image_size>=boot.stat().st_size
assert inspect(out/'boot.img')['components']==after['components']
neg=O/'negative';neg.mkdir()
for p in out.glob('*.img'):
 if p.name not in ('boot.img','vbmeta.padded.img'):(neg/p.name).symlink_to(p)
shutil.copyfile(out/'boot.img',neg/'boot.img')
with (neg/'boot.img').open('r+b') as f:
 f.seek(after['components']['recovery_dtbo']['offset']+100);b=f.read(1);f.seek(-1,1);f.write(bytes([b[0]^1]))
avb('verify_image','--image',neg/'vbmeta.img','--follow_chain_partitions',*chains,log=neg/'embedded-overlay-rejection.log',expect_failure=True)
images=copy.deepcopy(m['images'])
for n,file in [('boot','boot.img'),('dtbo','dtbo.img'),('vbmeta','vbmeta.padded.img')]:
 p=out/file;images[n]=dict(path=str(p.relative_to(R)),partition_bytes=p.stat().st_size,sha256=sha(p))
pins={str(p):sha(p) for p in [parent,prior,boot,dtbo,Path(__file__).relative_to(R),Path('reports/lc47-lk-load-extent-20261215.asm')]}
mp.write_text(json.dumps(dict(schema=1,name=name,parent=str(parent),images=images,only_changed_images=['boot','dtbo','vbmeta'],inputs_sha256=pins,status='signed-offline-validated-runtime-unaccepted',validation=str(vp),installation_authorized=False,boot_authorized=False,hardware_verified=False,changed_filesystem_paths={},kernel_rebuilt=False,modules_rebuilt=False),indent=2)+'\n')
evidence=[out/'recursive-avb.log',O/'reproduction-signed/recursive-avb.log',neg/'embedded-overlay-rejection.log']
vp.write_text(json.dumps(dict(status='PASS-offline-only',candidate=name,manifest_sha256=sha(mp),inherited_validation=str(prior),recursive_AVB=True,reproducible_signing=True,embedded_overlay_corruption_rejected=True,authenticated_boot_bytes=bd.image_size,normal_kernel_tree_semantically_equal=True,unchanged_kernel_ramdisk_base=True,vendor_unchanged=True,hardware_verified=False,evidence_sha256={str(p.relative_to(R)):sha(p) for p in evidence}),indent=2)+'\n')
(O/'status.json').write_text('{"status":"PASS-offline-only"}\n');print('PASS',mp,sha(mp))
