#!/usr/bin/env python3
"""Prepare the LC39 vendor delta and merged overlay. Host only."""
import json, hashlib, subprocess, runpy, shutil, os, struct
from pathlib import Path

R = Path(__file__).resolve().parents[1]
P = Path('manifests/lc38-btif-route-20261213.json')
V = Path('reports/lc38-development-validation-binding-20261213.json')
B = Path('scratch/lc39-battery')
L = Path('scratch/lc39-light-cooling/module/drivers')
D = Path('scratch/lc39-display-touch-20261213/dt')
O = Path('scratch/lc39-preparation-20261213')
INV = Path('scratch/lc37-independent-evidence-20261213/vendor-inventory.json')
REL = '6.6.144-4k-g9e7deb2ef421'
MD = '/lib/modules/'+REL+'/'
LOADER = '/etc/init/init.lancelot-k66.rc'
FRAGMENT = Path('patches/lc39-light-cooling-led191-20261213.dtsi')
NAME = 'lc39-thermal-display-20261213'
PQ = Path('reports/lc39-pq-tinyxml-20261213.json')

def sha(p):
    with Path(p).open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def read(p): return json.loads(Path(p).read_text())
def save(p,x): Path(p).write_text(json.dumps(x,indent=2)+'\n')

def tree():
    review=read('reports/lc39-backlight-review-20261213.json')
    for path in [D/'candidate.dtbo',D/'candidate.merged.dtb']:
        assert sha(path)==review['identities'][str(path)]
    dtc=Path('scratch/lancelot/kernel-6.6/scripts/dtc/dtc')
    base=Path('scratch/lancelot-eighth-20261210/mt6768.dtb')
    for name in ['gpio43','combined','repeat']:
        f=O/(name+'.dts')
        f.write_bytes((D/'candidate.pre.dts').read_bytes()+(b'\n'+FRAGMENT.read_bytes() if name!='gpio43' else b''))
        with (O/(name+'.log')).open('wb') as log:
            subprocess.run([dtc,'-I','dts','-O','dtb','-b','0','-@','-o',f.with_suffix('.dtbo'),f],check=True,stderr=log)
    assert sha(O/'gpio43.dtbo')==sha(D/'candidate.dtbo')
    assert sha(O/'combined.dtbo')==sha(O/'repeat.dtbo')
    subprocess.run([dtc.with_name('fdtoverlay'),'-i',base,'-o',O/'combined.dtb',O/'combined.dtbo'],check=True)
    parse=runpy.run_path('scripts/validate-lancelot-dt.py')['read_fdt']
    old=parse(D/'candidate.merged.dtb'); new=parse(O/'combined.dtb')
    node='/flashlights_led191'
    assert {k:v for k,v in new.items() if k in old}==old
    assert new.keys()-old.keys()=={node,node+'/channel-0',node+'/channel-1'}
    cell=lambda i:struct.pack('>I',i)
    gpio=lambda i:new['/pinctrl']['phandle']+cell(i)+cell(0)
    assert new[node]=={'status':b'okay\0','compatible':b'xiaomi,lancelot-led191\0','enable-gpios':gpio(152),'select-gpios':gpio(153)}
    for i in [0,1]:
        assert new[node+'/channel-'+str(i)]==dict(type=cell(0),ct=cell(i),part=cell(0))
    assert new['/bp-thl'].get('status',b'okay\0')==b'okay\0'
    gauge='/pwrap@1000d000/mt6358-pmic/mtk_gauge'
    assert new['/battery-manager']['gauge1']==new[gauge]['phandle']
    charger=next(v for v in new.values() if v.get('compatible')==b'qcom,smb1351-charger\0')
    assert charger['phandle']==new[gauge]['charger']==new['/battery-manager']['charger']
    assert charger['input-current-limit-microamp']==cell(500000)
    save(O/'dt-review.json',dict(gpio43=review['effective_delta'],led191={k:{p:b.hex() for p,b in new[k].items()} for k in sorted(new.keys()-old.keys())},baseline_gpio43_reproduced=True,deterministic=True))
    return [dtc,dtc.with_name('fdtoverlay'),base,D/'candidate.pre.dts',D/'candidate.dtbo',D/'candidate.merged.dtb',FRAGMENT,O/'combined.dtbo',O/'combined.dtb',O/'dt-review.json']

def reorder(text,prefix):
    def line(name): return prefix+name+'.ko\n'
    def after(anchor,names):
        nonlocal text
        assert text.count(line(anchor))==1
        text=text.replace(line(anchor),line(anchor)+''.join(map(line,names)))
    assert text.count(line('mt6358_battery'))==1
    text=text.replace(line('mt6358_battery'),'')
    after('mt635x_auxadc',['rtc_mt6397'])
    after('smb1351_charger',['mt6358_battery','mtk_battery_manager'])
    after('lm3697',['mtk_bp_thl','flashlight','flashlights-led191'])
    return text


