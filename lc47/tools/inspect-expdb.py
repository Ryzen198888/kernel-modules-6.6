#!/usr/bin/env python3
"""Offline, read-only decoder for the observed Lancelot KEDUMP v16 layout.

Never opens a phone/block device or writes its input. Output is private because
dump payloads can contain identifiers. Header fields not established by the
captured LK logs are deliberately kept opaque. Not a generic IPANIC decoder.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import zlib


def digest(data):
    return hashlib.sha256(data).hexdigest()


def decode_sections(data):
    if len(data) < 40:
        raise ValueError('truncated header')
    header = struct.unpack_from('<10I', data)
    if header[:3] != (0xaee0dead, 16, 0x1028):
        raise ValueError('not the observed KEDUMP v16/0x1028 layout')
    if not 0x1028 <= header[6] <= len(data):
        raise ValueError('invalid observed payload boundary')
    entries, payloads = [], {}
    for pos in range(40, 0x1028, 64):
        words = struct.unpack_from('<8I32s', data, pos)
        name_raw = words[8].split(b'\0', 1)[0]
        if not name_raw:
            continue
        name = name_raw.decode('ascii')
        if not re.fullmatch(r'[A-Za-z0-9_.]+', name) or name in payloads:
            raise ValueError('invalid or duplicate section name')
        offset, used, total = words[2:5]
        if words[1] != 1 or used != total or offset < 0x1200 or offset + used > header[6]:
            raise ValueError('unsupported or out-of-bounds section ' + name)
        if any(offset < e['offset'] + e['bytes'] and e['offset'] < offset + used for e in entries):
            raise ValueError('overlapping section ' + name)
        part = data[offset:offset + used]
        payloads[name] = part
        entries.append(dict(name=name, descriptor_offset=pos, offset=offset,
                            bytes=used, sha256=digest(part), words=list(words[:8])))
    expected = struct.unpack('<2I', payloads['KEDUMP_CRC'])
    actual = tuple(zlib.crc32(payloads[n]) for n in ['SYS_RAMCONSOLE_RAW', 'SYS_PSTORE_RAW'])
    if expected != actual:
        raise ValueError('RAM console/pstore CRC mismatch')
    return header, entries, payloads, actual


def decode_printk(parts):
    """6.6 arm64 printk_ringbuffer.h: validate descriptor IDs, bounds and owners."""
    ptr = parts['SYS_KERNEL_LOG_TP_RAW']
    if len(ptr) != 88:
        raise ValueError('unsupported printk ring structure')
    cbits = struct.unpack_from('<I', ptr, 0)[0]
    tbits = struct.unpack_from('<I', ptr, 48)[0]
    if not 1 <= cbits <= 20 or not 1 <= tbits <= 26:
        raise ValueError('invalid printk ring dimensions')
    count, size = 1 << cbits, 1 << tbits
    desc = parts['SYS_KERNEL_LOG_DESCS_RAW']
    infos = parts['SYS_KERNEL_LOG_INFOS_RAW']
    text = parts['SYS_KERNEL_LOG_DATA_RAW']
    if (len(desc), len(infos), len(text)) != (count * 24, count * 88, size):
        raise ValueError('printk section sizes disagree with ring metadata')
    mask = (1 << 62) - 1
    head, tail, finalized = struct.unpack_from('<3Q', ptr, 24)
    span = ((head & mask) - (tail & mask)) & mask
    if span >= count:
        raise ValueError('invalid active descriptor span')
    records, rejected = [], []
    for delta in range(span + 1):
        rid = ((tail & mask) + delta) & mask
        idx = rid % count
        state, begin, end = struct.unpack_from('<3Q', desc, idx * 24)
        if state & mask != rid or state >> 62 not in (1, 2):
            rejected.append(dict(id=rid, reason='uncommitted/id mismatch'))
            continue
        seq, ns, length, facility, flags, caller = struct.unpack_from('<QQHBBI', infos, idx * 88)
        if begin & 1:
            if length == 0:
                continue
            raise ValueError('textless descriptor has nonzero text')
        extent = (end - begin) & ((1 << 64) - 1)
        pos = begin % size
        # The kernel writes a wrapped block at position zero, after a wrap marker.
        if pos + extent > size:
            pos = 0
        if extent > size or pos + 8 + length > size or extent < 8 + length:
            raise ValueError('invalid text block extent')
        owner = struct.unpack_from('<Q', text, pos)[0]
        if owner != rid:
            raise ValueError('text block owner differs from descriptor')
        message = text[pos + 8:pos + 8 + length].decode('utf-8', 'strict')
        records.append(dict(seq=seq, ns=ns, caller=caller, facility=facility,
                            level=flags >> 5, text=message))
    records.sort(key=lambda r: r['seq'])
    seqs = [r['seq'] for r in records]
    if len(set(seqs)) != len(seqs):
        raise ValueError('duplicate printk sequences')
    return records, dict(count_bits=cbits, text_bits=tbits, head_id=head,
                         tail_id=tail, last_finalized_id=finalized, rejected=rejected,
                         contiguous=all(b == a + 1 for a, b in zip(seqs, seqs[1:])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--known-console', type=Path)
    args = parser.parse_args()
    if not args.image.is_file() or args.image.is_block_device():
        parser.error('input must be a regular host file')
    os.umask(0o077)
    data = args.image.read_bytes()
    header, entries, parts, crc = decode_sections(data)
    records, ring = decode_printk(parts)
    args.output.mkdir(mode=0o700, exist_ok=False)
    for name, part in parts.items():
        (args.output / (name + '.bin')).write_bytes(part)
    (args.output / 'kernel.txt').write_text(''.join(
        f"{r['seq']} [{r['ns']/1e9:.9f}] caller={r['caller']:08x} {r['text']}\n" for r in records))
    summary = dict(image_sha256=digest(data), image_bytes=len(data), header_words=list(header),
                   sections=entries, crc32_verified=[f'{v:08x}' for v in crc], ring=ring,
                   record_count=len(records), first_seq=records[0]['seq'], last_seq=records[-1]['seq'],
                   last_timestamp_seconds=records[-1]['ns']/1e9,
                   lc9_records=sum('LC9' in r['text'] for r in records),
                   lc10_records=sum('LC10' in r['text'] for r in records),
                   tail_lc10_recovery_marker=data.find(b'RECOVERY-BASELINE-NOT-CANDIDATE LC10'),
                   lk_restore_log_offsets=[m.start() for m in re.finditer(b'kedump: ram_console_should_restore', data)])
    if args.known_console:
        console = args.known_console.read_bytes()
        summary['known_console'] = dict(sha256=digest(console), bytes=len(console),
                                        offset_in_pstore=parts['SYS_PSTORE_RAW'].find(console))
    (args.output / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps({k: v for k, v in summary.items() if k not in ['sections', 'header_words', 'ring']}, indent=2))


if __name__ == '__main__':
    main()
