#!/usr/bin/env python3
"""Rebase the reviewed FT CS0 delta onto the exact LC41 overlay; host only."""
from pathlib import Path
import hashlib,json,runpy,subprocess,struct
R=Path(__file__).resolve().parents[1]
O=R/'scratch/lc42-touch-20261213/dt-r2'
def sha(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def run(args,name):
    p=subprocess.run(list(map(str,args)),capture_output=True)
    (O/(name+'.log')).write_bytes(p.stdout+p.stderr);p.check_returncode()
    return p.stdout
O.mkdir(parents=True,exist_ok=False)
manifest=R/'manifests/lc41-usb-pmic-20261213.json';m=json.loads(manifest.read_text())
assert sha(manifest)=='14d9e3cbb7bd5a5540b4887133b9cefef15343c01eed6588eec0792d968017d2'
dtc=R/'scratch/lancelot/kernel-6.6/scripts/dtc/dtc';base=R/'scratch/lancelot-eighth-20261210/mt6768.dtb'
src=R/'scratch/lc39-preparation-20261213/combined.dts'
inspect=runpy.run_path(str(R/'scripts/inspect-android-inputs.py'))['inspect']
parse=runpy.run_path(str(R/'scripts/validate-lancelot-dt.py'))['read_fdt']
image=R/m['images']['dtbo']['path'];assert sha(image)==m['images']['dtbo']['sha256']
entry=inspect(image)['entries'][0];raw=image.read_bytes()[entry['dt_offset']:entry['dt_offset']+entry['dt_size']]
(O/'lc41-overlay.dtbo').write_bytes(raw)
run([dtc,'-I','dts','-O','dtb','-b','0','-@','-o',O/'baseline.dtbo',src],'baseline')
assert (O/'baseline.dtbo').read_bytes()==raw,'Exact LC41 overlay reproduction required'
s=src.read_text();assert s.count(' panel@0 {')==1 and s.count(' novatek@0 {')==1
s=s.replace(' panel@0 {',' lc42_touch_panel: panel@0 {\n  phandle = <0x10000>;',1)
a=s.index(' novatek@0 {');b=s.index('\n };',a)+len('\n };')
s=s[:a]+''' focaltech@0 {
  compatible = "focaltech8719P,FTS-ts-spi";
  reg = <0>;
  spi-max-frequency = <6000000>;
  interrupt-parent = <&pio>;
  interrupts = <1 2 1 0>;
  focaltech,reset-gpio = <&pio 92 0>;
  focaltech,irq-gpio = <&pio 1 0x2001>;
  focaltech,display-coords = <0 0 1080 2340>;
  focaltech,max-touch-number = <10>;
  panel = <&lc42_touch_panel>;
 };'''+s[b:]
(O/'candidate.dts').write_text(s)
for name in ['candidate','repeat']:
 run([dtc,'-I','dts','-O','dtb','-b','0','-@','-o',O/(name+'.dtbo'),O/'candidate.dts'],name)
assert sha(O/'candidate.dtbo')==sha(O/'repeat.dtbo')
for name in ['baseline','candidate']:
 run([dtc.with_name('fdtoverlay'),'-i',base,'-o',O/(name+'.merged.dtb'),O/(name+'.dtbo')],name+'-merge')
old=parse(O/'baseline.merged.dtb');new=parse(O/'candidate.merged.dtb')
nov='/spi0@1100a000/novatek@0';ft='/spi0@1100a000/focaltech@0'
assert nov in old and ft in new and nov not in new
panel=next(n for n,p in new.items() if p.get('compatible')==b'xiaomi,lancelot-j19-panel\0')
assert new[ft]['panel']==new[panel]['phandle']
assert [n for n,p in new.items() if n.startswith('/spi0@1100a000/') and p.get('reg')==struct.pack('>I',0)]==[ft]
delta=[]
for n in sorted(old.keys()|new.keys()):
 for k in sorted(old.get(n,{}).keys()|new.get(n,{}).keys()):
  before=old.get(n,{}).get(k);after=new.get(n,{}).get(k)
  if before!=after:
   delta.append(dict(node=n,property=k,before=None if before is None else before.hex(),after=None if after is None else after.hex()))
   assert n in (nov,ft,panel,'/__symbols__'),'Unrelated DT change '+n+':'+k
   if n==panel:assert k=='phandle'
   if n=='/__symbols__':assert k=='lc42_touch_panel'
report=dict(status='PASS unsigned scoped DT only; driver lifecycle implementation pending',baseline_reproduces_signed_LC41=True,single_CS0=True,panel_phandle_valid=True,deterministic=True,effective_delta=delta,inputs={str(p.relative_to(R)):sha(p) for p in [manifest,src,base,dtc,image]},outputs={str(p.relative_to(R)):sha(p) for p in [O/'candidate.dts',O/'candidate.dtbo',O/'candidate.merged.dtb']},installation_authorized=False)
(R/'reports/lc42-touch-dt-20261213.json').write_text(json.dumps(report,indent=2)+chr(10))
print('PASS exact LC41 reproduction, single FT CS0 + panel phandle only, deterministic unsigned overlay')
