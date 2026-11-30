#!/usr/bin/env python3
"""
Put the CC2340 on oroc_v2 into its ROM serial bootloader via the CP2102N
DTR/RTS auto-reset circuit, or just reset it.

Circuit (ESP32 style, MMBT3904 pair, no RC):
    Q5 collector = ccRESET, base <- ~DTR (R14), emitter <- ~RTS
    Q6 collector = ccFLASH (DIO23), base <- ~RTS (R15), emitter <- ~DTR
so a transistor conducts only while its base line is high and its emitter
line is low:
    reset asserted : ~DTR high, ~RTS low   (RTS asserted,   DTR deasserted)
    flash asserted : ~RTS high, ~DTR low   (DTR asserted,   RTS deasserted)
    idle           : both lines equal

The ROM samples the backdoor pin within microseconds of reset release, so the
two lines must change in the *same* USB request. pyserial toggles them one at
a time (>1 ms apart); TIOCMSET through the cp210x driver sets both in one
CP210X_SET_MHS transfer, which is what this script relies on. Linux only.

    sbl_enter.py /dev/ttyUSB0            # enter bootloader
    sbl_enter.py /dev/ttyUSB0 --reset    # plain reset (normal boot)
    sbl_enter.py /dev/ttyUSB0 --check    # enter, then send the 0x55 0x55
                                         # sync and report the ACK (115200)

Exit code 0 = sequence sent (and, with --check, ACK seen); 2 = no ACK.
"""
import argparse
import fcntl
import struct
import sys
import termios
import time

import serial

DTR = termios.TIOCM_DTR
RTS = termios.TIOCM_RTS
# "asserted" (bit set) drives the CP2102N pin LOW.
IDLE = DTR | RTS   # both pins low  -> Q5, Q6 off
RESET = RTS        # ~DTR high, ~RTS low -> Q5 on -> ccRESET low
FLASH = DTR        # ~RTS high, ~DTR low -> Q6 on -> ccFLASH low


def set_lines(fd: int, flags: int) -> None:
    fcntl.ioctl(fd, termios.TIOCMSET, struct.pack("I", flags))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("port")
    ap.add_argument("--reset", action="store_true", help="plain reset, do not enter the bootloader")
    ap.add_argument("--check", action="store_true", help="send SBL sync afterwards and report the ACK")
    ap.add_argument("--baud", type=int, default=115200, help="baud for --check (default 115200)")
    ap.add_argument("--hold-ms", type=int, default=100, help="how long ccFLASH stays low after reset release")
    args = ap.parse_args()

    s = serial.Serial(args.port, args.baud, timeout=0.1)
    fd = s.fileno()
    try:
        set_lines(fd, IDLE)
        time.sleep(0.05)
        set_lines(fd, RESET)
        time.sleep(0.05)
        if args.reset:
            set_lines(fd, IDLE)
            print(f"sbl_enter: reset pulsed on {args.port}", file=sys.stderr)
            return 0
        set_lines(fd, FLASH)            # one request: reset released + ccFLASH low
        time.sleep(args.hold_ms / 1000.0)
        set_lines(fd, IDLE)
        print(f"sbl_enter: bootloader entry sequence sent on {args.port}", file=sys.stderr)
        if not args.check:
            return 0
        time.sleep(0.03)
        s.reset_input_buffer()
        got = b""
        for _ in range(4):
            s.write(b"\x55\x55")
            time.sleep(0.1)
            got += s.read(16)
            if b"\xcc" in got:
                print(f"sbl_enter: SBL ACK at {args.baud} baud", file=sys.stderr)
                return 0
        print(f"sbl_enter: no SBL ACK (got {got!r}); CCFG pin trigger not enabled on this device?", file=sys.stderr)
        return 2
    finally:
        # Closing drops both lines together (one SET_MHS), i.e. back to idle.
        s.close()


if __name__ == "__main__":
    sys.exit(main())
