#!/usr/bin/env python3
"""Build the Lancelot battery path against the frozen LC38 ABI."""
import hashlib, json, os, shutil, subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
os.chdir(root)
src = root / 'active/lc39-battery/kernel_device_modules-6.6'
power = src / 'drivers/power/supply'
work = root / 'scratch/lc39-battery'
mod = work / 'module'
ksrc = root / 'active/lancelot/kernel-6.6'
kout = root / 'scratch/lancelot/kernel-6.6'
aux = src / 'drivers/iio/adc/mt635x-auxadc.c'
rtc = src / 'drivers/rtc/rtc-mt6397.c'
llvm = root / 'tools/clang-r510928/bin'
exports = root / 'scratch/lancelot/ninth-retained-exports/Module.symvers'
patch = root / 'patches/lc39-battery-20261213.patch'
os.environ['PATH'] = str(llvm) + os.pathsep + os.environ['PATH']
assert shutil.disk_usage(root).free > (16 << 30)
mod.mkdir(parents=True, exist_ok=True)
release = (kout/'include/config/kernel.release').read_text().strip()
assert release == '6.6.144-4k-g9e7deb2ef421'
vendor = work / 'vendor/lib/modules' / release
vendor.mkdir(parents=True, exist_ok=True)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def git(*args):
    return subprocess.check_output(['git', '-C', src, *args])

commit = git('rev-parse', 'HEAD').decode().strip()
assert commit == 'e9e26e8bff5df2e3f4b6cf9d39dcf7b80bdeaca6'
shutil.copyfile(rtc, mod/rtc.name)
shutil.copyfile(aux, mod/aux.name)
git('diff', '--check')
assert patch.read_bytes() == git('diff')
inputs = [patch, rtc, aux, exports, kout/'.config', kout/'Module.symvers', llvm/'clang',
          llvm/'llvm-strip', Path(__file__), power/'Makefile']
for name in ['mtk_battery', 'mtk_battery_interface', 'mt6358-gauge',
             'mtk_battery_algo', 'mtk_battery_daemon', 'mtk_battery_coulomb_service',
             'mtk-battery-manager', 'smb1351-charger']:
    inputs.append(power/(name + '.c'))
for path in [*inputs[-8:], *power.glob('*.h')]:
    if path.suffix == '.h':
        inputs.append(path)
    shutil.copyfile(path, mod/path.name)
make = (power / 'Makefile').read_text().replace('$(DEVICE_MODULES_PATH)', str(src))
(mod/'Makefile').write_text(f'''obj-m += mt635x-auxadc.o rtc-mt6397.o mt6358_battery.o mtk_battery_manager.o smb1351-charger.o
NOSTDINC_FLAGS += -I{src}/include
''' + ''.join(line for line in make.splitlines(keepends=True) if line.startswith(
    ('subdir-ccflags-y +=', 'mt6358_battery-objs :=', 'mtk_battery_manager-objs :='))))
sym = mod / 'extra-Module.symvers'
sym.write_text(''.join(line for line in exports.read_text().splitlines(keepends=True)
                       if line.split()[2].split('/')[-1] in {'aee_aed', 'pmic_lbat_service'}))
with (work/'build.log').open('wb') as log:
    subprocess.run(['make', '-C', ksrc, f'O={kout}', f'M={mod}', 'ARCH=arm64', 'LLVM=1',
                    f'KBUILD_EXTRA_SYMBOLS={sym}', '-j6', 'modules'], check=True,
                   stdout=log, stderr=subprocess.STDOUT)
outputs = {}
for module in [mod/'mt635x-auxadc.ko', mod/'rtc-mt6397.ko', mod/'mt6358_battery.ko', mod/'smb1351-charger.ko', mod/'mtk_battery_manager.ko']:
    target = vendor/module.name.replace('-', '_')
    subprocess.run([llvm/'llvm-strip', '--strip-debug', module, '-o', target], check=True)
    outputs[str(target.relative_to(root))] = sha(target)
manifest = dict(commit=commit, release=release, inputs={str(p.relative_to(root)):sha(p) for p in inputs},
                outputs=outputs)
(work/'manifest.json').write_text(json.dumps(manifest, sort_keys=True, indent=2)+'\n')
print(outputs)
