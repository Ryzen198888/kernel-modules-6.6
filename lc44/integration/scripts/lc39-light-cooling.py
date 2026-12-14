#!/usr/bin/env python3
"""Build the Lancelot LM and LED191 providers against frozen LC38 interfaces."""
import hashlib, json, os, runpy, shutil, struct, subprocess
from pathlib import Path

R = Path(__file__).resolve().parents[1]
os.chdir(R)
src = R / 'active/lc39-light-cooling/kernel_device_modules-6.6'
out = R / 'scratch/lc39-light-cooling'
mod = out / 'module'
base = R / 'active/lancelot/kernel_device_modules-6.6'
ksrc = R / 'active/lancelot/kernel-6.6'
kout = R / 'scratch/lancelot/kernel-6.6'
llvm = R / 'tools/clang-r510928/bin'
os.environ['PATH'] = str(llvm)+os.pathsep+os.environ['PATH']
fragment = R / 'patches/lc39-light-cooling-led191-20261213.dtsi'
patch = R / 'patches/lc39-light-cooling-20261213.patch'
old = R / 'scratch/lc39-display-touch-20261213'
extra = old / 'module/extra-Module.symvers'
external = R / 'scratch/lancelot-seventh-20261210/cmdq-external-Module.symvers'
assert shutil.disk_usage(R).free > (15<<30)+(100<<20)
mod.mkdir(exist_ok=True,parents=True)

def run(args,log):
    result = subprocess.run(list(map(str,args)),capture_output=True)
    (out / (log+'.log')).write_bytes(result.stdout+result.stderr)
    if result.returncode:
        print(result.stderr.decode()[-1200:])
        result.check_returncode()
    return result.stdout.decode()

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

commit = run(['git','-C',src,'rev-parse','HEAD'],'commit').strip()
assert commit == 'e9e26e8bff5df2e3f4b6cf9d39dcf7b80bdeaca6'
run(['git','-C',src,'diff','--check'],'diff-check')
diff = run(['git','-C',src,'diff'],'source-diff')
assert diff == patch.read_text()
inputs = [fragment,patch,extra,external,kout/'.config',kout/'Module.symvers',llvm/'clang',Path(__file__)]
for p in (src/'drivers').rglob('*'):
    if not p.is_file():
        continue
    inputs.append(p)
    dst = mod / p.relative_to(src)
    dst.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(p,dst)
(mod / 'Makefile').write_text(f'''obj-m += drivers/video/backlight/lm3697.o
obj-m += drivers/misc/mediatek/power_throttling/mtk_bp_thl.o
obj-m += drivers/misc/mediatek/flashlight/flashlight.o
drivers/misc/mediatek/flashlight/flashlight-y := drivers/misc/mediatek/flashlight/flashlight-core.o drivers/misc/mediatek/flashlight/flashlight-device.o
obj-m += drivers/misc/mediatek/flashlight/flashlights-led191.o
subdir-ccflags-y += -I{base}/include -I{base}/drivers/gpu/drm/mediatek/mediatek_v2
subdir-ccflags-y += -I{mod}/drivers/misc/mediatek/power_throttling -I{mod}/drivers/misc/mediatek/pbm
''')
syms = mod / 'extra-Module.symvers'
syms.write_text(extra.read_text()+''.join(s for s in external.read_text().splitlines(True) if s.split()[1] in {'kicker_pbm_by_flash','register_low_battery_notify','register_battery_oc_notify'}))
run(['make','-C',ksrc,'O='+str(kout),'M='+str(mod),'ARCH=arm64','LLVM=1','KBUILD_EXTRA_SYMBOLS='+str(syms),'-j4','modules'],'build')
print('Strict module build complete')
