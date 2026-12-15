#!/usr/bin/env python3
"""Make an unsigned DT table for offline checks, using observed board metadata.

This creates an unpadded .dtbo-table, not a flashable/authenticated dtbo.img.
It never copies or edits AVB data and supports only one-entry version-0 tables.
"""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import struct


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", required=True, type=Path,
                        help="read-only existing DTBO image that supplies table metadata")
    parser.add_argument("--overlay", required=True, type=Path,
                        help="compiled FDT plugin overlay")
    parser.add_argument("--output", required=True, type=Path,
                        help="diagnostic output ending in .dtbo-table")
    args = parser.parse_args()
    if args.output.suffix != ".dtbo-table":
        parser.error("use .dtbo-table to distinguish this from an authenticated image")
    if args.output.resolve() in {args.reference.resolve(), args.overlay.resolve()}:
        parser.error("output may not overwrite an input")
    inspect = runpy.run_path(str(Path(__file__).with_name("inspect-android-inputs.py")))["inspect"]
    reference = inspect(args.reference)
    if reference["kind"] != "dtbo" or len(reference["entries"]) != 1:
        parser.error("reference must be a one-entry version-0 DT table")
    entry = reference["entries"][0]
    overlay = args.overlay.read_bytes()
    if len(overlay) < 40 or overlay[:4] != bytes.fromhex("d00dfeed"):
        parser.error("overlay must be an uncompressed compiled FDT")
    if struct.unpack_from(">I", overlay, 4)[0] != len(overlay):
        parser.error("overlay bytes must equal FDT totalsize; trailing data is not accepted")
    # Observed Android DT table v0 uses a 32-byte header and 32-byte entry.
    # page_size describes the table contract; entries themselves need not be
    # page aligned (both retained Lancelot references start the FDT at byte64).
    table = struct.pack(">8I", 0xd7b7ab1e, 64 + len(overlay), 32, 32, 1, 32,
                        reference["header"]["page_size"], 0)
    table += struct.pack(">8I", len(overlay), 64, entry["id"], entry["rev"],
                         *(entry[f"custom{i}"] for i in range(4))) + overlay
    if args.output.exists() and args.output.read_bytes() != table:
        parser.error("refusing to replace a different diagnostic output")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(table)
    output = inspect(args.output)
    payload_hash = hashlib.sha256(overlay).hexdigest()
    if output["entries"][0]["sha256"] != payload_hash:
        raise SystemExit("roundtrip overlay digest mismatch")
    print(json.dumps({"status": "offline table roundtrip passed", "flashable": False,
                      "avb_modified": False, "reference": reference["path"],
                      "reference_sha256": reference["sha256"],
                      "overlay": str(args.overlay.resolve()), "overlay_sha256": payload_hash,
                      "output": output}, indent=2))


if __name__ == "__main__":
    main()
