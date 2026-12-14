#!/usr/bin/env python3
"""Check the retained allocator shape and the existing module binaries in loader order."""
import hashlib, json, runpy, struct, subprocess
from pathlib import Path

if not __debug__:
    raise SystemExit('Assertions required')

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

p = Path('scratch/lc34-preparation-20261213')
base = Path('scratch/lc33-pq-import-20261213/vendor-inventory.json')
assert sha(base) == '4ac08c71fe0e176fbc6b5c16a54f2b319b4a444ef4585e85fde2e0a8d0ff7faf'
inv = json.loads(base.read_bytes())
prior = json.loads(Path('reports/lc31-mali-ged-abi-20261213.json').read_bytes())
sym = Path('scratch/lancelot/kernel-6.6/Module.symvers')
assert sha(sym) == prior['symvers_sha256']
crc = {z[1]:(int(z[0],16), 'vmlinux') for z in map(str.split,sym.read_text().splitlines()) if z[2]=='vmlinux'}
loader = Path('patches/lancelot/lc34-init.lancelot-k66.rc')
order = {Path(l.split()[1]).stem:i for i,l in enumerate(loader.read_text().splitlines(),1) if l.strip().startswith('insmod ')}
exports = runpy.run_path('scripts/lc28-panel-validate.py')['exports']
class CachedPath(type(Path())):
    def read_bytes(self):
        if not hasattr(self, 'buf'):
            self.buf = super().read_bytes()
        return self.buf

def provide(path):
    for name, value in exports(CachedPath(path)).items():
        crc[name] = value, path.stem

moddir = '/lib/modules/6.6.144-4k-g9e7deb2ef421/'
providers, additions = {}, []
for original in prior['providers']:
    f = Path(original)
    if f.name == 'mediatek_drm.ko':
        f = p/f.name
    assert sha(f) == inv[moddir+f.name]['sha256'], f
    providers[str(f)] = sha(f)
    provide(f)
for row in prior['proposed_only']:
    f = Path(row['path'])
    assert sha(f) == row['sha256'] and moddir+f.name not in inv
    data = subprocess.check_output(['/usr/sbin/modprobe','--show-modversions',f], text=True)
    refs = {name:int(value,16) for value,name in map(str.split,data.splitlines())}
    assert len(refs)==row['imports'] and order[f.stem] < order['mali_kbase']
    for name, value in refs.items():
        actual, owner = crc[name]
        assert value == actual and (owner=='vmlinux' or order[owner]<order[f.stem]), (name,owner)
    provide(f)
    additions.append(dict(source=str(f),sha256=sha(f),imports=len(refs),line=order[f.stem],
                          providers=sorted({crc[n][1] for n in refs})))
assert [x['imports'] for x in additions]==[36,36,227]
libs = ['/lib64/libged.so','/lib64/libgralloc_extra.so'] + [
    '/lib64/hw/android.hardware.graphics.'+n+'@4.0-impl-mediatek.so' for n in ('allocator','mapper')]
for path in libs:
    assert sha(p/'vendor'/path[1:]) == inv[path]['sha256']
regions = struct.unpack_from('<18I',(p/'vendor/lib64/libgralloc_extra.so').read_bytes(),0x637c)
assert min(regions)>0 and max(regions)<=8192
print(json.dumps(dict(status='PASS',loader_sha256=sha(loader),symvers_sha256=sha(sym),providers=providers,
                      modules=additions,regions=regions,retained={k:inv[k]['sha256'] for k in libs}),indent=2))
