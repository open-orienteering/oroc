#!/usr/bin/env python3
"""SRR frame helpers for the BG22 bring-up (CRC-16/CMS + encode/decode).

Reuses the field layout from open-orienteering/srr-protocol tools/decode_srr.py
and adds the CC2500 CRC used on the air.

Examples:
  ./host/srr_frame.py --selftest
  ./host/srr_frame.py --ack 8506707
  ./host/srr_frame.py --crc 19 73696f6b...
  ./host/srr_frame.py --decode 73696F6B00000B76...
  ./host/srr_frame.py --raw-log capture.txt
"""

from __future__ import annotations

import argparse
import importlib.util
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DECODE = Path.home() / "IdeaProjects/orientering/srr-protocol/tools/decode_srr.py"


def _load_decode():
    """Import decode_srr from the local srr-protocol checkout if present."""
    candidates = [
        Path(__file__).resolve().parent / "decode_srr.py",
        DEFAULT_DECODE,
        ROOT.parent.parent.parent / "IdeaProjects/orientering/srr-protocol/tools/decode_srr.py",
    ]
    for path in candidates:
        if path.is_file():
            spec = importlib.util.spec_from_file_location("decode_srr", path)
            mod = importlib.util.module_from_spec(spec)
            assert spec.loader is not None
            sys.modules["decode_srr"] = mod  # required for dataclasses on 3.10
            spec.loader.exec_module(mod)
            return mod
    return None


# --- CRC-16/CMS (CC2500): poly 0x8005, init 0xFFFF, no refin/refout, xorout 0 ---

def crc16_cms(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x8005) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def crc_over_frame(length_byte: int, payload: bytes) -> int:
    return crc16_cms(bytes([length_byte & 0xFF]) + payload)


def append_crc(payload: bytes) -> bytes:
    """Return LEN || payload || CRC16_be (as on the air after the sync word)."""
    length = len(payload)
    if length > 41:
        raise ValueError("payload longer than CC2500 PKTLEN 41")
    crc = crc_over_frame(length, payload)
    return bytes([length]) + payload + struct.pack(">H", crc)


# Minimal encode helpers (also available via decode_srr when present)
MAGIC = b"siok"
ACK_MID = bytes.fromhex("7F15000D3F23")
ACK_TAIL = bytes.fromhex("7360")


def build_ack(link_id: int, seq: int = 1) -> bytes:
    return struct.pack(">I", link_id) + ACK_MID + bytes([seq & 0xFF]) + ACK_TAIL


def build_b7(card: int, mode: int, seconds: int, subsec: int) -> bytes:
    p = bytearray(25)
    p[0:4] = MAGIC
    p[4:8] = struct.pack(">I", card)
    p[14] = 0xB7
    p[15:19] = struct.pack(">I", card)
    p[19] = mode & 0xFF
    p[22:24] = struct.pack(">H", seconds & 0xFFFF)
    p[24] = subsec & 0xFF
    return bytes(p)


def selftest() -> int:
    # Vector: CRC of [len=1, payload=0x00]
    assert crc_over_frame(1, b"\x00") == crc16_cms(b"\x01\x00")

    ack = build_ack(8506707, 7)
    assert len(ack) == 13
    assert ack[4:10] == ACK_MID and ack[11:13] == ACK_TAIL

    payload = build_b7(8506707, 0xB2, 3661, 128)
    frame = append_crc(payload)
    assert frame[0] == 25
    assert frame[-2:] == struct.pack(">H", crc_over_frame(25, payload))

    dec = _load_decode()
    if dec is not None:
        f = dec.decode(payload)
        assert f.kind.startswith("ACTIVE"), f
        assert f.fields["card"] == 8506707
        f = dec.decode(ack)
        assert f.kind == "ACK"
        print("selftest OK (with decode_srr)")
    else:
        print("selftest OK (CRC/ACK only; decode_srr not found)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("hex", nargs="*", help="payload hex (no length/CRC) for --decode/--crc")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--ack", type=int, metavar="LINK_ID", help="print ACK payload hex")
    ap.add_argument("--seq", type=int, default=1, help="ACK sequence byte")
    ap.add_argument("--crc", action="store_true", help="print CRC-16/CMS over length+payload")
    ap.add_argument("--frame", action="store_true", help="print LEN||payload||CRC hex (on-air body)")
    ap.add_argument("--decode", action="store_true", help="decode payload via decode_srr")
    ap.add_argument("--raw-log", type=argparse.FileType("r"), help="receiver log with RAW lines")
    ap.add_argument("--synth-b7", action="store_true", help="emit synthetic B7 payload for card 8506707")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()
    if args.ack is not None:
        print(build_ack(args.ack, args.seq).hex(" ").upper())
        return 0
    if args.synth_b7:
        print(build_b7(8506707, 0xB2, 3661, 128).hex(" ").upper())
        return 0

    payload = b""
    if args.hex:
        payload = bytes.fromhex("".join(ch for ch in "".join(args.hex) if ch in "0123456789abcdefABCDEF"))

    if args.raw_log:
        dec = _load_decode()
        if dec is None:
            print("decode_srr.py not found", file=sys.stderr)
            return 1
        for p in dec.iter_raw_log(args.raw_log):
            print(f"{p.hex(' ').upper()}\n  -> {dec.decode(p)}")
            print(f"  crc16_cms(len+payload)=0x{crc_over_frame(len(p), p):04X}")
        return 0

    if args.crc or args.frame or args.decode:
        if not payload:
            ap.error("payload hex required")
        if args.crc:
            print(f"0x{crc_over_frame(len(payload), payload):04X}")
        if args.frame:
            print(append_crc(payload).hex(" ").upper())
        if args.decode:
            dec = _load_decode()
            if dec is None:
                print("decode_srr.py not found", file=sys.stderr)
                return 1
            print(dec.decode(payload))
        return 0

    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
