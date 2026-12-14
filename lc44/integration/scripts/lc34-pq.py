#!/usr/bin/env python3
"""LC34 offline PQ fix. Run at project root, using the provider selected by LC33."""
from hashlib import sha256
from pathlib import Path
import json

LIB = 'vendor.mediatek.hardware.pq_aidl-impl.so'
MEMBER = '/lib64/hw/' + LIB
SOURCE = Path('scratch/lc32-preparation-20261213/provider-r3/vendor' + MEMBER)
INVENTORY = Path('scratch/lc33-pq-import-20261213/vendor-inventory.json')
DEST = Path('scratch/lc34-pq') / LIB
BEFORE = 'ec0354fe7aac82824770537974e76dbfd233885f0f8ad0059b673af87e33e1d4'
AFTER = '446ccc40a53ace9c75873f453d04140b68c4a17c77b5f7c81d97b79da7420408'


def main():
    data = SOURCE.read_bytes()
    record = json.loads(INVENTORY.read_text())[MEMBER]
    if not (sha256(data).hexdigest() == BEFORE == record['sha256'] and len(data) == record['size']):
        raise SystemExit('Expected the LC33 PQ provider')
    # getDispCcorrCaps + 0xa4 supplies just w3 (CRTC). Keep the size, log and code.
    literal = b'[CRTC_%d] %s: ccorr not support\0'
    if data.count(literal) != 1 or data.index(literal) != 0x2988e:
        raise SystemExit('Unexpected unsupported CCORR format')
    fixed = data.replace(literal, literal.replace(b'%s', b'PQ'))
    if sha256(fixed).hexdigest() != AFTER:
        raise SystemExit('Unexpected modified provider')
    DEST.parent.mkdir(parents=True, exist_ok=True)
    if not DEST.exists():
        with DEST.open('xb') as out:
            out.write(fixed)
    if DEST.is_symlink() or DEST.stat().st_nlink != 1 or DEST.read_bytes() != fixed:
        raise SystemExit('Unexpected output, preserving existing file')
    print(AFTER, DEST)


if __name__ == '__main__':
    main()
