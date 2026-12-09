"""Wide battery copper, generated from the placement.

The battery path is the one place where the Power netclass (0.4 mm, autorouted) is not
good enough: the SIM7080G pulls ~2 A bursts through BT1 -> Q1/Q2 -> U1, and the series
link between the two CR123A cells carries the same current.  Freerouting would also lift
such a net through a single 0.6 mm via.  So board.BATTERY_NETS are kept away from the
autorouter (they are in HAND_ROUTED) and their copper is written here instead, anchored
to the pads so it follows the placement:

* Net-(BT1-BT1-), the series link between BT1 pads 3 and 4: a 3 mm wide track on both
  outer layers (the pads are 3.2 mm THT).
* BAT+: 2 mm on B.Cu from BT1 pad 1 (bottom right of the holder) diagonally up to the
  holder's top edge and west to J1 pin 1, which is THT (the BAT EXT header) - that pin is
  the only layer change, no via.  On F.Cu 0.8 mm from J1 pin 1 into Q1 pin 3 (the P-FET
  source), with two 0.8 mm vias under it as a belt-and-braces tie to the B.Cu run, and the
  short 0.4 mm hop from Q1 pin 3 round R2 to R2 pin 1 (100k pull-up, no current).

Intermediate points are board coordinates: if BT1, J1, Q1 or R2 move, adjust ROUTES (the
DRC in checks.py will tell you).  Deterministic uuids (uid('power', ...)) so readback.py
recognises the items as generated.
"""
from common import S, find, findall, n6, uid
import board
import footprints as F

BAT_PLUS, BAT_LINK = board.BATTERY_NETS
W_LINK, W_BAT_B, W_BAT_F, W_PULLUP = 3.0, 2.0, 0.8, 0.4
VIA_SIZE, VIA_DRILL = 0.8, 0.4

# (net, layer, width, points); a point is (x, y) or ('REF', 'pad') for a pad centre.
# Consecutive points are joined by segments.
ROUTES = [
    (BAT_LINK, 'B.Cu', W_LINK, [('BT1', '3'), ('BT1', '4')]),
    (BAT_LINK, 'F.Cu', W_LINK, [('BT1', '3'), ('BT1', '4')]),
    # 45 degree diagonal from pad 1 to the holder's top edge (routing left of the top cable-tie hole),
    # then west along the J1 pin row
    (BAT_PLUS, 'B.Cu', W_BAT_B, [('BT1', '1'), (97.5, 88.01), (97.5, 78.645), ('J1', '1')]),
    (BAT_PLUS, 'F.Cu', W_BAT_F, [('J1', '1'), ('Q1', '3')]),
    (BAT_PLUS, 'F.Cu', W_PULLUP, [('Q1', '3'), (86.7625, 78.0923), (88.2848, 76.57), (90.4968, 76.57),
                                  (91.3113, 75.7555), (91.3113, 75.1013), ('R2', '1')]),
]
# (net, (x, y)) through vias F.Cu <-> B.Cu
VIAS = [
    (BAT_PLUS, (84.7, 78.645)),
    (BAT_PLUS, (85.6, 78.645)),
]


def pad_centre(nl, placement, ref, num):
    x, y, rot, side = placement[ref]
    mod = F.load(nl.components[ref].footprint)
    for pad in findall(mod, 'pad'):
        if pad[1] == num:
            at = find(pad, 'at')
            px, py = float(at[1]), float(at[2])
            if side == 'B':
                py = -py
            wx, wy = F.rot_pt(px, py, rot)
            return x + wx, y + wy
    raise KeyError('%s pad %s' % (ref, num))


def _pt(nl, placement, p):
    if isinstance(p[0], str):
        return pad_centre(nl, placement, p[0], p[1])
    return float(p[0]), float(p[1])


def items(nl, placement, verbose=True):
    out = []
    for ri, (net, layer, width, pts) in enumerate(ROUTES):
        code = nl.net_code(net)
        if code is None:
            if verbose:
                print('WARNING: power_copper: net %r not in netlist' % net)
            continue
        if any(isinstance(p[0], str) and p[0] not in placement for p in pts):
            if verbose:
                print('WARNING: power_copper: unplaced part in route %d (%s)' % (ri, net))
            continue
        world = [_pt(nl, placement, p) for p in pts]
        for i in range(len(world) - 1):
            (ax, ay), (bx, by) = world[i], world[i + 1]
            if abs(ax - bx) < 1e-6 and abs(ay - by) < 1e-6:
                continue
            out.append(S('segment', S('start', n6(ax), n6(ay)), S('end', n6(bx), n6(by)), S('width', n6(width)),
                         S('layer', layer), S('net', code), S('uuid', uid('power', net, layer, ri, i))))
    for vi, (net, (x, y)) in enumerate(VIAS):
        code = nl.net_code(net)
        if code is None:
            continue
        out.append(S('via', S('at', n6(x), n6(y)), S('size', n6(VIA_SIZE)), S('drill', n6(VIA_DRILL)),
                     S('layers', 'F.Cu', 'B.Cu'), S('net', code), S('uuid', uid('power', net, 'via', vi))))
    return out


if __name__ == '__main__':
    import netlist as N
    import placement_io
    from common import dump
    for it in items(N.export(), placement_io.read()):
        print(dump(it))
