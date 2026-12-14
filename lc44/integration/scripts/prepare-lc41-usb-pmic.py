from pathlib import Path as P
import json,hashlib,subprocess,sys,os
os.umask(0o077)
def read(p):return json.loads(P(p).read_text())
def save(p,x):
 with P(p).open('x') as f:json.dump(x,f,indent=2)
def sha(p):return hashlib.sha256(P(p).read_bytes()).hexdigest()
def rep(n):return P('reports/lc40-'+n+'-20261213.json')
out=P('scratch/lc40-recovery-r2-20261213')
manifest=P('manifests/lc40-mdp-access-20261213.json');validation=rep('development-validation-binding');plan=rep('development-install-plan');approval=rep('development-install-approval')
name='lc41-usb-pmic-20261213';prep=P('scratch/lc41-preparation-20261213');result=rep('development-runtime-result');prep.mkdir()
import shutil
D=P('active/lancelot/kernel_device_modules-6.6');K=P('active/lancelot/kernel-6.6');O=P('scratch/lancelot/kernel-6.6');m=D/'drivers/input/keyboard/mtk-pmic-keys.c';build=prep/'module-v2';tool=P('tools/clang-r510928/bin/llvm-strip');dest=prep/'mtk-pmic-keys.ko'
for d in (K,D):assert subprocess.run(['git','-C',d,'symbolic-ref','-q','HEAD']).returncode==1
assert subprocess.check_output(['git','-C',D,'rev-parse','HEAD']).strip()==b'e9e26e8bff5df2e3f4b6cf9d39dcf7b80bdeaca6'
build.mkdir();shutil.copyfile(m,build/m.name);(build/'Makefile').write_text('obj-m += mtk-pmic-keys.o'+chr(10)+'LINUXINCLUDE := -I'+str(D.resolve()/'include')+' $(LINUXINCLUDE)'+chr(10));os.environ['PATH']=str(tool.parent.resolve())+':/usr/sbin:'+os.environ['PATH']
with (prep/'module-build-v2.log').open('x') as f:subprocess.run(['make','-C',K,'O='+str(O.resolve()),'M='+str(build.resolve()),'ARCH=arm64','LLVM=1','modules'],stdout=f,stderr=subprocess.STDOUT,check=True)
subprocess.run([tool,'--strip-debug',build/dest.name,'-o',dest],check=True)
sy=O/'Module.symvers';versions={l.split()[1]:int(l.split()[0],16) for l in sy.read_text().splitlines()};imports=subprocess.check_output(['/usr/sbin/modprobe','--show-modversions',dest],text=True);(prep/'imports.txt').write_text(imports);missing=[l for l in imports.splitlines() if versions.get(l.split()[1])!=int(l.split()[0],16)];print(len(imports.splitlines()),missing);assert not missing
import difflib,xml.etree.ElementTree as ET
inv=P('scratch/lc40-mdp-access-20261213/vendor-inventory.json');v=read(inv);md='/lib/modules/6.6.144-4k-g9e7deb2ef421/';changes=[];diff=[];pins=[m,sy,tool,inv,dest,prep/'imports.txt',P('/usr/sbin/modprobe'),P('/usr/sbin/debugfs'),manifest,result,build/'Makefile',O/'.config',P('tools/clang-r510928/bin/clang'),P('scripts/prepare-lc41-usb-pmic.py')]
for t in ['/etc/vintf/manifest/android.hardware.usb.gadget-service.xml','/etc/vintf/manifest/android.hardware.usb-service.mediatek.xml','/etc/init/init.lancelot-k66.rc',md+'modules.load.later']:
 data=subprocess.check_output(['/usr/sbin/debugfs','-R','cat '+t,read(manifest)['images']['vendor']['path']],stderr=subprocess.DEVNULL);assert hashlib.sha256(data).hexdigest()==v[t]['sha256'];a=data.decode();src=prep/P(t).name
 if t.endswith('.xml'):
  tree=ET.fromstring(a);assert len(tree)==1 and tree[0].findtext('name') in ['android.hardware.usb','android.hardware.usb.gadget'];b=a[:a.index('    <hal')]+'    <!-- Diagnostic USB uses the authenticated early binder. -->'+chr(10)+a[a.index('</manifest>'):];assert len(ET.fromstring(b))==0
 else:
  line=('    insmod /vendor'+md if t.endswith('.rc') else '')+'rtc_mt6397.ko'+chr(10);assert a.count(line)==1 and dest.name not in a;b=a.replace(line,line+line.replace('rtc_mt6397.ko',dest.name))
 src.write_text(b);pins.append(src);changes.append(dict(source=str(src),target=t));diff.extend(difflib.unified_diff(a.splitlines(True),b.splitlines(True),'a/vendor'+t,'b/vendor'+t))
patch=P('patches/'+name+'.patch');patch.open('x').writelines(diff);pins.append(patch);changes.append(dict(source=str(dest),target=md+dest.name,metadata_from=md+'rtc_mt6397.ko'))
save(prep/'spec.json',dict(name=name,parent=str(manifest),max_generated_bytes=3<<30,changes=dict(vendor=changes),inventories=dict(vendor=str(inv)),inputs_sha256={str(p):sha(p) for p in pins},new_kernel_or_module_build=True,runtime_scope='Test USB framework fallback with sole authenticated early binder, PMIC power and volume up key registration and wake.',limitations=['Diagnostic only. Normal USB HAL functions and VINTF compatibility unverified. Existing DT selects one-key long press. FT held until shared power on the current boot is established.']))