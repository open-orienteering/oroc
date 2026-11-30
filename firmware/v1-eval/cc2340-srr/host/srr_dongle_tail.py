#!/usr/bin/env python3
"""Tail a SPORTident SRR USB dongle and decode the punches it receives.

The dongle shows up as a CP210x serial port (10c4:800a) and emits SPORTident
"extended protocol" frames:

    02 | CMD | LEN | DATA[LEN] | CRC16 (2 B) | 03

Punch records relayed from the radio are command 0xD3 (SI-Card punch):
    DATA = CN(2) SN(4) TD TH TL TSS MEM(3)
          station code, card number, day/half-day, seconds (BE), 1/256 s, memory pointer

Everything received is also printed as hex, so non-decodable traffic is visible.

Usage:
    srr_dongle_tail.py                        # /dev/ttyUSB0 @ 38400
    srr_dongle_tail.py -p /dev/ttyUSB1 -b 4800
    srr_dongle_tail.py --raw                  # hex only, no decoding
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime

import serial

STX, ETX, ACK, NAK, WAKEUP = 0x02, 0x03, 0x06, 0x15, 0xFF

CMD_NAMES = {
    0xD3: "PUNCH (SI-Card)",
    0xE5: "SI5 inserted", 0xE6: "SI6 inserted", 0xE7: "SI-Card removed", 0xE8: "SI8/9/10/11/SIAC inserted",
    0x83: "get system value", 0x82: "set system value", 0xF0: "set MS mode", 0xF7: "get time",
    0xF9: "beep", 0x8D: "get backup", 0xB1: "read SI5", 0xE1: "read SI6", 0xEF: "read SI8",
}

DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "?"]


def si_crc(data: bytes) -> int:
    """SPORTident CRC (crc529): over CMD, LEN and DATA."""
    n = len(data)
    if n < 2:
        return 0
    tmp = (data[0] << 8) | data[1]
    if n == 2:
        return tmp
    i = 2
    for k in range(n >> 1, 0, -1):
        if k > 1:
            val = (data[i] << 8) | data[i + 1]
            i += 2
        else:
            val = (data[i] << 8) if (n & 1) else 0
        for _ in range(16):
            if tmp & 0x8000:
                tmp = ((tmp << 1) & 0xFFFF) | ((val >> 15) & 1)
                tmp ^= 0x8005
            else:
                tmp = ((tmp << 1) & 0xFFFF) | ((val >> 15) & 1)
            val = (val << 1) & 0xFFFF
    return tmp & 0xFFFF


def card_number(sn: bytes) -> int:
    """SN3 SN2 SN1 SN0 -> SPORTident card number."""
    sn3, sn2, sn1, sn0 = sn
    if sn3 == 0 and 1 <= sn2 <= 4:          # SI-Card 5 series numbering
        return sn2 * 100000 + ((sn1 << 8) | sn0)
    return (sn3 << 24) | (sn2 << 16) | (sn1 << 8) | sn0


def decode_punch(data: bytes) -> str:
    if len(data) < 10:
        return f"short D3 record ({len(data)} B)"
    cn = (data[0] << 8) | data[1]
    card = card_number(data[2:6])
    td, th, tl, tss = data[6], data[7], data[8], data[9]
    mem = int.from_bytes(data[10:13], "big") if len(data) >= 13 else None
    secs = (th << 8) | tl
    if td & 0x01:                            # pm bit
        secs += 12 * 3600
    dow = DAYS[(td >> 1) & 0x07]
    ms = tss * 1000 // 256
    t = f"{secs // 3600:02d}:{secs % 3600 // 60:02d}:{secs % 60:02d}.{ms:03d}"
    out = f"card={card} station={cn} {dow} {t}"
    if mem is not None:
        out += f" mem={mem}"
    return out


def parse_frames(buf: bytearray):
    """Yield (cmd, data, crc_ok, raw) for complete frames; leave partials in buf."""
    while True:
        # skip to STX
        while buf and buf[0] != STX:
            b = buf.pop(0)
            yield (None, bytes([b]), None, bytes([b]))
        if len(buf) < 3:
            return
        # tolerate double STX
        while len(buf) >= 2 and buf[1] == STX:
            buf.pop(0)
        if len(buf) < 3:
            return
        cmd, length = buf[1], buf[2]
        total = 1 + 1 + 1 + length + 2 + 1
        if len(buf) < total:
            return
        frame = bytes(buf[:total])
        del buf[:total]
        if frame[-1] != ETX:
            yield (None, frame, None, frame)
            continue
        data = frame[3:3 + length]
        crc = (frame[3 + length] << 8) | frame[4 + length]
        ok = si_crc(frame[1:3 + length]) == crc
        yield (cmd, data, ok, frame)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-p", "--port", default="/dev/ttyUSB0")
    ap.add_argument("-b", "--baud", type=int, default=38400, help="38400 (default) or 4800 (legacy)")
    ap.add_argument("--raw", action="store_true", help="hex only")
    ap.add_argument("--no-ts", action="store_true", help="omit host timestamps")
    args = ap.parse_args(argv)

    try:
        ser = serial.Serial(args.port, args.baud, timeout=0.1)
    except serial.SerialException as e:
        print(f"cannot open {args.port}: {e}", file=sys.stderr)
        return 1
    print(f"tailing {args.port} @ {args.baud} (Ctrl-C to stop) — punch something...", file=sys.stderr)

    buf = bytearray()
    stray = bytearray()
    punches = 0
    try:
        while True:
            chunk = ser.read(256)
            if not chunk:
                if stray:
                    ts = "" if args.no_ts else datetime.now().strftime("%H:%M:%S.%f")[:-3] + " "
                    print(f"{ts}?? {stray.hex(' ').upper()}")
                    stray.clear()
                continue
            ts = "" if args.no_ts else datetime.now().strftime("%H:%M:%S.%f")[:-3] + " "
            if args.raw:
                print(f"{ts}{chunk.hex(' ').upper()}")
                sys.stdout.flush()
                continue
            buf.extend(chunk)
            for cmd, data, ok, raw in parse_frames(buf):
                if cmd is None:
                    if raw == b"\xff":
                        continue            # wake-up byte
                    stray.extend(raw)
                    continue
                if stray:
                    print(f"{ts}?? {stray.hex(' ').upper()}")
                    stray.clear()
                name = CMD_NAMES.get(cmd, f"cmd 0x{cmd:02X}")
                crc_s = "crc=OK" if ok else "crc=BAD"
                if cmd == 0xD3:
                    punches += 1
                    print(f"{ts}PUNCH #{punches} {decode_punch(data)} [{crc_s}]")
                else:
                    print(f"{ts}{name} len={len(data)} data={data.hex(' ').upper()} [{crc_s}]")
                print(f"{' ' * len(ts)}  raw {raw.hex(' ').upper()}")
                sys.stdout.flush()
    except KeyboardInterrupt:
        pass
    finally:
        ser.close()
    print(f"\n{punches} punch record(s) received", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