def main():
    os.chdir(R)
    assert __debug__ and shutil.disk_usage(R).free > 18<<30
    O.mkdir(exist_ok=True)
    assert not (O/'spec.json').exists()
    assert read(V)['manifest_sha256']==sha(P) and read(V)['status'].startswith('PASS')
    inv=read(INV); vendor=read(P)['images']['vendor']
    assert sha(vendor['path'])==vendor['sha256']
    assert sha(INV)==read('reports/lc37-development-validation-binding-20261213.json')['evidence_sha256'][str(INV)]
    pins=tree()+[P,V,INV,PQ,B/'manifest.json',Path('scripts/spec-lc39.py'),Path('scripts/package-lc39.py'),
        Path('scripts/collect-lc39-runtime.py'),Path('scripts/validate-active-init.py'),Path('scripts/validate-lancelot-dt.py'),
        Path('scripts/build-lc39-battery.py'),Path('scripts/build-lc39-temperature.sh'),Path('scripts/lc39-light-cooling.py'),
        Path('scripts/lc39-pq-tinyxml.py'),Path('reports/lc39-pq-tinyxml-replay-20261213.json'),
        Path('reports/lc39-backlight-review-20261213.json'),Path('reports/lc39-observer-tests-20261213.log'),
        Path('scratch/lancelot/kernel-6.6/Module.symvers'),Path('scratch/lancelot/kernel-6.6/.config'),
        Path('tools/clang-r510928/bin/llvm-strip'),Path('scripts/pack-dtbo-diagnostic.py'),Path('scripts/inspect-android-inputs.py')]
    pins.extend(Path('patches').glob('lc39-*.patch'))
    changes=[]
    def add(src,target,meta=None):
        row=dict(source=str(src),target=target)
        if target not in inv:
            assert meta in inv
            row['metadata_from']=meta
        changes.append(row); pins.append(src)
    for key in [LOADER,MD+'modules.load.later']:
        data=subprocess.check_output(['/usr/sbin/debugfs','-R','cat '+key,vendor['path']],stderr=subprocess.DEVNULL)
        assert hashlib.sha256(data).hexdigest()==inv[key]['sha256']
        src=O/Path(key).name
        src.write_text(reorder(data.decode(),'    insmod /vendor'+MD if key==LOADER else ''))
        add(src,key)
    for row in read(PQ)['files']:
        src=Path(row['output']).relative_to(R)
        assert sha(src)==row['sha256'] and sha(row['source'])==row['source_sha256']
        if row['target'] in inv: assert inv[row['target']]['sha256']==row['source_sha256']
        add(src,row['target'],'/lib64/libtinyxml2.so')
    assert read('reports/lc39-pq-tinyxml-replay-20261213.json')['corrected']['overflow'] is False
    for p,h in read(B/'manifest.json')['inputs'].items(): assert sha(p)==h,p
    mods=[]
    for p,h in read(B/'manifest.json')['outputs'].items():
        assert sha(p)==h,p
        mods.append(Path(p))
    mods.append(Path('scratch/lc39-temperature/thermal_monitor.ko'))
    light=Path('reports/lc39-light-cooling-20261213.json')
    pins.extend([light,Path('reports/lc39-battery-20261213.md'),B/'replay.log'])
    for src in sorted(L.rglob('*.ko')):
        assert sha(src)==read(light)['modules'][str(src)]['sha256']
        dest=O/src.name
        subprocess.run(['tools/clang-r510928/bin/llvm-strip','--strip-debug',src,'-o',dest],check=True)
        mods.append(dest);pins.append(src)
    assert {m.stem for m in mods}=={'mt635x_auxadc','mt6358_battery','smb1351_charger','mtk_battery_manager','rtc_mt6397',
                                    'thermal_monitor','lm3697','mtk_bp_thl','flashlight','flashlights-led191'}
    conf=Path('scratch/lc39-light-cooling/thermald-devices.conf')
    assert inv['/etc/thermald-devices.conf']['sha256']=='93ccbf63475ce98d7093d9ef6140e31515c787e55149a352638efce4c3dd3a99'
    assert sha(conf)=='e6a4123ee1451fd9858001e48d6369c20e51e189fb5e935627282bcdb7e23647'
    add(conf,'/etc/thermald-devices.conf')
    pins.extend([Path('scratch/lc39-resume-20261213/modules.txt'),Path('scratch/lc39-temperature/providers.symvers'),
                 Path('scratch/lc39-light-cooling/module/extra-Module.symvers'),Path('scratch/lc39-light-cooling/module/Module.symvers'),
                 Path('scratch/lc39-battery/module/extra-Module.symvers'),Path('scripts/prepare-lc32-pq.py'),
                 Path('/usr/sbin/modprobe'),Path('/usr/sbin/modinfo'),Path('/usr/bin/readelf')])
    for mod in mods: add(mod,MD+mod.name,MD+'lm3697.ko')
    for w,patch in [('light-cooling/kernel_device_modules-6.6','light-cooling'),('battery/kernel_device_modules-6.6','battery'),('temperature','battery-temperature')]:
        wd='active/lc39-'+w
        assert subprocess.check_output(['git','-C',wd,'rev-parse','HEAD']).decode().strip()==read(B/'manifest.json')['commit']
        assert subprocess.check_output(['git','-C',wd,'diff'])==Path('patches/lc39-'+patch+'-20261213.patch').read_bytes()
    spec=dict(name='lc39-vendor-stage-20261213',parent=str(P),max_generated_bytes=3<<30,
              changes={'vendor':changes},inventories={'vendor':str(INV)},inputs_sha256={str(p):sha(p) for p in pins},
              new_kernel_or_module_build=True,runtime_scope='Intermediate vendor stage only. Use combined LC39 manifest.',
              limitations=['Diagnostic hardware trial pending. FT8719P held for the normal J19 shared-power lifecycle.'])
    save(O/'spec.json',spec)
    print('Pinned',len(changes),'vendor changes and combined DT')

if __name__=='__main__': main()
