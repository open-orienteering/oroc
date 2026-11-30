#!/usr/bin/env python3
"""Generate the oroc_v2 schematic (root + two child sheets) from code.

    python3 tools/schgen/generate.py            # write the three .kicad_sch files
    python3 tools/schgen/generate.py --check    # also run collision / ERC / netlist checks + PDF/PNG export
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
PROJECT_DIR = os.path.abspath(os.path.join(HERE, '..', '..'))

from sexp import dump  # noqa: E402
import root, power_usb, mcu_modem  # noqa: E402
from parts import PARTS, SHEET_OF  # noqa: E402


def build_all():
    sheets = [root.build(), power_usb.build(), mcu_modem.build()]
    errors = [e for s in sheets for e in s.errors]
    # every part placed exactly once, on the sheet its cluster says
    placed = {}
    for s in sheets:
        for ref in s.order:
            if ref in placed:
                errors.append(f'{ref} placed on both {placed[ref]} and {s.filename}')
            placed[ref] = s.filename
    placed = {r: f for r, f in placed.items() if not r.startswith('#')}
    for ref in PARTS:
        if ref not in placed:
            errors.append(f'{ref} ({PARTS[ref].value}) is in parts.py but not placed')
        elif placed[ref] != SHEET_OF[ref] + '.kicad_sch':
            errors.append(f'{ref} placed on {placed[ref]} but belongs to {SHEET_OF[ref]}')
    return sheets, errors


def write(sheets, upgrade=True):
    for s in sheets:
        path = os.path.join(PROJECT_DIR, s.filename)
        with open(path, 'w') as f:
            f.write(dump(s.sexp()))
        print(f'wrote {os.path.relpath(path, PROJECT_DIR)}  ({len([r for r in s.order if not r.startswith("#")])} parts, '
              f'{len(s.wires)} wires, {len(s.labels)} labels)')
    if upgrade:
        # The generator emits the KiCad 9 dialect; let the installed KiCad rewrite the files in
        # its own current format so the GUI does not report "created by an older version".
        # Must run inside the project directory so the per-project instance data keeps its name.
        import subprocess
        for s in sheets:
            r = subprocess.run(['kicad-cli', 'sch', 'upgrade', s.filename], cwd=PROJECT_DIR, capture_output=True, text=True)
            if r.returncode != 0 or 'Successfully' not in r.stdout:
                sys.exit(f'kicad-cli sch upgrade {s.filename} failed: {r.stdout} {r.stderr}')
        with open(os.path.join(PROJECT_DIR, sheets[0].filename)) as f:
            ver = [l.strip() for l in f.readlines()[1:4]]
        print('upgraded to native format:', ' '.join(ver))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true', help='run checks.py after generating')
    ap.add_argument('--no-export', action='store_true', help='skip PDF/PNG export in --check')
    ap.add_argument('--no-upgrade', action='store_true', help='keep the KiCad 9 dialect (skip kicad-cli sch upgrade)')
    args = ap.parse_args()
    sheets, errors = build_all()
    for e in errors:
        print('ERROR:', e)
    write(sheets, upgrade=not args.no_upgrade)
    if errors:
        sys.exit(1)
    if args.check:
        import checks
        sys.exit(checks.run(sheets, export=not args.no_export))


if __name__ == '__main__':
    main()
