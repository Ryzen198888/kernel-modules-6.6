#!/usr/bin/env python3
"""Inspect existing Android boot v0-v2 and DTBO images without modifying them.

Reports component hashes and bounded gzip/newc ramdisk inventory. This does not
authenticate AVB or produce a boot image. No device operations are supported.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import struct


def sha(data):
    return hashlib.sha256(data).hexdigest()


def align(n, page):
    return (n + page - 1) // page * page


def region(data, offset, size):
    if offset < 0 or size < 0 or offset + size > len(data):
        raise ValueError(f"out-of-bounds image region {offset}+{size}")
    return data[offset:offset + size]


def cpio_inventory(data):
    entries = []
    offset = 0
    while offset < len(data):
        head = region(data, offset, 110)
        if head[:6] not in (b"070701", b"070702"):
            raise ValueError(f"not newc at ramdisk offset {offset}")
        fields = [int(head[6 + i * 8:14 + i * 8], 16) for i in range(13)]
        mode, uid, gid, size, namesize = fields[1], fields[2], fields[3], fields[6], fields[11]
        name = region(data, offset + 110, namesize).removesuffix(b"\0").decode("utf-8")
        body_offset = align(offset + 110 + namesize, 4)
        body = region(data, body_offset, size)
        offset = align(body_offset + size, 4)
        if name == "TRAILER!!!":
            return entries
        item = {"name": name, "mode": oct(mode), "uid": uid, "gid": gid,
                "size": size, "sha256": sha(body)}
        if name.endswith((".rc", ".load", ".dep", ".softdep")) or "fstab" in name:
            if size <= 65536:
                item["text"] = body.decode("utf-8", errors="replace")
        if mode & 0o170000 == 0o120000:
            item["symlink"] = body.decode("utf-8", errors="replace")
        entries.append(item)
    raise ValueError("missing cpio trailer")


def inspect(path):
    data = path.read_bytes()
    result = {"path": str(path.resolve()), "bytes": len(data), "sha256": sha(data),
              "avb_footer_present": data[-64:-60] == b"AVBf",
              "avb_authentication": "not checked"}
    if result["avb_footer_present"]:
        magic, major, minor, original_size, vbmeta_offset, vbmeta_size = struct.unpack(
            ">4sIIQQQ", data[-64:-28])
        region(data, vbmeta_offset, vbmeta_size)
        result["avb_footer"] = {"version_major": major, "version_minor": minor,
                                "original_image_size": original_size,
                                "vbmeta_offset": vbmeta_offset, "vbmeta_size": vbmeta_size}
    if data[:8] == b"ANDROID!":
        v = struct.unpack_from("<10I", data, 8)
        ks, ka, rs, ra, ss, sa, ta, page, version, os_version = v
        if version not in (0, 1, 2) or page < 1660 or page & (page - 1):
            raise ValueError("only legacy v0-v2 power-of-two page boot images supported")
        header = dict(zip(("kernel_size", "kernel_address", "ramdisk_size", "ramdisk_address",
                           "second_size", "second_address", "tags_address", "page_size",
                           "version", "os_version_field"), v))
        header["cmdline"] = (data[64:576].split(b"\0", 1)[0] + b" " +
                             data[608:1632].split(b"\0", 1)[0]).decode().strip()
        recsize, recoffset, dtbsize = 0, 0, 0
        if version >= 1:
            recsize, recoffset, headersize = struct.unpack_from("<IQI", data, 1632)
            header.update(recovery_dtbo_size=recsize, recovery_dtbo_offset=recoffset,
                          header_size=headersize)
        if version == 2:
            dtbsize, dtbaddr = struct.unpack_from("<IQ", data, 1648)
            header.update(dtb_size=dtbsize, dtb_address=dtbaddr)
        kernel_offset = page
        ramdisk_offset = kernel_offset + align(ks, page)
        second_offset = ramdisk_offset + align(rs, page)
        dtb_offset = second_offset + align(ss, page) + align(recsize, page)
        components = [("kernel", kernel_offset, ks), ("ramdisk", ramdisk_offset, rs),
                      ("second", second_offset, ss), ("recovery_dtbo", recoffset, recsize),
                      ("dtb", dtb_offset, dtbsize)]
        result.update(kind="boot", header=header, components={})
        for name, offset, size in components:
            if not size:
                continue
            body = region(data, offset, size)
            result["components"][name] = {"offset": offset, "bytes": size, "sha256": sha(body)}
            if name == "ramdisk":
                if body[:2] == b"\x1f\x8b":
                    import io
                    with gzip.GzipFile(fileobj=io.BytesIO(body)) as stream:
                        raw = stream.read(128 * 1024 * 1024 + 1)
                    if len(raw) > 128 * 1024 * 1024:
                        raise ValueError("ramdisk exceeds bounded inspection limit")
                    result["ramdisk_compression"] = "gzip"
                    result["ramdisk_inventory"] = cpio_inventory(raw)
                else:
                    result["ramdisk_compression"] = "unsupported; inventory not inspected"
    elif data[:4] == bytes.fromhex("d7b7ab1e"):
        v = struct.unpack_from(">8I", data)
        magic, total, hs, es, count, eo, page, version = v
        if version != 0 or hs != 32 or es != 32:
            raise ValueError("only DT table v0 with 32-byte headers/entries supported")
        region(data, 0, total)
        region(data, eo, count * es)
        result.update(kind="dtbo", header=dict(zip(("magic", "total_size", "header_size",
                      "entry_size", "entry_count", "entries_offset", "page_size", "version"), v)), entries=[])
        for i in range(count):
            row = struct.unpack_from(">8I", data, eo + i * es)
            entry = dict(zip(("dt_size", "dt_offset", "id", "rev", "custom0", "custom1", "custom2", "custom3"), row))
            body = region(data[:total], row[1], row[0])
            if body[:4] != bytes.fromhex("d00dfeed"):
                raise ValueError(f"entry {i} is not an uncompressed FDT")
            entry["sha256"] = sha(body)
            result["entries"].append(entry)
    else:
        raise ValueError("not an Android boot image or DT table")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", nargs="+", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = json.dumps({"schema": 1, "read_only": True,
                         "images": [inspect(p) for p in args.images]}, indent=2) + "\n"
    if args.output:
        if args.output.resolve() in [p.resolve() for p in args.images]:
            parser.error("output may not overwrite an input")
        args.output.write_text(output)
    else:
        print(output, end="")


if __name__ == "__main__":
    main()
