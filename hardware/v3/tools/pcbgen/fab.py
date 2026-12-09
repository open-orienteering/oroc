"""Fabrication outputs for JLCPCB (board + SMT assembly) into fab/.

    fab/gerbers/*.g*, -PTH.drl, -NPTH.drl  plot of all fab layers + Excellon drill, plated and non-plated holes in
                                         separate files (JLCPCB's KiCad guide); the .gbrjob stays out of the zip
    fab/oroc_v3-gerbers.zip              the above, zipped for upload
    fab/oroc_v3-cpl.csv                  JLC pick-and-place (Designator, Mid X, Mid Y, Layer, Rotation)
    fab/oroc_v3-bom.csv                  JLC BOM (Comment, Designator, Footprint, LCSC Part #) from the schematic
    fab/reports/                         drc.json / stats.json (written by checks.py)

Everything is derived from the generated board/schematic; run as `generate.py --route --check --fab`.

CPL rotation: JLC's zero orientation for a part is its EasyEDA/LCSC footprint, which for the
KiCad-library packages differs from KiCad's zero (SOT-23 is upside down, TSSOP/SOT-23-6/LGA
are turned 90 degrees).  JLC_ROTATION below holds the per-footprint offset that is added to the
KiCad rotation; the values were measured by `jlc_verify.py` (it overlays the KiCad pads on the
EasyEDA pads of the LCSC part actually ordered) and that tool also catches BOM lines whose
LCSC part has another package than the footprint.  Bottom-side parts are converted the way
JLC wants them (as seen from below, 180 - angle); nothing is fitted on the back of this board.

CPL position: JLC wants the part centre, which is the EasyEDA footprint origin.  KiCad's
position file gives the KiCad footprint origin instead; JLC_ORIGIN holds the shift for the
footprints where the two differ (the 1x2 pin header: KiCad puts the origin on pin 1).
"""
import argparse
import csv
import io
import math
import os
import re
import sys
import zipfile

from common import FAB_DIR, PCB_FILE, PROJECT_DIR, ROOT_SCH, kicad_cli, ensure_dir

GERBER_DIR = os.path.join(FAB_DIR, 'gerbers')
GERBER_LAYERS = ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu', 'F.Paste', 'B.Paste', 'F.SilkS', 'B.SilkS',
                 'F.Mask', 'B.Mask', 'Edge.Cuts']
STEM = 'oroc_v3'

# Degrees to add to the KiCad rotation so JLC's machine sees pin 1 where its library has it.
# Footprints from oroc_v3.pretty that were imported from EasyEDA are JLC's own orientation (0).
# Every footprint on the CPL must be listed here; cpl() refuses to guess (`jlc_verify.py` tells
# you the number for a new one).
JLC_ROTATION = {
    'Package_TO_SOT_SMD:SOT-23': 180,
    'Package_TO_SOT_SMD:SOT-23-6': 270,
    'Package_SO:TSSOP-16_4.4x5mm_P0.65mm': 270,
    'Package_LGA:LGA-12_2x2mm_P0.5mm': 270,
    'Package_DFN_QFN:QFN-24-1EP_4x4mm_P0.5mm_EP2.6x2.6mm': 0,
    'Diode_SMD:D_SOD-123': 0,
    'Inductor_SMD:L_1008_2520Metric': 0,
    'Resistor_SMD:R_0402_1005Metric': 0,
    'Resistor_SMD:R_0603_1608Metric': 0,
    'Resistor_SMD:R_1206_3216Metric': 0,
    'Capacitor_SMD:C_0402_1005Metric': 0,
    'Capacitor_SMD:C_0603_1608Metric': 0,
    'Capacitor_SMD:C_0805_2012Metric': 0,
    'Capacitor_SMD:C_1206_3216Metric': 0,
    'Capacitor_SMD:C_1210_3225Metric': 0,
    'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical': 270,
    # EasyEDA C411563 numbers rear GND=1 and RF SIG=4 (at y=-1.5); our KiCad footprint has SIG=1 at y=+1.5.
    'oroc_v3:U.FL_KH-IPEX-K501-29': 180,
}
EASYEDA_LIB = 'oroc_v3:'

