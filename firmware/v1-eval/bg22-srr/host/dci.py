#!/usr/bin/env python3
"""EFR32 Series 2 Debug Challenge Interface (DCI) over SWD via pyOCD.

Talks to the Secure Element through the DCI access port (APSEL 1) as described
in Silicon Labs AN1303. Works on debug-locked parts, with any pyOCD probe
(nRF DK J-Link OB, CMSIS-DAP, ...). No Simplicity Commander needed.

Commands:
  status            SE status: boot status, SE/MCU fw version, debug lock bits
  serial            16-byte SE serial number
  erase-device      SE "Erase Device" (0x430F): mass-erase flash+RAM and UNLOCK debug.
                    Only works while "device erase" is still enabled (status bit 1).
  raw ID [--payload HEX]  send an arbitrary command word (ID<<16|opt1<<8|opt2)

Examples:
  dci.py status
  dci.py erase-device --yes
"""

from __future__ import annotations

import argparse
import struct
import sys
import time

from pyocd.core.helpers import ConnectHelper
from pyocd.coresight import ap as apmod
from pyocd.coresight.dap import DP_IDR

DCI_APSEL = 1
DCI_WDATA = 0x1000
DCI_RDATA = 0x1004
DCI_STATUS = 0x1008
ST_WPENDING = 1 << 0
ST_RDATAVALID = 1 << 8

CMD_ENABLE_SECURE_DEBUG = 0x430D
CMD_DISABLE_DEVICE_ERASE = 0x430E    # permanent! never sent by this tool
CMD_ERASE_DEVICE = 0x430F
CMD_GET_SERIAL = 0xFE00
CMD_GET_STATUS = 0xFE01


