#!/usr/bin/env python3
"""Match the Gale AIDL service to LC33's private composer3 provider, host only.

Run from project root. Peak scratch below 2 MiB. Keep the output with LC34.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import runpy
import struct
import subprocess

if not __debug__:
    raise SystemExit('Checks required')
ap = argparse.ArgumentParser()
ap.add_argument('--out', type=Path, default=Path('scratch/lc34-composer'))
out = ap.parse_args().out
assert out.resolve().is_relative_to(Path('scratch').resolve())
out.mkdir(exist_ok=True)
source = Path('../hyperos2-lancelot/donor/rootfs/gale-OS2.0.212.0.VGPEUXM/vendor/bin/hw/android.hardware.graphics.composer@3.3-service')
target = '/bin/hw/android.hardware.graphics.composer@2.1-service'
pins = {}

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def pin(p, expected):
    assert sha(p) == expected, p
    pins[str(p)] = expected
    return Path(p)

pin(source,'d48b1fdea12c89cd4a4a6f590e30a8c9bc610825c1b3b95cc3ebe72172a75200')
inv = json.loads(pin('scratch/lc33-pq-import-20261213/vendor-inventory.json','4ac08c71fe0e176fbc6b5c16a54f2b319b4a444ef4585e85fde2e0a8d0ff7faf').read_text())
assert inv[target]['sha256'] == '41f9f77f574b249f34f4b31cc2cec3fc4d442ef8468fdd1ca26756e9784d2f7e'
elf = runpy.run_path(str(pin('scripts/android-packed-relocations.py','295ee68ab09deeccbf9e95cf1ca923804a685b1cead0c26417431da95068f0a7')))
prep = pin('scripts/prepare-lc30-service-readiness.py','d4ae66089bdea89ee429a876a7ebaa45b1d68de091b7757699f55f479b25c288')
pin('scripts/early-adb/lc30-composer-ready.c','0ff059722faf51c423bc60574280ed01105afdd4f4c1b1b147844e6015a95d52')
old = pin('scratch/lc30-composer-20261212/entry-gates/artifacts.json','112e3e4f27de86ec9a1fc036b2897343e0c601b137c4c4b8a8fd1ee6c26e79dd')
for t,h in json.loads(old.read_text())['toolchain_sha256'].items():
    pin(t,h)
spec = importlib.util.spec_from_file_location('gate',prep)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
gate.O = out.resolve()/'entry-gates'
gate.TARGETS = {'composer':(str(source),sha(source),target)}
gate.main()
meta = json.loads((gate.O/'artifacts.json').read_text())
row = meta['composer']
# Append a new dynstr to the same read-only executable load as the entry gate.
# All original string indices except the 13 renamed undefined imports survive.
# Keep all dynsym indices and exported names stable for APS2, PLT, GNU hash.
sections, symbols = elf['elf'](source)
blob = bytearray(Path(row['output']).read_bytes())
phoff, shoff = struct.unpack_from('<QQ',blob,32)
ph = phoff + 56 * row['note_phdr_index']
assert struct.unpack_from('<II',blob,ph) == (1,5)
old_name = b'android.hardware.graphics.composer3-V3-ndk.so'
new_name = b'l28' + old_name[3:]
strings = bytearray(sections['.dynstr'][1])
assert strings.count(old_name) == 1
strings = strings.replace(old_name,new_name)
changed = {}
for index,name in enumerate(symbols):
    if 'composer3' in name and index < 80:
        pos = sections['.dynsym'][0][4] + index*24
        assert struct.unpack_from('<H',blob,pos+6)[0] == 0
        changed[index] = 'lc28_gale__'+name
        struct.pack_into('<I',blob,pos,len(strings))
        strings += changed[index].encode()+b'\0'
assert len(changed)==13 and struct.unpack_from('<I',sections['.gnu.hash'][1],4)[0]==80
addr = row['new_entry']+row['payload_bytes']
file_offset = row['appended_offset']+row['payload_bytes']
assert len(blob) == file_offset
blob += strings
size = len(blob)-row['appended_offset']
struct.pack_into('<QQ',blob,ph+32,size,size)
assert sections['.dynstr'][0][4]==0xcd8 and blob[shoff+64*8:shoff+64*9]==struct.pack('<IIQQQQIIQQ',*sections['.dynstr'][0])
struct.pack_into('<QQQ',blob,shoff+64*8+16,addr,file_offset,len(strings))
for i,(key,val) in enumerate(struct.iter_unpack('<QQ',sections['.dynamic'][1])):
    if key in (5,10):
        assert val == {5:0xcd8,10:3326}[key]
        struct.pack_into('<Q',blob,sections['.dynamic'][0][4]+16*i+8,{5:addr,10:len(strings)}[key])
exe = out/'composer-service'
with exe.open('xb') as f:
    f.write(blob)
exe.chmod(0o755)
actual,names = elf['elf'](exe)
assert names==[changed.get(i,s) for i,s in enumerate(symbols)]
assert all(actual[k]==v for k,v in sections.items() if k not in ('.dynstr','.dynsym','.dynamic') and v[0][1]!=8)
assert len(elf['packed'](actual['.rela.dyn'][1]))==9
meta['composer'] = dict(row,output=str(exe),sha256=sha(exe),RC_unchanged=False,
                        gate_only_intermediate=row['output'],private_import_indices=changed,
                        prior_sha256=inv[target]['sha256'],appended_dynstr_bytes=len(strings),
                        unchanged_original_bytes_except_entry_and_note_phdr=False,
                        unchanged_text_reloc_hash_version_sections=True,
                        runtime_verified=False)
meta['input_sha256']=pins
meta['builder_sha256']=sha(__file__)
(out/'artifacts.json').write_text(json.dumps(meta,indent=2)+'\n')
# Replay the LC30 checks against the final executable.
test = pin('scratch/lc30-composer-20261212/check-entry-gates.py','eb07ed657768e6d38f59eb8ee307c6a44db78b53bfa8863a37402d7422d2b1b1').read_text()
test = test.replace('scratch/lc30-composer-20261212/entry-gates',str(out)).replace("['composer','light']","['composer']")
test = test[:test.index('# A no-ready')] + test[test.index('result=dict(status='):]
(out/'check-gate.py').write_text(test)
subprocess.run(['python3',out/'check-gate.py'],check=True)
assert len(json.loads((out/'emulated-cases.json').read_text())['cases'])==10
print(sha(exe),exe)