# JLC's reference point is the EasyEDA footprint origin (the part's centre).  KiCad-library
# footprints whose origin is elsewhere need this shift, in KiCad footprint-local mm (x right,
# y down, unrotated), added to the KiCad position.  Also measured by `jlc_verify.py`.
JLC_ORIGIN = {
    'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical': (0.0, 1.27),     # KiCad origin is pin 1, centre is between the pins
}


def jlc_position(footprint, x, y, kicad_rot, side):
    """JLC CPL (x, y) in KiCad board coordinates (y down) for a footprint whose KiCad origin is at (x, y)."""
    dx, dy = JLC_ORIGIN.get(footprint, (0.0, 0.0))
    if side == 'bottom':
        dy = -dy                                   # KiCad flips a footprint about its own x axis
    t = math.radians(float(kicad_rot))             # KiCad rotation: counter-clockwise on screen
    return (x + dx * math.cos(t) + dy * math.sin(t), y - dx * math.sin(t) + dy * math.cos(t))


def jlc_rotation(footprint, kicad_rot, side):
    """JLC CPL angle for a footprint placed at KiCad angle `kicad_rot` on 'top' / 'bottom'."""
    if footprint in JLC_ROTATION:
        offset = JLC_ROTATION[footprint]
    elif footprint.startswith(EASYEDA_LIB):
        offset = 0
    else:
        raise KeyError(footprint)
    rot = float(kicad_rot)
    if side == 'bottom':
        rot = 180.0 - rot
    return (rot + offset) % 360.0


def gerbers():
    ensure_dir(GERBER_DIR)
    for f in os.listdir(GERBER_DIR):
        os.remove(os.path.join(GERBER_DIR, f))
    kicad_cli('pcb', 'export', 'gerbers', '-o', GERBER_DIR + '/', '-l', ','.join(GERBER_LAYERS),
              '--subtract-soldermask', '--use-drill-file-origin', '--no-x2', '--no-netlist', '--check-zones', PCB_FILE)
    kicad_cli('pcb', 'export', 'drill', '-o', GERBER_DIR + '/', '--format', 'excellon', '--drill-origin', 'plot',
              '--excellon-zeros-format', 'decimal', '--excellon-separate-th', PCB_FILE)
    # JLCPCB's KiCad guide: plated and non-plated holes in separate files, no map, no job file
    files = sorted(f for f in os.listdir(GERBER_DIR) if not f.endswith('.gbrjob'))
    z = os.path.join(FAB_DIR, STEM + '-gerbers.zip')
    with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            zf.write(os.path.join(GERBER_DIR, f), f)
    return z, files


def cpl():
    """JLC CPL from the KiCad position file (drill/place origin, mm, both sides)."""
    tmp = os.path.join(FAB_DIR, STEM + '-pos.csv')
    kicad_cli('pcb', 'export', 'pos', '-o', tmp, '--format', 'csv', '--units', 'mm', '--use-drill-file-origin',
              '--exclude-dnp', PCB_FILE)
    import netlist as N
    nl = N.export()
    not_assembled = {r for r, c in nl.components.items() if c.exclude_from_bom}
    rows = [r for r in csv.DictReader(open(tmp, newline='')) if r['Ref'] not in not_assembled]
    os.remove(tmp)
    unknown = sorted({nl.components[r['Ref']].footprint for r in rows
                      if nl.components[r['Ref']].footprint not in JLC_ROTATION
                      and not nl.components[r['Ref']].footprint.startswith(EASYEDA_LIB)})
    if unknown:
        raise SystemExit('fab: no JLC rotation offset for %s -- run tools/pcbgen/jlc_verify.py and add it to '
                         'fab.JLC_ROTATION' % ', '.join(unknown))
    out = os.path.join(FAB_DIR, STEM + '-cpl.csv')
    with open(out, 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['Designator', 'Mid X', 'Mid Y', 'Layer', 'Rotation'])
        for r in rows:
            fp = nl.components[r['Ref']].footprint
            rot = jlc_rotation(fp, r['Rot'], r['Side'])
            # the position file is y-up from the drill/place origin; shift in board (y-down) terms, then convert back
            x, y = jlc_position(fp, float(r['PosX']), -float(r['PosY']), r['Rot'], r['Side'])
            w.writerow([r['Ref'], '%.4fmm' % x, '%.4fmm' % -y, 'Top' if r['Side'] == 'top' else 'Bottom', '%g' % rot])
    return out, len(rows)


