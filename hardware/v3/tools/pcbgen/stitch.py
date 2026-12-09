"""GND stitching, generated from the placement.

Every GND SMD pad gets a via (plus a short stub track) right next to it, large thermal
pads get a via in the pad.  The vias tie the F/B pours to the inner GND planes, so no
GND pad depends on a thermal spoke or on the autorouter.  The autorouter never routes
GND (it sees the pours as planes and these vias as fixed copper).

Deterministic: same placement -> same vias (uuids derived from ref/pad).
"""
import math

from common import LOCKED_FILE, S, find, findall, n6, uid
import board
import footprints as F

NET = 'GND'
VIA_SIZE, VIA_DRILL = 0.45, 0.3
STUB_WIDTH = 0.2
# Only real thermal pads (both sides >= 2 mm: the modem's ground pads, the CH340K exposed pad) get a via
# in the pad.  JLCPCB does not fill vias on 4-layer boards, so a via in a capacitor or connector pad
# pulls solder away from the joint; those pads get a via beside them instead.  checks.py enforces the
# same limit on every via on the board.
VIA_IN_PAD_MIN = 2.0
MIN_PAD = 0.15                # smaller "pads" are footprint artefacts (EasyEDA dummy pads)
PAD_GAP = 0.1                 # via copper to own pad edge
CLEARANCE = 0.15              # copper to copper, other nets
HOLE_CLEARANCE = 0.25         # hole to copper, other nets
VIA_VIA = 0.75                # centre to centre, any two vias
MARGIN = 0.05
EDGE = 0.3 + VIA_SIZE / 2 + MARGIN
R = VIA_SIZE / 2
KEEP_OUT = max(CLEARANCE + R, HOLE_CLEARANCE + VIA_DRILL / 2) + MARGIN   # via centre to foreign pad copper


def pad_geometry(nl, placement):
    """World-space pads: dicts with ref, num, net, x, y, bbox (AABB), w, h, side, tht, fp centre."""
    pads = []
    for ref, comp in nl.components.items():
        if ref not in placement:
            continue
        x, y, rot, side = placement[ref]
        mod = F.load(comp.footprint)
        for pad in findall(mod, 'pad'):
            at, sz = find(pad, 'at'), find(pad, 'size')
            px, py = float(at[1]), float(at[2])
            a = float(at[3]) if len(at) > 3 else 0.0
            if side == 'B':
                py = -py
            wx, wy = F.rot_pt(px, py, rot)
            wx, wy = x + wx, y + wy
            sx, sy = float(sz[1]) / 2, float(sz[2]) / 2
            local = [(-sx, -sy), (sx, -sy), (sx, sy), (-sx, sy)]
            if pad[3] == 'custom':                     # anchor is tiny; the copper is in the primitives
                prim = find(pad, 'primitives')
                pts = []
                for g in (prim[1:] if prim else []):
                    if isinstance(g, list) and g[0] in ('gr_poly', 'gr_rect', 'gr_circle', 'gr_line'):
                        pts += F._pts_of(g)
                if pts:
                    lx = [q[0] for q in pts]
                    ly = [q[1] for q in pts]
                    local = [(min(lx), min(ly)), (max(lx), min(ly)), (max(lx), max(ly)), (min(lx), max(ly))]
                    sx, sy = (max(lx) - min(lx)) / 2, (max(ly) - min(ly)) / 2
            fl = [F.rot_pt(lx, ly, a) for lx, ly in local]          # footprint-local, relative to the pad centre
            if side == 'B':
                fl = [(qx, -qy) for qx, qy in fl]
            corners = [F.rot_pt(qx, qy, rot) for qx, qy in fl]
            xs, ys = [wx + cx for cx, _ in corners], [wy + cy for _, cy in corners]
            net = nl.pins.get((ref, pad[1]))
            layers = find(pad, 'layers')
            layer_names = [str(l) for l in layers[1:]] if layers else []
            if layer_names and not any(l.endswith('.Cu') for l in layer_names):
                continue                                   # paste/mask-only pad (e.g. EP paste windows): no copper
            tht = pad[2] in ('thru_hole', 'np_thru_hole') or any(l == '*.Cu' for l in layer_names)
            pad_side = side
            if not tht and layer_names:
                pad_side = 'B' if any(l.startswith('B.') for l in layer_names) else 'F'
            pads.append({'ref': ref, 'num': pad[1], 'net': net[1] if net else None, 'x': wx, 'y': wy,
                         'bbox': (min(xs), min(ys), max(xs), max(ys)), 'w': 2 * sx, 'h': 2 * sy,
                         'side': pad_side, 'tht': tht, 'fx': x, 'fy': y})
    return pads


def _dist_rect(x, y, bb):
    dx = max(bb[0] - x, 0, x - bb[2])
    dy = max(bb[1] - y, 0, y - bb[3])
    return math.hypot(dx, dy)


def _dist_seg(px, py, ax, ay, bx, by):
    vx, vy = bx - ax, by - ay
    l2 = vx * vx + vy * vy
    t = 0 if l2 == 0 else max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / l2))
    return math.hypot(px - (ax + t * vx), py - (ay + t * vy))


