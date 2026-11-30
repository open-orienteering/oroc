#!/usr/bin/env python3
"""
One-shot console command over the USB serial port (CP2102N).

    host/usb_cmd.py "vbat"                 # send, print reply for 1.5 s
    host/usb_cmd.py "modem test" -t 90     # longer wait
    host/usb_cmd.py "selftest" --raw       # keep the periodic [RX] stat lines
    host/usb_cmd.py -p /dev/ttyUSB1 "info"

Opens the port with raw termios (no pyserial), sets DTR/RTS to the IDLE
state of the Q5/Q6 auto-reset circuit (both asserted -> both transistors
off) so attaching never resets the MCU, sends one line and prints what
comes back until the timeout. Exit status 2 if nothing came back.
"""
import argparse
import fcntl
import glob
import os
import select
import struct
import sys
import termios
import time

BAUDS = {9600: termios.B9600, 115200: termios.B115200, 230400: termios.B230400}


def find_port() -> str | None:
    for pat in ("/dev/ttyUSB*",):
        for p in sorted(glob.glob(pat)):
            return p
    return None


def open_port(path: str, baud: int) -> int:
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    a = termios.tcgetattr(fd)
    a[0] = 0                                        # iflag: raw
    a[1] = 0                                        # oflag: raw
    a[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    a[3] = 0                                        # lflag: raw
    a[4] = a[5] = BAUDS[baud]
    a[6][termios.VMIN] = 0
    a[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, a)
    # IDLE: DTR and RTS asserted (pins low) -> Q5/Q6 off, no reset/flash.
    fcntl.ioctl(fd, termios.TIOCMSET,
                struct.pack("I", termios.TIOCM_DTR | termios.TIOCM_RTS))
    return fd


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", help="console command, e.g. 'vbat' or 'modem test'")
    ap.add_argument("-p", "--port", default=None, help="serial device (default: first /dev/ttyUSB*)")
    ap.add_argument("-b", "--baud", type=int, default=115200, choices=sorted(BAUDS))
    ap.add_argument("-t", "--timeout", type=float, default=1.5, help="seconds to collect output")
    ap.add_argument("--raw", action="store_true", help="do not filter the periodic radio stat lines")
    args = ap.parse_args()

    port = args.port or find_port()
    if not port:
        print("usb_cmd: no /dev/ttyUSB* found (board on USB? SW2 in MCU position?)", file=sys.stderr)
        return 1

    fd = open_port(port, args.baud)
    try:
        time.sleep(0.2)
        termios.tcflush(fd, termios.TCIFLUSH)
        os.write(fd, (args.command.strip() + "\r\n").encode())
        t0 = time.time()
        buf = b""
        while time.time() - t0 < args.timeout:
            r, _, _ = select.select([fd], [], [], 0.2)
            if r:
                try:
                    buf += os.read(fd, 4096)
                except BlockingIOError:
                    pass
    finally:
        os.close(fd)

    text = buf.decode(errors="replace")
    lines = text.splitlines()
    if not args.raw:
        # Stat lines may be preceded by the shell prompt ("> [BLUE] RX ...").
        lines = [l for l in lines if not l.lstrip("> ").startswith(("[RED] RX", "[BLUE] RX"))]
    out = "\n".join(l for l in lines if l.strip())
    if out:
        print(out)
    return 0 if buf else 2


if __name__ == "__main__":
    sys.exit(main())
