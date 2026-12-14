#!/usr/bin/env python3
"""LC42 focused build review and vendor file delta. Run from the workspace root."""
from pathlib import Path as P
import difflib, hashlib, json, subprocess


def sha(p):
    with P(p).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def read(p):
    return json.loads(P(p).read_text())


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def delta(old, new, name):
    return ''.join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                   'a/' + name if old else '/dev/null', 'b/' + name))


assert __debug__
root = P('scratch/lc42-touch-20261213')
out = root / 'payload'
parent = P('manifests/lc41-usb-pmic-20261213.json')
assert sha(parent) == '14d9e3cbb7bd5a5540b4887133b9cefef15343c01eed6588eec0792d968017d2'
inv = P('scratch/lc41-usb-pmic-20261213/vendor-inventory.json')
v = read(inv)
rel = '6.6.144-4k-g9e7deb2ef421'
md = '/lib/modules/' + rel + '/'
ft = 'focaltech_ft8719p.ko'
j19 = 'panel_xiaomi_lancelot_j19.ko'
panel = root / 'panel'
pj = panel / 'drivers/gpu/drm/panel/panel-xiaomi-lancelot-j19.ko'
pr = read('reports/lc42-panel-build-result-20261213.json')
assert sha(pj) == pr['module_sha256'] and sha(pj.with_suffix('.c')) == pr['source_sha256']
assert sha(panel/'Module.symvers') == pr['module_symvers_sha256']
base = P('scratch/lc26-ft8719p-module-20261212/focaltech_spi')
src = P('active/lancelot-ft8719p/kernel_device_modules-6.6/lc42/focaltech_spi')
k = P('scratch/lancelot/kernel-6.6')
clang = P('tools/clang-r510928/bin')
firmware = '/firmware/focaltech_ts_fw_huaxing.bin'
fwsha = '06bfbb2f05ead9225d969347e98f7274d075e13e286e3e829aa81b178ea3f750'
assert v[firmware]['sha256'] == fwsha and v[firmware]['size'] == 131072
assert v[md+ft]['sha256'] == sha(base/ft)
dt = P('reports/lc42-touch-dt-20261213.json')
for path, digest in read(dt)['outputs'].items():
    assert sha(path) == digest
pins = [parent, inv, dt, *map(P, read(dt)['outputs']), k/'.config', clang/'clang', clang/'llvm-strip',
        P('/usr/sbin/modprobe'), P('/usr/sbin/modinfo'), P('/usr/sbin/debugfs'),
        P('scripts/prepare-lc42-touch-dt.py'), P('scripts/build-lc42-ft.sh'), P(__file__).resolve().relative_to(P.cwd()),
        P('reports/lc42-ft-build-3-20261213.log'), P('reports/lc42-panel-build-result-20261213.json'),
        panel/'Makefile', panel/'include/linux/lancelot_j19_touch.h', pj.with_suffix('.c'), pj, root/'ft-build'/ft,
        src.parents[1]/'include/linux/xiaomi_lcm.h', P('scripts/collect-lc42-runtime.py'),
        P('reports/lc42-observer-tests-r2-20261213.log'), P('scripts/tests/test-lc42-runtime.py')]
for p in [k/'.config', k/'Module.symvers', clang/'clang', clang/'llvm-strip']:
    assert sha(p) == read(parent)['inputs_sha256'][str(p)]
assert 'CONFIG_CFI_CLANG=y' in (k/'.config').read_text()
assert sha(read(panel/'source-binding.json')['source']) == read(panel/'source-binding.json')['source_sha256']
patch = (panel/'interlock.patch').read_text()
hdr = 'include/linux/lancelot_j19_touch.h'
patch += delta('', (panel/hdr).read_text(), hdr)
for p in sorted(src.iterdir()):
    if p.suffix not in ('.c', '.h') and p.name != 'Makefile':
        continue
    assert sha(p) == sha(root/'ft-build'/p.name)
    pins.extend([p, base/p.name])
    patch += delta((base/p.name).read_text(encoding='latin1'), p.read_text(encoding='latin1'),
                   'drivers/input/touchscreen/focaltech_spi/'+p.name)
