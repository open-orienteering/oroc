#!/usr/bin/env python3
"""
BLE terminal for the oroc_v2 console (PC side of the firmware's ble_term.c).

Connects to the unit advertising as "oroc" (TI Data Stream service), enables
notifications on Data Out and writes console commands to Data In. Output is
printed as it arrives.

    ./ble_term.py                      # scan, connect, interactive
    ./ble_term.py -c "info"            # one-shot: send, collect ~2 s, exit
    ./ble_term.py -c "acc watch 3" -t 5
    ./ble_term.py --addr 40:F3:B0:0A:CB:02 -c vbat

Requires: python3 -m pip install --user bleak   (tools/setup-env.sh does this)
"""
import argparse
import asyncio
import sys

try:
    from bleak import BleakClient, BleakScanner
    from bleak.exc import BleakError
except ModuleNotFoundError:
    sys.exit("ble_term: python module 'bleak' missing — run  python3 -m pip install --user bleak"
             "  (or ./tools/setup-env.sh)")

SERVICE_UUID = "f000c0c0-0451-4000-b000-000000000000"
DATA_IN_UUID = "f000c0c1-0451-4000-b000-000000000000"   # write (command)
DATA_OUT_UUID = "f000c0c2-0451-4000-b000-000000000000"  # notify (console output)


async def find(name, addr, timeout):
    if addr:
        return addr
    print(f"scanning for '{name}' ({timeout:.0f} s)...", file=sys.stderr)
    dev = await BleakScanner.find_device_by_filter(
        lambda d, ad: (ad.local_name or d.name or "") == name
        or SERVICE_UUID in (ad.service_uuids or []),
        timeout=timeout,
    )
    if dev is None:
        sys.exit("ble_term: device not found (is it in IDLE mode? 'rx off' / 'ble on')")
    print(f"found {dev.name} {dev.address}", file=sys.stderr)
    return dev.address


async def run(args):
    addr = await find(args.name, args.addr, args.scan)
    done = asyncio.Event()

    def on_notify(_, data: bytearray):
        sys.stdout.write(data.decode("utf-8", "replace"))
        sys.stdout.flush()

    async with BleakClient(addr, timeout=20.0) as client:
        print(f"connected, MTU {client.mtu_size}", file=sys.stderr)
        await client.start_notify(DATA_OUT_UUID, on_notify)

        async def send(line):
            await client.write_gatt_char(DATA_IN_UUID, (line + "\n").encode(), response=False)

        if args.command:
            await asyncio.sleep(0.3)        # let the hello banner through
            await send(args.command)
            await asyncio.sleep(args.timeout)
        else:
            print("interactive: type commands, Ctrl-D to quit", file=sys.stderr)
            loop = asyncio.get_running_loop()
            while client.is_connected:
                line = await loop.run_in_executor(None, sys.stdin.readline)
                if not line:
                    break
                line = line.rstrip("\r\n")
                if line and client.is_connected:
                    await send(line)
        if client.is_connected:
            await client.stop_notify(DATA_OUT_UUID)
        else:
            # e.g. 'rx on' hands the radio to the SRR receiver and drops BLE
            print("ble_term: device disconnected", file=sys.stderr)


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("-c", "--command", help="one-shot console command")
    p.add_argument("-t", "--timeout", type=float, default=2.0, help="seconds to collect output (one-shot)")
    p.add_argument("--name", default="oroc", help="advertised name (default oroc)")
    p.add_argument("--addr", help="skip scanning, connect to this BD address")
    p.add_argument("--scan", type=float, default=10.0, help="scan timeout in seconds")
    args = p.parse_args()
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        pass
    except BleakError as e:
        sys.exit(f"ble_term: {e}")


if __name__ == "__main__":
    main()