def _locked_copper():
    """Segments and vias of the hand-routed copper, as obstacles."""
    import os
    segs, vias = [], []
    if not os.path.exists(LOCKED_FILE):
        return segs, vias
    from common import parse
    for it in parse(open(LOCKED_FILE).read())[1:]:
        if not isinstance(it, list):
            continue
        if it[0] == 'segment':
            net = find(it, 'net')
            if net and net[1] == NET:          # a hand-routed GND track is no obstacle for a GND via
                continue
            a, b, w = find(it, 'start'), find(it, 'end'), find(it, 'width')
            segs.append((float(a[1]), float(a[2]), float(b[1]), float(b[2]), float(w[1])))
        elif it[0] == 'via':
            a = find(it, 'at')
            vias.append((float(a[1]), float(a[2])))
    return segs, vias


def _power_copper(nl, placement):
    """power_copper.py's generated battery copper, as obstacles (same shape as _locked_copper)."""
    import power_copper
    segs, vias = [], []
    for it in power_copper.items(nl, placement, verbose=False):
        if it[0] == 'segment':
            a, b, w = find(it, 'start'), find(it, 'end'), find(it, 'width')
            segs.append((float(a[1]), float(a[2]), float(b[1]), float(b[2]), float(w[1])))
        elif it[0] == 'via':
            a = find(it, 'at')
            vias.append((float(a[1]), float(a[2])))
    return segs, vias


