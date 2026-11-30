"""One-shot: build the first placement.py from the v1 board.

Surviving parts keep their v1 position (refdes mapping below); new parts are dropped
on a coarse grid near their cluster's anchor in free board area.  Run once; afterwards
placement.py is maintained by hand / readback.py.
"""
import sys

from common import PROJECT_DIR, parse, find, findall
import board
import footprints as F
import netlist as N
import placement_io

V1_PCB = PROJECT_DIR + '/oroc_v2-backups/oroc_v2.kicad_pcb.kicad9'

# v1 ref -> v2 ref
MAP = {
    'BT2': 'BT1', 'J7': 'J1', 'Q1': 'Q1', 'R4': 'R2', 'C15': 'C1',
    'U8': 'U1', 'L3': 'L1', 'C16': 'C2', 'SW3': 'SW1', 'J8': 'J2', 'TP2': 'TP2', 'TP1': 'TP3',
    'SW2': 'SW2',
    'U3': 'U6', 'J5': 'J4', 'C17': 'C8', 'C18': 'C9', 'TP5': 'TP5', 'TP6': 'TP6', 'R5': 'R16', 'R8': 'R17',
    'SW1': 'SW3',
    'U1': 'U7', 'J2': 'J5', 'C12': 'C13', 'C13': 'C14', 'C11': 'C10', 'C4': 'C11', 'C10': 'C12',
    'Card1': 'J6', 'U4': 'U9', 'C9': 'C16',
    'U5': 'U10', 'C1': 'C17', 'R2': 'R22', 'C8': 'R23',
    'U6': 'U11', 'BUZZER1': 'BZ1', 'Q2': 'Q8', 'D1': 'D2', 'R6': 'R25', 'R7': 'R26',
}

# Fixed positions for new parts whose location is dictated by mechanics.
FIXED = {
    'J3': (137.5, 73.1, 180, 'F'),      # USB-C at the top edge, mouth facing out
    'BT1': (96.9, 99.0, 180, 'F'),      # v1 had the holder courtyard 0.08 mm over the left edge
    # SIM7080G is larger than the nRF9160 it replaces: shift it right, move the modem
    # decoupling and the sensor passives out from under it.
    'U7': (145.0, 101.75, -90, 'F'),
    'SW2': (166.2, 72.1, 0, 'F'),       # 0.5 mm further from the top edge than on v1
    'C10': (143.1, 90.1, 90, 'F'),
    'C11': (141.4, 90.3, -90, 'F'),
    'C12': (144.9, 90.7, 90, 'F'),
    'R22': (136.5, 88.0, 0, 'F'),
    'R23': (138.5, 88.0, 0, 'F'),
    'C17': (140.5, 88.0, 0, 'F'),
    'U10': (138.75, 90.5, 90, 'F'),
}

# Where new parts of each cluster are seeded (free area after the v1 -> v2 changes).
ANCHORS = {
    'A battery': (92.0, 80.5),
    'B buck': (90.0, 73.0),
    'C ldo': (101.0, 79.0),
    'D usb': (137.5, 80.0),
    'E bridge': (166.0, 104.0),
    'F mcu': (158.0, 78.0),
    'G modem': (134.0, 112.0),
    'H shifter': (156.0, 95.0),
    'I sim': (127.0, 108.0),
    'J sensors': (122.0, 72.0),
}
GRID = 0.5
MARGIN = 0.4


def v1_positions():
    doc = parse(open(V1_PCB).read())
    pos = {}
    for fp in findall(doc, 'footprint'):
        ref = [p for p in findall(fp, 'property') if p[1] == 'Reference'][0][2]
        at = find(fp, 'at')
        rot = float(at[3]) if len(at) > 3 else 0.0
        side = 'B' if find(fp, 'layer')[1] == 'B.Cu' else 'F'
        pos[ref] = (float(at[1]), float(at[2]), rot, side)
    return pos


def overlaps(a, b, m=MARGIN):
    return not (a[2] + m <= b[0] or b[2] + m <= a[0] or a[3] + m <= b[1] or b[3] + m <= a[1])


def fits(bb, occupied):
    x0, y0, x1, y1 = bb
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        if not board.inside_board(x, y, board.EDGE_MARGIN):
            return False
    for hx, hy in board.HOLES:
        r = board.HOLE_KEEPOUT_R
        if overlaps(bb, (hx - r, hy - r, hx + r, hy + r), 0):
            return False
    return not any(overlaps(bb, o) for o in occupied)


def find_spot(lib_id, anchor, rot, side, occupied):
    ax, ay = anchor
    best = None
    rmax = 60
    for ring in range(0, int(rmax / GRID)):
        r = ring * GRID
        cands = []
        if ring == 0:
            cands = [(ax, ay)]
        else:
            n = max(8, int(2 * 3.1416 * r / GRID))
            import math
            cands = [(ax + r * math.cos(2 * math.pi * i / n), ay + r * math.sin(2 * math.pi * i / n)) for i in range(n)]
        for cx, cy in cands:
            cx = round(cx / GRID) * GRID
            cy = round(cy / GRID) * GRID
            bb = F.world_bbox(lib_id, cx, cy, rot, side)
            if fits(bb, occupied):
                return cx, cy
    raise RuntimeError('no free spot for %s near %s' % (lib_id, anchor))


def main():
    nl = N.export()
    v1 = v1_positions()
    cl = placement_io.clusters()
    placement = {}
    occupied = []
    for v1ref, v2ref in MAP.items():
        if v2ref not in nl.components:
            print('skip %s -> %s (not in netlist)' % (v1ref, v2ref))
            continue
        placement[v2ref] = v1[v1ref]
    placement.update({r: p for r, p in FIXED.items() if r in nl.components})
    # seeded parts are taken as they were on v1 (a working board); only report overlaps
    # among them (footprint sizes changed for a few) so they can be fixed in the GUI.
    seeded = {}
    for ref in list(placement):
        x, y, rot, side = placement[ref]
        bb = F.world_bbox(nl.components[ref].footprint, x, y, rot, side)
        for other, obb in seeded.items():
            if overlaps(bb, obb, 0) and 'BT1' not in (ref, other):
                print('note: seeded %s overlaps %s (fix in GUI)' % (ref, other))
        seeded[ref] = bb
        occupied.append(bb)
    # new parts: big ones first so passives fill around them
    todo = [r for r in nl.components if r not in placement]

    def area(r):
        b = F.courtyard_bbox(nl.components[r].footprint)
        return (b[2] - b[0]) * (b[3] - b[1])
    todo.sort(key=lambda r: (-area(r), r))
    for ref in todo:
        c = nl.components[ref]
        anchor = ANCHORS.get(cl.get(ref, ''), (128.0, 95.0))
        side = 'F'
        rot = 0
        x, y = find_spot(c.footprint, anchor, rot, side, occupied)
        placement[ref] = (x, y, rot, side)
        occupied.append(F.world_bbox(c.footprint, x, y, rot, side))
        print('placed %-5s %-45s at (%.1f, %.1f)' % (ref, c.footprint, x, y))
    missing = set(nl.components) - set(placement)
    assert not missing, missing
    placement_io.write(placement)
    print('wrote placement.py with %d parts' % len(placement))


if __name__ == '__main__':
    sys.exit(main())
