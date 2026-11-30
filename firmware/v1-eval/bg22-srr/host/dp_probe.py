#!/usr/bin/env python3
"""Low-level SWD identification without any target-specific init.

Connects the debug port only, then prints DPIDR, TARGETID and the IDR of every
access port. Works on locked chips (only the DP and AP IDR registers are read).

Usage:
    dp_probe.py [--freq HZ] [--json]

Exit codes:
    0  a DP answered
    1  no DP / probe error
    2  no probe connected

Interpretation hints printed at the end:
    TARGETID designer 0x289  -> Nordic (nRF91 family code 0x009)
    CTRL-AP IDR 0x12880000   -> Nordic CTRL-AP
    Silabs Series 2 has a Cortex-M33 AHB5-AP (0x84770001) plus a Silabs-specific
    AP (IDR designer 0x4FB / JEP106 Silicon Labs) used by Commander for unlock.
"""

from __future__ import annotations

import argparse
import json
import sys

from pyocd.core.helpers import ConnectHelper
from pyocd.coresight import ap as apmod
from pyocd.coresight.dap import DP_IDR, DP_TARGETID

NORDIC_DESIGNER = 0x289          # TARGETID[11:0] incl. bit0
SILABS_JEP106 = 0x4FB            # continuation 0x0? Silabs: JEP106 bank 0, id 0x7B? use name match too


def designer_of_idr(idr: int) -> int:
    # AP IDR[31:28] revision, [27:24] JEP106 continuation, [23:17] JEP106 id, [16:13] class, [12:8] variant, [7:0] type
    cont = (idr >> 24) & 0xF
    ident = (idr >> 17) & 0x7F
    return (cont << 7) | ident


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--freq", type=int, default=2_000_000, help="SWD clock in Hz (default 2 MHz)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--uid", help="probe unique id (if several probes)")
    args = ap.parse_args(argv)

    session = ConnectHelper.session_with_chosen_probe(
        blocking=False,
        unique_id=args.uid,
        target_override="cortex_m",
        options={"frequency": args.freq, "auto_unlock": False, "connect_mode": "attach"},
    )
    if session is None:
        print("no debug probe connected", file=sys.stderr)
        return 2

    result = {"probe": None, "dpidr": None, "targetid": None, "aps": [], "verdict": ""}
    try:
        session.open(init_board=False)
        result["probe"] = session.probe.description
        dp = session.target.dp
        dp.connect()
        result["dpidr"] = dp.read_reg(DP_IDR)
        try:
            result["targetid"] = dp.read_reg(DP_TARGETID)
        except Exception:
            result["targetid"] = None

        # Enumerate APs by IDR (ADIv5, up to 8 is plenty for these parts).
        for apsel in range(8):
            addr = apmod.APv1Address(apsel)
            try:
                if not apmod.AccessPort.probe(dp, apsel):
                    break
                a = apmod.AccessPort.create(dp, addr)
                idr, name = a.idr, type(a).__name__
            except Exception as e:  # noqa: BLE001
                result["aps"].append({"apsel": apsel, "idr": 0, "type": f"error: {e}", "designer": 0})
                break
            result["aps"].append({"apsel": apsel, "idr": idr, "type": name,
                                  "designer": designer_of_idr(idr)})
    except Exception as e:  # noqa: BLE001
        result["verdict"] = f"no DP response: {e}"
        if args.json:
            print(json.dumps(result))
        else:
            print(result["verdict"])
        return 1
    finally:
        try:
            session.close()
        except Exception:
            pass

    tid = result["targetid"]
    verdict = []
    if tid is not None and (tid & 0xFFF) == NORDIC_DESIGNER:
        fam = (tid >> 16) & 0xFFF
        verdict.append(f"NORDIC target (TARGETID family 0x{fam:03X}) -> you are on an nRF, not the BG22")
    else:
        if any(a["idr"] == 0x12880000 for a in result["aps"]):
            verdict.append("Nordic CTRL-AP present -> Nordic target")
        else:
            verdict.append("not Nordic")
        if any((a["idr"] & 0xFFFFFFFF) == 0x84770001 for a in result["aps"]):
            verdict.append("Cortex-M33 AHB5-AP present (consistent with EFR32BG22)")
    result["verdict"] = "; ".join(verdict)

    if args.json:
        print(json.dumps(result))
        return 0

    print(f"probe    : {result['probe']}")
    print(f"DPIDR    : 0x{result['dpidr']:08X}")
    print(f"TARGETID : {'0x%08X' % tid if tid is not None else 'n/a'}")
    for a in result["aps"]:
        print(f"AP[{a['apsel']}]   : IDR 0x{a['idr']:08X}  {a['type']}  designer 0x{a['designer']:03X}")
    print(f"verdict  : {result['verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