class _Obstacles:
    def __init__(self, pads, nl=None, placement=None):
        self.pads = pads
        self.segs, self.vias = _locked_copper()
        if nl is not None:
            segs, vias = _power_copper(nl, placement)
            self.segs += segs
            self.vias += vias
        self.cells = {}
        for p in pads:
            bb = p['bbox']
            for cx in range(int(bb[0] // 2), int(bb[2] // 2) + 1):
                for cy in range(int(bb[1] // 2), int(bb[3] // 2) + 1):
                    self.cells.setdefault((cx, cy), []).append(p)

    def near_pads(self, x, y):
        cx, cy = int(x // 2), int(y // 2)
        out = []
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                out += self.cells.get((cx + i, cy + j), [])
        return out

    def via_ok(self, x, y, own=None):
        if not board.inside_board(x, y, EDGE) or board.near_hole(x, y):
            return False
        for _, _, (x0, y0, x1, y1), disallow in board.RULE_AREAS:       # vias span all layers
            if 'vias' in disallow and x0 - R < x < x1 + R and y0 - R < y < y1 + R:
                return False
        for p in self.near_pads(x, y):
            if p is own:
                continue
            if p['net'] == NET and not p['tht']:
                need = R + MARGIN if (own is not None and p['ref'] == own['ref']) else 0.0
                if need and _dist_rect(x, y, p['bbox']) < need:
                    return False
                continue
            if _dist_rect(x, y, p['bbox']) < KEEP_OUT:
                return False
        for vx, vy in self.vias:
            if math.hypot(x - vx, y - vy) < VIA_VIA:
                return False
        for ax, ay, bx, by, w in self.segs:
            if _dist_seg(x, y, ax, ay, bx, by) < w / 2 + KEEP_OUT:
                return False
        return True

    def stub_ok(self, x0, y0, x1, y1, own):
        # sample the stub between the pad edge and the via
        n = 4
        for k in range(1, n):
            t = k / n
            x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            for p in self.near_pads(x, y):
                if p is own or p['net'] == NET:
                    continue
                if _dist_rect(x, y, p['bbox']) < STUB_WIDTH / 2 + CLEARANCE + MARGIN:
                    return False
            for ax, ay, bx, by, w in self.segs:
                if _dist_seg(x, y, ax, ay, bx, by) < w / 2 + STUB_WIDTH / 2 + CLEARANCE + MARGIN:
                    return False
        return True


def plan(nl, placement, verbose=True):
    """[(ref, pad, via_x, via_y, side, stub_or_None)] for all stitchable GND SMD pads."""
    pads = pad_geometry(nl, placement)
    obs = _Obstacles(pads, nl, placement)
    placed = []       # (x, y)
    out, failed = [], []
    for p in sorted(pads, key=lambda p: (p['ref'], str(p['num']))):
        if p['net'] != NET or p['tht'] or min(p['w'], p['h']) < MIN_PAD:
            continue
        bb = p['bbox']
        cands = []
        if p['w'] >= VIA_IN_PAD_MIN and p['h'] >= VIA_IN_PAD_MIN:
            cands.append((-1.0, p['x'], p['y'], None))
        # outward from the footprint centre first, then the other axis directions, then diagonals,
        # then the 30-degree steps in between (tight spots such as between connector leg holes)
        ox, oy = p['x'] - p['fx'], p['y'] - p['fy']
        base = math.degrees(math.atan2(oy, ox)) if (abs(ox) > 1e-6 or abs(oy) > 1e-6) else 0.0
        base = round(base / 90) * 90
        for d in (0, 180, 90, -90, 45, -45, 135, -135, 30, -30, 60, -60, 120, -120, 150, -150):
            ang = math.radians(base + d)
            ux, uy = math.cos(ang), math.sin(ang)
            ext = abs(ux) * (bb[2] - bb[0]) / 2 + abs(uy) * (bb[3] - bb[1]) / 2
            dist = ext + PAD_GAP + R
            for extra in (0.0, 0.15, 0.3, 0.5, 0.8):
                vx, vy = p['x'] + ux * (dist + extra), p['y'] + uy * (dist + extra)
                cands.append((extra, round(vx, 3), round(vy, 3), (p['x'], p['y'])))
        cands = [c[1:] for c in sorted(cands, key=lambda c: c[0])]     # shortest stubs first, then direction order
        chosen = None
        for vx, vy, stub in cands:
            if any(math.hypot(vx - qx, vy - qy) < VIA_VIA for qx, qy in placed):
                continue
            if not obs.via_ok(vx, vy, p):
                continue
            if stub and not obs.stub_ok(stub[0], stub[1], vx, vy, p):
                continue
            chosen = (vx, vy, stub)
            break
        if chosen is None:
            failed.append('%s.%s' % (p['ref'], p['num']))
            continue
        placed.append(chosen[:2])
        out.append((p['ref'], p['num'], chosen[0], chosen[1], p['side'], chosen[2]))

    # RF coplanar GND via fence along U7.ANT_MAIN -> C13/R21/C14 -> J5 (U.FL) + guard ring around J5
    fence_pts = []
    if 'J5' in placement and 'U7' in placement:
        x_rf, y_j5 = placement['J5'][0], placement['J5'][1]
        y_u7 = placement['U7'][1]
        # Flanking columns along the 50 ohm microstrip & pi-matching network
        y = y_u7 + 8.6
        idx = 0
        while y <= y_j5 - 2.3:
            fence_pts.append(('RF_FENCE', 'L%d' % idx, round(x_rf - 1.95, 3), round(y, 3)))
            fence_pts.append(('RF_FENCE', 'R%d' % idx, round(x_rf + 2.40, 3), round(y, 3)))
            y += 1.45
            idx += 1
        # U-shaped GND via guard ring framing J5 (left, right, and bottom exit)
        for k, dy in enumerate((-1.6, 0.0, 1.6, 3.2)):
            fence_pts.append(('RF_FENCE', 'JL%d' % k, round(x_rf - 3.15, 3), round(y_j5 + dy, 3)))
            fence_pts.append(('RF_FENCE', 'JR%d' % k, round(x_rf + 3.15, 3), round(y_j5 + dy, 3)))
        for k, dx in enumerate((-1.6, 0.0, 1.6)):
            fence_pts.append(('RF_FENCE', 'JB%d' % k, round(x_rf + dx, 3), round(y_j5 + 3.45, 3)))
    # 2.4 GHz U6 antenna-keepout boundary GND stitch row (left edge of antenna keepout)
    if 'U6' in placement:
        x_edge = board.RULE_AREAS[0][2][0] - 0.55
        y0_a, y1_a = board.RULE_AREAS[0][2][1], board.RULE_AREAS[0][2][3]
        y = y0_a + 0.5
        idx = 0
        while y <= y1_a - 0.5:
            fence_pts.append(('ANT_FENCE', 'A%d' % idx, round(x_edge, 3), round(y, 3)))
            y += 1.5
            idx += 1

    n_fence = 0
    for ref, tag, vx, vy in fence_pts:
        if any(math.hypot(vx - qx, vy - qy) < VIA_VIA for qx, qy in placed):
            continue
        if not obs.via_ok(vx, vy, None):
            continue
        placed.append((vx, vy))
        out.append((ref, tag, vx, vy, 'F', None))
        n_fence += 1

    if verbose:
        print('stitch: %d GND vias (%d via-in-pad, %d RF/antenna fence); no room at: %s' % (
            len(out), sum(1 for o in out if o[5] is None) - n_fence, n_fence, ', '.join(failed) or '-'))
    return out


def items(nl, placement, verbose=True):
    """KiCad-9-dialect via/segment nodes."""
    code = nl.net_code(NET)
    out = []
    if code is None:
        return out
    for ref, num, vx, vy, side, stub in plan(nl, placement, verbose):
        key = '%s.%s' % (ref, num)
        out.append(S('via', S('at', n6(vx), n6(vy)), S('size', n6(VIA_SIZE)), S('drill', n6(VIA_DRILL)),
                     S('layers', 'F.Cu', 'B.Cu'), S('net', code), S('uuid', uid('stitch', key, 'via'))))
        if stub:
            layer = 'B.Cu' if side == 'B' else 'F.Cu'
            out.append(S('segment', S('start', n6(stub[0]), n6(stub[1])), S('end', n6(vx), n6(vy)),
                         S('width', n6(STUB_WIDTH)), S('layer', layer), S('net', code),
                         S('uuid', uid('stitch', key, 'stub'))))
    return out


if __name__ == '__main__':
    import netlist as N
    import placement_io
    nl = N.export()
    for row in plan(nl, placement_io.read()):
        print(row)
