#!/usr/bin/env python3
"""Restore private PQ XMLDocument ABI from the matching retained Gale donor."""
from pathlib import Path
from hashlib import sha256
import json, runpy
ROOT=Path(__file__).resolve().parents[1]
DONOR=ROOT/'../hyperos2-lancelot/donor/rootfs/gale-OS2.0.212.0.VGPEUXM/vendor/lib64/libtinyxml2.so'
BASE=ROOT/'scratch/lc32-preparation-20261213/provider-r3/vendor'
OUT=ROOT/'scratch/lc39-pq/vendor'

def digest(p): return sha256(p.read_bytes()).hexdigest()
def main():
    assert digest(DONOR)=='1c4efe2807b7b70ec14a2f11a1c3898fc82e489b1b9524b9979c2ca795dec28e'
    assert digest(ROOT/'scratch/lc34-pq/vendor.mediatek.hardware.pq_aidl-impl.so')=='446ccc40a53ace9c75873f453d04140b68c4a17c77b5f7c81d97b79da7420408'
    remap=runpy.run_path(str(ROOT/'scripts/prepare-lc32-pq.py'))['remap']
    items=[(DONOR,'lib64/p39tinyxml2.so'),
           (ROOT/'scratch/lc34-pq/vendor.mediatek.hardware.pq_aidl-impl.so','lib64/hw/vendor.mediatek.hardware.pq_aidl-impl.so'),
           (BASE/'lib64/p32pqxmlparser.so','lib64/p32pqxmlparser.so')]
    report=[]
    for src,member in items:
        dst=OUT/member
        dst.parent.mkdir(parents=True,exist_ok=True)
        if dst.exists(): raise SystemExit(f'Preserving existing output: {dst}')
        edits=remap(src,dst,{'libtinyxml2.so':'p39tinyxml2.so'})
        assert edits
        report.append(dict(source=str(src),source_sha256=digest(src),target='/'+member,output=str(dst),sha256=digest(dst),edits=edits))
    (ROOT/'reports/lc39-pq-tinyxml-20261213.json').write_text(json.dumps(dict(files=report,runtime_verified=False),indent=2)+'\n')
if __name__=='__main__': main()