def bom():
    """JLC BOM straight from the schematic (one line per Value+Footprint+LCSC, DNP excluded)."""
    out = os.path.join(FAB_DIR, STEM + '-bom.csv')
    kicad_cli('sch', 'export', 'bom', '-o', out,
              '--fields', 'Value,Reference,Footprint,LCSC,QUANTITY,${EXCLUDE_FROM_BOM}',
              '--labels', 'Comment,Designator,Footprint,LCSC Part #,Qty,Excluded',
              '--group-by', 'Value,Footprint,LCSC,${EXCLUDE_FROM_BOM}', '--exclude-dnp',
              '--ref-range-delimiter', '', ROOT_SCH)          # R12,R13,... not R12-R17: JLC matches designators to the CPL one by one
    rows = [r for r in csv.DictReader(open(out, newline='')) if not r['Excluded'].strip()]
    cols = ['Comment', 'Designator', 'Footprint', 'LCSC Part #', 'Qty']
    with open(out, 'w', newline='') as f:
        w = csv.writer(f, quoting=csv.QUOTE_ALL)
        w.writerow(cols)
        for r in rows:
            w.writerow([r[c] for c in cols])
    missing = [r['Designator'] for r in rows if not r['LCSC Part #'].strip()]
    return out, len(rows), missing


def run():
    ensure_dir(FAB_DIR)
    z, files = gerbers()
    print('fab: %d gerber/drill files -> %s' % (len(files), os.path.relpath(z, PROJECT_DIR)))
    cpl_file, n = cpl()
    print('fab: %d placements -> %s' % (n, os.path.relpath(cpl_file, PROJECT_DIR)))
    out, n, missing = bom()
    print('fab: %d BOM lines -> %s' % (n, os.path.relpath(out, PROJECT_DIR)))
    if missing:
        print('fab: WARNING no LCSC part number (JLC will not place these; add the code in schgen parts.py '
              'or confirm they are not assembled): %s' % ', '.join(missing))
    probs = designator_problems(out, cpl_file)
    for p in probs:
        print('fab: ERROR ' + p)
    return 1 if probs else 0


def designator_problems(bom_file, cpl_file):
    """JLC matches BOM rows to placements by designator, so the two files must name exactly the same parts.
    KiCad exports a reference that does not end in a digit ("C10A") as "C10A?" in the BOM but not in the
    position file, which once left six parts unmatched."""
    bom_refs = [d.strip() for r in csv.DictReader(open(bom_file, newline='')) for d in r['Designator'].split(',')]
    cpl_refs = [r['Designator'].strip() for r in csv.DictReader(open(cpl_file, newline=''))]
    probs = []
    bad = sorted({d for d in bom_refs + cpl_refs if not re.fullmatch(r'[A-Z]+[0-9]+', d)})
    if bad:
        probs.append('designators that are not letters + digits: %s' % ', '.join(bad))
    for name, refs in (('BOM', bom_refs), ('CPL', cpl_refs)):
        dup = sorted({d for d in refs if refs.count(d) > 1})
        if dup:
            probs.append('%s lists a designator more than once: %s' % (name, ', '.join(dup)))
    only_bom, only_cpl = sorted(set(bom_refs) - set(cpl_refs)), sorted(set(cpl_refs) - set(bom_refs))
    if only_bom:
        probs.append('in the BOM but not in the CPL: %s' % ', '.join(only_bom))
    if only_cpl:
        probs.append('in the CPL but not in the BOM: %s' % ', '.join(only_cpl))
    return probs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.parse_args(argv)
    return run()


if __name__ == '__main__':
    sys.exit(main())