symbols = {}
for p in [k/'Module.symvers', panel/'extra-Module.symvers', panel/'Module.symvers']:
    pins.append(p)
    for line in p.read_text().splitlines():
        crc, symbol, provider = line.split()[:3]
        symbols[symbol] = (int(crc, 16), P(provider).name.replace('-', '_'))
changes = []
sequences = []
out.mkdir()
for target in ['/etc/init/init.lancelot-k66.rc', md+'modules.load.later']:
    p = P('scratch/lc41-preparation-20261213')/P(target).name
    assert sha(p) == v[target]['sha256']
    before = p.read_text()
    line = ('    insmod /vendor'+md if target.endswith('.rc') else '')+'tp_common.ko\n'
    assert before.count(line) == 1 and ft not in before
    after = before.replace(line, line+line.replace('tp_common.ko',ft))
    patch += delta(before, after, 'vendor'+target)
    dest = out/p.name
    dest.write_text(after)
    pins.extend([p, dest])
    changes.append(dict(target=target, source=str(dest)))
    sequences.append([P(l.strip()).name.replace('-', '_') for l in after.splitlines() if l.endswith('.ko')])
checks = {}
for mod, raw, cmd in [(ft, root/'ft-build'/ft, root/'ft-build/.focaltech_core.o.cmd'),
                      (j19, pj, pj.with_name('.'+pj.stem+'.o.cmd'))]:
    dest = out/mod
    assert '-fsanitize=kcfi' in cmd.read_text()
    subprocess.run([clang/'llvm-strip', '--strip-debug', raw, '-o', dest], check=True)
    def info(key):
        return output('/usr/sbin/modinfo','-F',key,dest)
    assert info('name') == dest.stem and info('vermagic') == rel+' SMP preempt mod_unload modversions aarch64'
    deps = info('depends').replace('-', '_').split(',')
    for seq in sequences:
        assert seq.count(mod) == 1
        for d in deps + (['spi_mt65xx','hqsysfs'] if mod == ft else []):
            assert seq.index(d+'.ko') < seq.index(mod), d
    versions = output('/usr/sbin/modprobe','--show-modversions',dest)
    imports = out/(mod+'.imports')
    imports.write_text(versions+'\n')
    for line in versions.splitlines():
        crc, sym = line.split()
        assert int(crc,16) == symbols[sym][0] and symbols[sym][1] in deps+['vmlinux'], sym
    assert 'module_layout' in versions
    if mod == ft:
        assert info('firmware') == P(firmware).name and 'lancelot_j19_touch_ready' in versions
    pins.extend([dest, imports])
    changes.append(dict(target=md+mod, source=str(dest)))
    checks[mod] = dict(imports=len(versions.splitlines()), depends=deps, sha256=sha(dest), kcfi=True)
print(checks)
assert sha(root/'dt-r2/candidate.dtbo') == sha(root/'dt-r2/repeat.dtbo')
patchfile = P('patches/lc42-touch-20261213.patch')
patchfile.open('xb').write(patch.encode('latin1'))
dtpatch = P('patches/lc42-touch-dt-20261213.patch')
dtpatch.open('x').write(delta(P('scratch/lc39-preparation-20261213/combined.dts').read_text(),
                              (root/'dt-r2/candidate.dts').read_text(), 'combined.dts'))
review = P('reports/lc42-module-review-20261213.json')
review.open('x').write(json.dumps(dict(modules=checks, load_order_checked=True, firmware_sha256=fwsha),indent=2)+'\n')
pins.extend([review, patchfile, dtpatch])
spec = dict(name='lc42-touch-vendor-20261213', parent=str(parent), max_generated_bytes=3<<30,
            changes={'vendor':changes}, inventories={'vendor':str(inv)},
            inputs_sha256={str(p):sha(p) for p in pins}, new_kernel_or_module_build=True,
            runtime_scope='Intermediate vendor only. Combine with LC42 FT CS0 DTBO before use.',
            limitations=['LK alone does not activate touch. Physical wake, controller, Android and Settings unverified.'])
(out/'spec.json').write_text(json.dumps(spec,indent=2)+'\n')