class Dci:
    def __init__(self, freq: int, uid: str | None):
        self.session = ConnectHelper.session_with_chosen_probe(
            blocking=False, unique_id=uid, target_override="cortex_m",
            options={"frequency": freq, "auto_unlock": False, "connect_mode": "attach"})
        if self.session is None:
            raise SystemExit("no debug probe connected")
        self.session.open(init_board=False)
        self.dp = self.session.target.dp
        self.dp.connect()
        idr = self.dp.read_reg(DP_IDR)
        if idr != 0x6BA02477:
            raise SystemExit(f"DPIDR 0x{idr:08X} is not a Cortex-M33 SW-DP; not a Series 2 part?")
        self.ap = apmod.AccessPort.create(self.dp, apmod.APv1Address(DCI_APSEL))
        # AN1303: CSW = 0x22000002 (32-bit transfers)
        self.ap.write_reg(0x00, 0x22000002)

    def close(self):
        try:
            self.session.close()
        except Exception:
            pass

    def _status(self) -> int:
        return self.ap.read32(DCI_STATUS)

    def _write_word(self, w: int, timeout=2.0):
        t0 = time.time()
        while True:
            st = self._status()
            if st & ST_RDATAVALID:
                raise RuntimeError("SE has a pending response; drain it first (RDATAVALID set)")
            if not (st & ST_WPENDING):
                break
            if time.time() - t0 > timeout:
                raise TimeoutError("WPENDING stuck")
        self.ap.write32(DCI_WDATA, w)

    def _read_word(self, timeout=5.0) -> int:
        t0 = time.time()
        while not (self._status() & ST_RDATAVALID):
            if time.time() - t0 > timeout:
                raise TimeoutError("no response from SE (RDATAVALID never set)")
            time.sleep(0.005)
        return self.ap.read32(DCI_RDATA)

    def command(self, cmd_id: int, opt1=0, opt2=0, payload: bytes = b"", resp_timeout=5.0):
        words = [((cmd_id & 0xFFFF) << 16) | ((opt1 & 0xFF) << 8) | (opt2 & 0xFF)]
        if len(payload) % 4:
            raise ValueError("payload must be a multiple of 4 bytes")
        words += list(struct.unpack("<%dI" % (len(payload) // 4), payload))
        length = 4 * (1 + len(words))
        self._write_word(length)
        for w in words:
            self._write_word(w)
        first = self._read_word(resp_timeout)
        total_len = first & 0xFFFF
        code = first >> 16
        resp = []
        for _ in range((total_len - 4) // 4):
            resp.append(self._read_word(resp_timeout))
        return code, resp


def fmt_lock(bits: int) -> str:
    flags = []
    flags.append("DEBUG_LOCK(cfg)=%d" % (bits & 1))
    flags.append("DEVICE_ERASE_ENABLED=%d" % ((bits >> 1) & 1))
    flags.append("SECURE_DEBUG=%d" % ((bits >> 2) & 1))
    flags.append("DEBUG_LOCK(hw)=%d" % ((bits >> 5) & 1))
    return " ".join(flags)


def cmd_status(d: Dci) -> int:
    code, resp = d.command(CMD_GET_STATUS)
    print(f"response code : 0x{code:04X} ({'OK' if code == 0 else 'ERROR'})")
    if code != 0:
        return 1
    # VSE (xG22): boot, se_fw, mcu_fw, debug_lock, secboot  (5 words). HSE: 4 extra words first.
    if len(resp) >= 9:
        resp = resp[4:]
    if len(resp) < 5:
        print("unexpected payload:", [hex(x) for x in resp])
        return 1
    boot, sefw, mcufw, lock, secboot = resp[:5]
    fam = sefw >> 24
    print(f"boot status   : 0x{boot:08X} ({'boot OK' if (boot & 0xFF) == 0x20 else 'boot NOT ok'})")
    print(f"SE firmware   : v{(sefw >> 16) & 0xFF}.{(sefw >> 8) & 0xFF}.{sefw & 0xFF} (family byte {fam}: {'xG22' if fam == 1 else 'xG2%d?' % (fam + 1)})")
    print(f"MCU firmware  : 0x{mcufw:08X}")
    print(f"debug lock    : 0x{lock:08X}  {fmt_lock(lock)}")
    print(f"secure boot   : 0x{secboot:08X} ({'OTP not configured' if secboot == 0xFFFFFFFF else ('secure boot ON' if secboot & 1 else 'secure boot off')})")
    if lock & 0x21:
        if (lock >> 1) & 1:
            print("=> debug is LOCKED but device-erase is enabled: `dci.py erase-device` will unlock it.")
        else:
            print("=> debug is LOCKED and device-erase is DISABLED: this part cannot be unlocked.")
    else:
        print("=> debug is unlocked; if memory reads still fail the AHB-AP is gated by something else.")
    return 0


def cmd_serial(d: Dci) -> int:
    code, resp = d.command(CMD_GET_SERIAL)
    print(f"response code : 0x{code:04X}")
    if code == 0:
        print("serial        :", "".join("%08x" % w for w in resp))
    return 0 if code == 0 else 1


def cmd_erase(d: Dci, yes: bool) -> int:
    code, resp = d.command(CMD_GET_STATUS)
    if code != 0:
        print("could not read status first; aborting")
        return 1
    lock = (resp[4:] if len(resp) >= 9 else resp)[3]
    print(f"debug lock    : 0x{lock:08X}  {fmt_lock(lock)}")
    if not ((lock >> 1) & 1):
        print("device erase is disabled on this part; Erase Device would fail. Aborting.")
        return 1
    if not yes:
        ans = input("Erase Device: mass-erase flash+RAM of the EFR32 and unlock debug. Type 'erase' to continue: ")
        if ans.strip().lower() != "erase":
            print("aborted")
            return 1
    print("sending Erase Device (0x430F)...")
    code, _ = d.command(CMD_ERASE_DEVICE, resp_timeout=20.0)
    print(f"response code : 0x{code:04X} ({'OK' if code == 0 else 'ERROR'})")
    if code != 0:
        return 1
    print("done. Power-cycle the module (SW1 off/on) or pulse reset, then re-run probe-check.")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--freq", type=int, default=1_000_000)
    ap.add_argument("--uid")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("serial")
    e = sub.add_parser("erase-device")
    e.add_argument("--yes", action="store_true")
    r = sub.add_parser("raw")
    r.add_argument("id", type=lambda x: int(x, 0))
    r.add_argument("--opt1", type=lambda x: int(x, 0), default=0)
    r.add_argument("--opt2", type=lambda x: int(x, 0), default=0)
    r.add_argument("--payload", default="")
    args = ap.parse_args(argv)

    d = Dci(args.freq, args.uid)
    try:
        if args.cmd == "status":
            return cmd_status(d)
        if args.cmd == "serial":
            return cmd_serial(d)
        if args.cmd == "erase-device":
            return cmd_erase(d, args.yes)
        if args.cmd == "raw":
            if args.id == CMD_DISABLE_DEVICE_ERASE:
                print("refusing: 0x430E permanently disables device erase")
                return 1
            code, resp = d.command(args.id, args.opt1, args.opt2, bytes.fromhex(args.payload))
            print(f"response code 0x{code:04X}; payload: {' '.join('%08x' % w for w in resp)}")
            return 0 if code == 0 else 1
    finally:
        d.close()
    return 1


if __name__ == "__main__":
    sys.exit(main())
