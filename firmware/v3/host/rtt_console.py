#!/usr/bin/env python3
"""Stream SEGGER RTT channel 0 from the CC2340R5 through the J-Link DLL (pylink).

Unlike JLinkGDBServer+telnet this attaches RTT first and can then reset the
target, so boot messages are not lost.

    rtt_console.py                      # attach, stream
    rtt_console.py --reset              # reset target after attaching, stream from boot
    rtt_console.py --cb 0x200018A0      # explicit control block address
    rtt_console.py --elf build/srr_cc2340.out   # find _SEGGER_RTT in the ELF
"""

from __future__ import annotations

import argparse
import os
import select
import shutil
import signal
import subprocess
import sys
import time

import pylink


def cb_from_elf(elf: str) -> int | None:
    try:
        out = subprocess.run(["nm", elf], capture_output=True, text=True, check=True).stdout
    except Exception:
        return None
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[2] == "_SEGGER_RTT":
            return int(parts[0], 16)
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--device", default="CC2340R5")
    ap.add_argument("--speed", type=int, default=2000, help="kHz")
    ap.add_argument("--cb", type=lambda x: int(x, 0), help="RTT control block address")
    ap.add_argument("--elf", help="ELF/AXF to look up _SEGGER_RTT")
    ap.add_argument("--reset", action="store_true", help="reset target after RTT attach")
    ap.add_argument("--channel", type=int, default=0)
    args = ap.parse_args(argv)

    cb = args.cb
    if cb is None and args.elf:
        cb = cb_from_elf(args.elf)

    jl = pylink.JLink()
    jl.open()
    jl.set_tif(pylink.enums.JLinkInterfaces.SWD)
    # Right after a USB (re)plug the DK's interface MCU needs a moment before
    # SWD is routed to the external target; retry a few times. After an RTT
    # session is killed, the DK's J-Link OB is often left unable to init the
    # DAP ("InitTarget() returned with error code -1") until it is USB-reset.
    for attempt in range(1, 6):
        try:
            jl.connect(args.device, speed=args.speed)
            break
        except pylink.errors.JLinkException as e:
            if attempt == 5:
                print(f"rtt: connect failed after {attempt} attempts: {e}", file=sys.stderr)
                print("rtt: check SW1 / battery, cable on J6, and that probe-check.sh passes", file=sys.stderr)
                jl.close()
                return 1
            if attempt == 2 and shutil.which("usbreset"):
                print("rtt: USB-resetting the J-Link OB (1366:1069)", file=sys.stderr)
                jl.close()
                subprocess.run(["usbreset", "1366:1069"], check=False, capture_output=True)
                time.sleep(3.0)
                jl.open()
                jl.set_tif(pylink.enums.JLinkInterfaces.SWD)
            print(f"rtt: connect failed ({e}); retrying in 1 s [{attempt}/5]", file=sys.stderr)
            time.sleep(1.0)
    print(f"rtt: connected to {args.device}; cb={'0x%08X' % cb if cb else 'search'}", file=sys.stderr)

    def cb_valid(addr: int) -> bool:
        try:
            return bytes(jl.memory_read8(addr, 10)) == b"SEGGER RTT"
        except Exception:
            return False

    if cb is not None and not cb_valid(cb):
        print(f"rtt: no control block at 0x{cb:08X} (ELF does not match flashed image?) -> searching RAM",
              file=sys.stderr)
        cb = None
    if cb is None:
        # Search the 32 kB RAM for the ID string (fast enough over SWD).
        ram = bytes(jl.memory_read8(0x20000000, 32 * 1024))
        idx = ram.find(b"SEGGER RTT\0")
        if idx >= 0:
            cb = 0x20000000 + idx
            print(f"rtt: found control block at 0x{cb:08X}", file=sys.stderr)

    if cb is None:
        print("rtt: control block not found in RAM; is the firmware running / RTT enabled?", file=sys.stderr)
        jl.close()
        return 1

    if args.reset:
        # Reset and let it run. The firmware re-creates the control block at
        # the same address within a few ms; its 1 kB up-buffer holds the boot
        # output until we attach, so nothing is lost.
        jl.reset(halt=False)
        time.sleep(0.3)
        if not cb_valid(cb):
            print("rtt: control block not re-created after reset", file=sys.stderr)
            jl.close()
            return 1
        print("rtt: target reset, streaming from boot", file=sys.stderr)
    jl.rtt_start(cb)

    stop = False

    def _sig(*_):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _sig)
    signal.signal(signal.SIGTERM, _sig)

    print("rtt: streaming (Ctrl-C to stop; type commands + Enter)", file=sys.stderr)
    stdin_fd = sys.stdin.fileno() if not sys.stdin.closed else None
    try:
        while not stop:
            data = jl.rtt_read(args.channel, 4096)
            if data:
                sys.stdout.write(bytes(data).decode("utf-8", errors="replace"))
                sys.stdout.flush()
            # Forward console input (tty or pipe) to the target, line-buffered.
            if stdin_fd is not None:
                r, _, _ = select.select([stdin_fd], [], [], 0)
                if r:
                    line = os.read(stdin_fd, 4096)
                    if not line:
                        stdin_fd = None  # EOF on a pipe: keep streaming output
                    else:
                        jl.rtt_write(args.channel, list(line.replace(b"\n", b"\r\n")))
            if not data:
                time.sleep(0.02)
    finally:
        try:
            jl.rtt_stop()
        except Exception:
            pass
        jl.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
