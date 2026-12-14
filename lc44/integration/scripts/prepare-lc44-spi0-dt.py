#!/usr/bin/env python3
"""Prepare and compare the LC44 SPI0 default state against signed LC43."""
from pathlib import Path
import difflib, hashlib, json, runpy, struct, subprocess
R=Path(__file__).resolve().parents[1]
O=R/'scratch/lc44-spi0-20261214/dt'
patch=R/'patches/lc44-spi0-20261214.patch'
review=R/'reports/lc44-spi0-dt-20261214.json'
manifest=R/'manifests/lc43-input-vendor-20261213.json'
dtc=R/'scratch/lancelot/kernel-6.6/scripts/dtc/dtc'
merge=dtc.with_name('fdtoverlay')
base=R/'scratch/lancelot-eighth-20261210/mt6768.dtb'
src=R/'scratch/lc42-touch-20261213/dt-r2/candidate.dts'
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def run(tool,name,*args):
    with (O/(name+'.log')).open('xb') as f:
        subprocess.run([tool,*args],stdout=f,stderr=subprocess.STDOUT,check=True)
assert __debug__ and not patch.exists() and not review.exists()
assert sha(manifest)=='3164ca55a2859be6d0833240d3468a1b1d7c4ad3c8505eaf7149a29c3f103aca'
prev=json.loads((R/'reports/lc42-touch-dt-20261213.json').read_text())
for p in (base,dtc,src):assert sha(p)==(prev['inputs']|prev['outputs'])[str(p.relative_to(R))]
assert sha(merge)=='2dbce1bb797b21ddf5e81bf0dd24602cbb1a3752c6b8e80b2ae478956fa93146'
image=json.loads(manifest.read_text())['images']['dtbo']
path=R/image['path'];assert sha(path)==image['sha256']
inspect=runpy.run_path(str(R/'scripts/inspect-android-inputs.py'))['inspect']
parse=runpy.run_path(str(R/'scripts/validate-lancelot-dt.py'))['read_fdt']
entry,=inspect(path)['entries'];raw=path.read_bytes()[entry['dt_offset']:entry['dt_offset']+entry['dt_size']]
O.mkdir(parents=True,exist_ok=False)
original=src.read_text()
# Preserve every previous local phandle, including the explicit J19 panel handle.
source=original+'''
&pio {
 lc44_spi0_default: spi0-default {
  phandle = <0x10001>;
  pins {
   pinmux = <0x2001 0x2101 0x2201 0x2301>; /* MI, CSB, MO, CLK */
  };
 };
};

&spi0 {
 pinctrl-names = "default";
 pinctrl-0 = <&lc44_spi0_default>;
};
'''
(O/'candidate.dts').write_text(source)
for name in ('baseline','candidate','repeat'):
    run(dtc,name,'-I','dts','-O','dtb','-b','0','-@','-o',O/(name+'.dtbo'),src if name=='baseline' else O/'candidate.dts')
assert (O/'baseline.dtbo').read_bytes()==raw
assert sha(O/'candidate.dtbo')==sha(O/'repeat.dtbo')
for name in ('baseline','candidate'):
    run(merge,name+'-merge','-i',base,'-o',O/(name+'.merged.dtb'),O/(name+'.dtbo'))
old=parse(O/'baseline.merged.dtb');new=parse(O/'candidate.merged.dtb')
spi='/spi0@1100a000';state='/pinctrl/spi0-default';group=state+'/pins'
assert new.keys()-old.keys()=={state,group} and old.keys()<=new.keys()
handle=new[state]['phandle']
assert len(handle)==4 and [n for n,a in new.items() if a.get('phandle')==handle]==[state]
expected={(state,'phandle'):handle,(group,'pinmux'):struct.pack('>4I',0x2001,0x2101,0x2201,0x2301),
          (spi,'pinctrl-names'):b'default\0',(spi,'pinctrl-0'):handle,('/__symbols__','lc44_spi0_default'):state.encode()+b'\0'}
flat=lambda tree:{(n,k):v for n,a in tree.items() for k,v in a.items()}
a,b=flat(old),flat(new)
assert a.items()<=b.items() and dict(b.items()-a.items())==expected
pio=new['/pinctrl']['phandle']
for i in range(32,36):
    assert [n for n,p in new.items() for (v,) in struct.iter_unpack('>I',p.get('pinmux',b'')) if v>>8==i]==[group]
    assert not any(pio+struct.pack('>I',i) in v for v in b.values())
patch.write_text(''.join(difflib.unified_diff(original.splitlines(True),source.splitlines(True),'a/candidate.dts','b/candidate.dts')))
pins=lambda paths:{str(p.relative_to(R)):sha(p) for p in paths}
review.write_text(json.dumps(dict(status='PASS offline only',reproduced_LC43=True,deterministic=True,
    inputs=pins([manifest,src,dtc,merge,base,path,Path(__file__).resolve(),R/'scripts/inspect-android-inputs.py',R/'scripts/validate-lancelot-dt.py']),
    outputs=pins([patch,O/'candidate.dts',O/'candidate.dtbo',O/'candidate.merged.dtb']),
    added_properties=[dict(node=n,property=k,hex=v.hex()) for (n,k),v in expected.items()],changed_or_removed_properties=0,
    existing_pinmux_or_pio_gpio_references_32_35=False,hardware_verified=False),indent=2)+'\n')
print('PASS',sha(review))
