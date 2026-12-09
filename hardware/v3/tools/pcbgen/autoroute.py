"""Autoroute the nets that are not hand-routed, headlessly, with Freerouting.

Pipeline:  oroc_v3.kicad_pcb --pcbnew.ExportSpecctraDSN--> board.dsn
           --prepare (hand-routed nets get no pins, In1 becomes a plane, In2 costs extra)-->
           Freerouting (java -jar bin/freerouting-1.9.0.jar) --> routes/auto.ses
           --own SES applier--> segments/vias merged into the generated board.

The result lives in routes/auto.kicad_tracks together with a hash of its inputs
(placement, locked routes, board data, schematic); `generate.py --route` reuses it
until the inputs change, then re-routes only what the change broke (incremental),
and `--reroute` starts from scratch; builds are reproducible.

Freerouting 2.5's native CLI bundle crashes on this board (GraalVM serialization
of ComponentOutline), and its jar needs Java 25; 1.9.0 runs on the local Java 21
and supports everything we need.  Freerouting 1.9 needs a display (it opens its
window even in batch mode); without $DISPLAY we fall back to xvfb-run if present.
"""
import argparse
import hashlib
import os
import re
import shutil
import math
import subprocess
import sys

from common import (PCB_FILE, PROJECT_DIR, ROUTES_DIR, BIN_DIR, AUTO_SES, Sym, S, parse, dump, find, findall, n6, uid, ensure_dir)
import board
import netlist as N

FR_JAR = os.path.join(BIN_DIR, 'freerouting-1.9.0.jar')
FR_URL = 'https://github.com/freerouting/freerouting/releases/download/v1.9.0/freerouting-1.9.0.jar'
DSN_FILE = os.path.join(ROUTES_DIR, 'board.dsn')
CACHE_FILE = os.path.join(ROUTES_DIR, 'auto.kicad_tracks')   # the autorouted copper (what generate.py merges)
HASH_FILE = CACHE_FILE + '.inputs.sha256'
STAGE1_SES = AUTO_SES[:-4] + '.stage1.ses'   # board.PRIORITY_NETS[0], routed first; stage1b, 1c ... for the next groups
FIX_SES = AUTO_SES[:-4] + '.fix.ses'         # cleanup rounds' Freerouting output (intermediate; the cache holds the result)
MAX_FIX = 3                                   # cleanup rounds (auto.fix.ses, auto.fix2.ses, ...)
FIX_RADIUS = 1.0                              # mm around an open pad whose autorouted nets a cleanup round re-routes (x attempt)
FIX_PASSES = 25                               # Freerouting passes per cleanup round (small problems; keeps a round short)


def stage_ses(i):
    return STAGE1_SES if i == 0 else AUTO_SES[:-4] + '.stage1%s.ses' % 'abcdefghij'[i]


def fix_ses(i):
    return FIX_SES if i == 0 else AUTO_SES[:-4] + '.fix%d.ses' % (i + 1)


def priority_groups(hand):
    groups = board.PRIORITY_NETS
    if groups and isinstance(groups[0], str):
        groups = [groups]
    return [set(g) - hand for g in groups if set(g) - hand]
COPPER_LAYERS = ['F.Cu', 'In1.Cu', 'In2.Cu', 'B.Cu']
PLANE_LAYERS = ['In1.Cu']                    # solid GND reference for the top layer (USB, RF): no routing
# Freerouting layer rules: (preferred direction, trace cost along it, trace cost against it).
# F.Cu/B.Cu are the normal routing layers; In2.Cu is allowed but costs more, so it is only
# used where the outer layers are blocked (every In2 trace is a cut in the bottom-layer
# reference plane).  In1.Cu is listed inactive.
LAYER_RULES = {'F.Cu': ('horizontal', 1.0, 2.5),
               'In1.Cu': None,
               'In2.Cu': ('vertical', 2.0, 4.0),
               'B.Cu': ('vertical', 1.0, 2.5)}
VIA_COSTS = 50                               # Freerouting default; raise to get fewer vias / more In2 use


# ---------------------------------------------------------------- inputs hash
def inputs_hash(route_all=False):
    h = hashlib.sha256(b'route_all' if route_all else b'')
    import placement_io
    here = os.path.dirname(__file__)
    files = [placement_io.PLACEMENT_FILE, os.path.join(here, 'board.py'), os.path.join(here, 'stitch.py'),
             os.path.join(here, 'power_copper.py'),
             os.path.abspath(__file__),
             os.path.join(ROUTES_DIR, 'locked.kicad_tracks'),
             os.path.join(PROJECT_DIR, 'oroc_v3.kicad_sch'), os.path.join(PROJECT_DIR, 'power_usb.kicad_sch'),
             os.path.join(PROJECT_DIR, 'mcu_modem.kicad_sch')]
    for f in files:
        h.update(os.path.basename(f).encode())
        if os.path.exists(f):
            h.update(open(f, 'rb').read())
    return h.hexdigest()


def cache_valid(route_all=False):
    return (os.path.exists(CACHE_FILE) and os.path.exists(HASH_FILE)
            and open(HASH_FILE).read().strip() == inputs_hash(route_all))


# ---------------------------------------------------------------- DSN
def export_dsn(pcb=PCB_FILE, dsn=DSN_FILE):
    ensure_dir(os.path.dirname(dsn))
    code = ('import pcbnew, sys\n'
            'b = pcbnew.LoadBoard(sys.argv[1])\n'
            'sys.exit(0 if pcbnew.ExportSpecctraDSN(b, sys.argv[2]) else 1)\n')
    r = subprocess.run([sys.executable, '-c', code, pcb, dsn], capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(dsn):
        raise RuntimeError('Specctra DSN export failed (pcbnew python module needed):\n' + r.stdout + r.stderr)
    return dsn


EDGE_INSET_UM = 250          # router keeps this far from the outline (+ its own clearance) -> >= 0.3 mm copper-edge
HOLE_MARGIN_UM = 350         # extra keepout radius around the mounting holes
VIA_FATTEN_UM = 75           # via radius as seen by the router: 0.15 clearance + 0.3 -> 0.3 mm hole clearance in KiCad
                             # (Freerouting ignores Specctra (clearance N (type wire_via)) rules)
NPTH_KEEPOUT_SHRINK_UM = 150  # = the routed netclasses' clearance; see prepare_dsn (footprint NPTH keepouts)


def _inset_polygon(pts, d):
    """Offset a closed polygon inwards by d (bisector method; fine for small d)."""
    import math
    n = len(pts)
    if n > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
        n -= 1
    # orientation: positive area -> counter-clockwise in a y-up system
    area = sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n)) / 2
    sign = 1 if area > 0 else -1
    out = []
    for i in range(n):
        p0, p1, p2 = pts[i - 1], pts[i], pts[(i + 1) % n]
        def nrm(a, b):
            dx, dy = b[0] - a[0], b[1] - a[1]
            l = math.hypot(dx, dy) or 1.0
            return (-dy / l * sign, dx / l * sign)       # inward normal for the given orientation
        n1, n2 = nrm(p0, p1), nrm(p1, p2)
        bx, by = n1[0] + n2[0], n1[1] + n2[1]
        bl = math.hypot(bx, by)
        if bl < 1e-9:
            out.append((p1[0] + n1[0] * d, p1[1] + n1[1] * d))
            continue
        cos_half = bl / 2
        k = d / max(cos_half, 0.3)
        out.append((p1[0] + bx / bl * k, p1[1] + by / bl * k))
    out.append(out[0])
    return out


def _fmt(v):
    return ('%.1f' % v).rstrip('0').rstrip('.')


def autoroute_settings():
    """Freerouting's own (autoroute_settings ...) structure block: layer activity, preferred
    directions and trace costs from LAYER_RULES."""
    out = ['    (autoroute_settings\n',
           '      (fanout off)\n      (autoroute on)\n      (postroute on)\n      (vias on)\n',
           '      (via_costs %d)\n      (plane_via_costs 5)\n      (start_ripup_costs 100)\n      (start_pass_no 1)\n' % VIA_COSTS]
    for lyr in COPPER_LAYERS:
        rule = LAYER_RULES.get(lyr)
        if rule is None or lyr in PLANE_LAYERS:
            out.append('      (layer_rule %s (active off) (preferred_direction horizontal)\n'
                       '        (preferred_direction_trace_costs 1.0) (against_preferred_direction_trace_costs 2.5))\n' % lyr)
        else:
            out.append('      (layer_rule %s (active on) (preferred_direction %s)\n'
                       '        (preferred_direction_trace_costs %.1f) (against_preferred_direction_trace_costs %.1f))\n'
                       % (lyr, rule[0], rule[1], rule[2]))
    out.append('    )\n')
    return ''.join(out)


def prepare_dsn(dsn, hand_nets=board.HAND_ROUTED):
    """Make the exported DSN produce DRC-clean routes:
    * hand-routed nets and GND lose their pins (nothing to route; their copper stays as
      obstacles; GND is handled by the pours + stitch.py vias, exported as fixed wiring)
    * PLANE_LAYERS become power planes (no routing); the other layers get LAYER_RULES
      (In2.Cu active but expensive) through Freerouting's autoroute_settings block
    * the board boundary is inset and the mounting-hole keepouts enlarged so the KiCad
      copper-to-edge rule holds; vias are fattened so KiCad's hole clearance holds.
    """
    s = open(dsn).read()
    for net in sorted(set(hand_nets) | {'GND'}):
        q = re.escape(net)
        s = re.sub(r'\(net (?:"%s"|%s)\s*\(pins[^()]*\)\s*\)' % (q, q), '(net "%s" (pins))' % net, s)
    for lyr in PLANE_LAYERS:
        s = re.sub(r'\(layer %s\s*\(type signal\)' % re.escape(lyr), '(layer %s (type power)' % lyr, s)
    s = s.replace('    (boundary', autoroute_settings() + '    (boundary', 1)

    # existing copper (stitch vias, locked hand routes) is exported as (type route) -> rippable; pin it down
    s = re.sub(r'\(type route\)', '(type fix)', s)
    # (Freerouting imports DSN wiring as protected whatever the type says, so there is no
    # way to hand it rippable copper; cleanup rounds remove the copper instead.)

    def fatten(m):
        return re.sub(r'\(circle (\S+) (\d+)\)',
                      lambda c: '(circle %s %d)' % (c.group(1), int(c.group(2)) + 2 * VIA_FATTEN_UM), m.group(0))
    s = re.sub(r'\(padstack "Via\[[^"]*"(?:\s*\(shape \(circle \S+ \d+\)\))+', fatten, s)

    # KiCad exports footprint NPTH holes as keepout circles of hole + 2 x hole clearance, and
    # Freerouting then keeps its wire clearance away from the keepout as well: shrink them so
    # the router sees exactly KiCad's hole clearance (otherwise e.g. J4's pads are boxed in and
    # the maze search fails before it starts)
    s = re.sub(r'\(keepout "" \(circle (\S+\.Cu) ([\d.]+) ',
               lambda m: '(keepout "" (circle %s %s ' % (m.group(1), _fmt(max(float(m.group(2)) - 2 * NPTH_KEEPOUT_SHRINK_UM, 0))), s)

    def inset(m):
        nums = [float(v) for v in m.group(2).split()]
        pts = [(nums[i], nums[i + 1]) for i in range(0, len(nums), 2)]
        pts = _inset_polygon(pts, EDGE_INSET_UM)
        return m.group(1) + ' '.join('%s %s' % (_fmt(x), _fmt(y)) for x, y in pts) + ')'
    s = re.sub(r'(\(boundary\s*\(path pcb 0\s+)([-\d.\s]+)\)', inset, s, count=1)
    holes = ''.join('    (keepout "" (circle signal %d %s %s))\n' % (
        int(2 * (hr * 1000 + HOLE_MARGIN_UM)), _fmt(x * 1000), _fmt(-y * 1000))
        for x, y, hr, _, _, _ in board.ALL_HOLES)
    s = s.replace('    (via "Via[', holes + '    (via "Via[', 1)
    open(dsn, 'w').write(s)


# ---------------------------------------------------------------- Freerouting
def ensure_jar():
    if not os.path.exists(FR_JAR):
        ensure_dir(BIN_DIR)
        print('downloading %s' % FR_URL)
        subprocess.run(['curl', '-sL', '-o', FR_JAR, FR_URL], check=True)
    return FR_JAR


def run_freerouting(dsn, ses, passes=40, timeout=3600):
    java = shutil.which('java')
    if not java:
        raise RuntimeError('java not found; Freerouting needs a JRE (>= 17)')
    cmd = [java, '-jar', ensure_jar(), '-de', dsn, '-do', ses, '-mp', str(passes), '-dct', '0']
    if not os.environ.get('DISPLAY') and shutil.which('xvfb-run'):
        cmd = ['xvfb-run', '-a'] + cmd
    log = ses + '.log'
    with open(log, 'w') as f:
        r = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, timeout=timeout, cwd=os.path.dirname(ses))
    if r.returncode != 0 or not os.path.exists(ses):
        raise RuntimeError('Freerouting failed (see %s)' % log)
    return ses


# ---------------------------------------------------------------- SES applier
def _tokens(text):
    return re.findall(r'\(|\)|"[^"]*"|[^\s()"]+', text)


def _parse(tokens):
    """Minimal s-expression reader tolerant of Specctra quoting."""
    stack = [[]]
    for t in tokens:
        if t == '(':
            stack.append([])
        elif t == ')':
            node = stack.pop()
            stack[-1].append(node)
        else:
            stack[-1].append(t[1:-1] if t.startswith('"') and t.endswith('"') and len(t) >= 2 else t)
    return stack[0]


def parse_ses(path):
    """-> (resolution_per_um, padstacks{name: diameter_mm}, [(net, kind, data)])"""
    doc = _parse(_tokens(open(path).read()))
    session = doc[0]

    def child(node, key):
        return next((c for c in node if isinstance(c, list) and c and c[0] == key), None)

    routes = child(session, 'routes')
    res = child(routes, 'resolution')
    per_unit = float(res[2]) if res else 10.0       # units per um
    scale = 1.0 / per_unit / 1000.0                 # -> mm
    pads = {}
    lib = child(routes, 'library_out')
    for ps in (lib or [])[1:]:
        if isinstance(ps, list) and ps[0] == 'padstack':
            d = None
            for sh in ps[2:]:
                if isinstance(sh, list) and sh[0] == 'shape':
                    geo = sh[1]
                    if geo[0] == 'circle':
                        d = float(geo[2]) * scale
            pads[ps[1]] = d
    items = []
    net_out = child(routes, 'network_out')
    for net in (net_out or [])[1:]:
        if not (isinstance(net, list) and net[0] == 'net'):
            continue
        name = net[1]
        for it in net[2:]:
            if not isinstance(it, list):
                continue
            if it[0] == 'wire':
                path = child(it, 'path')
                typ = child(it, 'type')
                if typ and typ[1] in ('protect', 'fix'):
                    continue
                layer, width = path[1], float(path[2]) * scale
                nums = [float(v) for v in path[3:]]
                pts = [(nums[i] * scale, -nums[i + 1] * scale) for i in range(0, len(nums), 2)]
                items.append((name, 'wire', (layer, width, pts)))
            elif it[0] == 'via':
                name_ps, x, y = it[1], float(it[2]) * scale, -float(it[3]) * scale
                m = re.match(r'Via\[(\d+)-(\d+)\]_(\d+):(\d+)_um', name_ps)
                if m:
                    l0, l1 = COPPER_LAYERS[int(m.group(1))], COPPER_LAYERS[int(m.group(2))]
                    size, drill = int(m.group(3)) / 1000.0, int(m.group(4)) / 1000.0
                else:
                    l0, l1, size, drill = 'F.Cu', 'B.Cu', pads.get(name_ps) or 0.45, 0.3
                items.append((name, 'via', (x, y, size, drill, l0, l1)))
    return items


def ses_to_kicad(nl, ses=AUTO_SES, exclude=board.HAND_ROUTED):
    """KiCad-9-dialect segment/via nodes for the autorouted nets."""
    out = []
    counters = {}
    skipped = set()
    tag = 'auto'                                       # provisional; save_cache assigns the final uuids
    for name, kind, data in parse_ses(ses):
        if name in exclude:
            continue
        code = nl.net_code(name)
        if code is None:
            skipped.add(name)
            continue
        i = counters.get(name, 0)
        if kind == 'wire':
            layer, width, pts = data
            for a, b in zip(pts, pts[1:]):
                if a == b:
                    continue
                out.append(S('segment', S('start', n6(a[0]), n6(a[1])), S('end', n6(b[0]), n6(b[1])), S('width', n6(width)),
                             S('layer', layer), S('net', code), S('uuid', uid(tag, name, i))))
                i += 1
        else:
            x, y, size, drill, l0, l1 = data
            out.append(S('via', S('at', n6(x), n6(y)), S('size', n6(size)), S('drill', n6(drill)), S('layers', l0, l1),
                         S('net', code), S('uuid', uid(tag, name, i))))
            i += 1
        counters[name] = i
    if skipped:
        print('WARNING: autoroute result has nets unknown to the schematic (stale cache?): %s' % ', '.join(sorted(skipped)))
    return out


# ---------------------------------------------------------------- driver
def _freeroute(dsn, ses, passes):
    tmp = ses[:-4] + '.tmp.ses'              # Freerouting insists on the .ses extension
    run_freerouting(dsn, tmp, passes)
    os.replace(tmp, ses)
    if os.path.exists(tmp + '.log'):
        os.replace(tmp + '.log', ses + '.log')


def route(reroute=False, passes=40, route_all=False):
    """Make sure routes/auto.kicad_tracks (the autorouted copper) is up to date; return the
    KiCad items to merge into the board.
    route_all: also autoroute the HAND_ROUTED nets (draft boards; locked copper is kept).

    Full run (`--reroute`, or no cache yet): each group in board.PRIORITY_NETS is routed on
    the board with only the previous groups' copper (stage 1 = routes/auto.stage1.ses, then
    .stage1b.ses, ...), written into the board as fixed copper, and everything else is
    routed around them (routes/auto.ses).  Freerouting's rip-up loop gives up on a short
    net when its own earlier tracks box the pin in; routing it first sidesteps that.
    Incremental run (inputs changed, cache present): the cached copper is kept; only nets
    whose copper now collides with the new locked copper / moved footprints, or that are
    open, are re-routed -- Freerouting's result is chaotic in the sense that a tiny change
    anywhere reshuffles the whole board and lands different nets in trouble, and a full run
    takes minutes where the incremental one takes seconds.
    Both end with cleanup rounds for whatever is still open (see _cleanup)."""
    nl = N.export()
    hand = set() if route_all else board.HAND_ROUTED
    groups = priority_groups(hand)
    priority = set().union(*groups) if groups else set()
    all_nets = set(nl.net_names())
    if cache_valid(route_all) and not reroute:
        print('autoroute: using cached %s' % os.path.relpath(CACHE_FILE, PROJECT_DIR))
        return load_cache(nl, hand)
    import generate
    ensure_dir(ROUTES_DIR)
    if reroute or not os.path.exists(CACHE_FILE):
        items = []
        for i, group in enumerate(groups):
            generate.write_board(auto_items=items)                # previous groups' copper is fixed
            dsn = export_dsn()
            prepare_dsn(dsn, all_nets - group)                    # only this group's nets have pins
            print('autoroute: stage 1%s, %s (%d passes max) ...' % ('abcdefghij'[i] if i else '', ', '.join(sorted(group)), passes))
            _freeroute(dsn, stage_ses(i), passes)
            items += ses_to_kicad(nl, stage_ses(i), exclude=all_nets - group)
        for i in range(len(groups), 10):
            if os.path.exists(stage_ses(i)):
                os.remove(stage_ses(i))
        generate.write_board(auto_items=items)
        dsn = export_dsn()
        prepare_dsn(dsn, hand | priority)                         # stage copper is in the board: exported as fixed wiring
        print('autoroute: running Freerouting (%d passes max) ...' % passes)
        _freeroute(dsn, AUTO_SES, passes)
        items += ses_to_kicad(nl, exclude=hand | priority)
    else:
        items = load_cache(nl, hand)
        items = _prune_conflicts(nl, items, hand)
    items = _cleanup(nl, items, all_nets, hand, priority, passes)
    save_cache(nl, items)
    items = load_cache(nl, hand)                                  # the cache's uuids are the ones readback knows
    open(HASH_FILE, 'w').write(inputs_hash(route_all) + '\n')
    n_seg = sum(1 for it in items if it[0] == 'segment')
    print('autoroute: %d segments, %d vias on %d nets' % (n_seg, len(items) - n_seg, len({str(find(it, 'net')[1]) for it in items})))
    return items


# ---------------------------------------------------------------- cache (routes/auto.kicad_tracks)
def save_cache(nl, items):
    """Write the autorouted copper with net names and fresh deterministic uuids."""
    names = {str(nl.net_code(n)): n for n in nl.net_names()}
    out, counters = [], {}
    for it in items:
        net = names[str(find(it, 'net')[1])]
        i = counters.get(net, 0)
        counters[net] = i + 1
        node = [x for x in it if not (isinstance(x, list) and x[0] in ('net', 'uuid'))]
        node += [S('net', net), S('uuid', uid('auto', net, i))]
        out.append(node)
    open(CACHE_FILE, 'w').write(dump([Sym('kicad_tracks'), S('version', 1)] + out))


def load_cache(nl, hand=board.HAND_ROUTED):
    """The cached copper as KiCad-9-dialect nodes (net codes); items on nets the schematic
    no longer has, or that have since become hand-routed, are dropped."""
    if not os.path.exists(CACHE_FILE):
        return []
    out, skipped, now_hand = [], set(), set()
    for it in parse(open(CACHE_FILE).read()):
        if not (isinstance(it, list) and it[0] in ('segment', 'via')):
            continue
        name = str(find(it, 'net')[1])
        code = nl.net_code(name)
        if code is None:
            skipped.add(name)
            continue
        if name in hand:
            now_hand.add(name)
            continue
        out.append([x if not (isinstance(x, list) and x[0] == 'net') else S('net', code) for x in it])
    if skipped:
        print('autoroute: dropped cached copper on nets the schematic no longer has: %s' % ', '.join(sorted(skipped)))
    if now_hand:
        print('autoroute: dropped cached copper on nets that are now hand-routed: %s' % ', '.join(sorted(now_hand)))
    return out


def all_items(nl):
    """Everything the autorouter produced, for readback's generated-uuid set."""
    return load_cache(nl)


# ---------------------------------------------------------------- incremental + cleanup
def locked_nets():
    """Nets with copper in routes/locked.kicad_tracks (never ripped up)."""
    from common import LOCKED_FILE
    if not os.path.exists(LOCKED_FILE):
        return set()
    out = set()
    for it in parse(open(LOCKED_FILE).read()):
        if isinstance(it, list) and it[0] in ('segment', 'arc', 'via'):
            n = find(it, 'net')
            if n:
                out.add(str(n[1]))
    return out


def _dist(it, pts):
    """Distance (mm) from a KiCad segment/via node to the nearest of pts."""
    if it[0] == 'via':
        a = find(it, 'at')
        x, y = float(a[1]), float(a[2])
        return min(math.hypot(x - px, y - py) for px, py in pts)
    s, e = find(it, 'start'), find(it, 'end')
    ax, ay, bx, by = float(s[1]), float(s[2]), float(e[1]), float(e[2])
    best = float('inf')
    for px, py in pts:
        dx, dy = bx - ax, by - ay
        t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(px - (ax + t * dx), py - (ay + t * dy)))
    return best


CONFLICT_TYPES = {'clearance', 'shorting_items', 'tracks_crossing', 'hole_clearance', 'copper_edge_clearance',
                  'items_not_allowed', 'via_dangling', 'track_dangling'}


def _drc(hand):
    """DRC of the board on disk -> (open autorouted nets, [(x, y)] of the open pads, nets of
    autorouted copper in conflict).  Saves the board in KiCad's own order (see _cleanup)."""
    import checks
    d = checks.drc(save_board=True)
    _, by_net = checks.unrouted_report(d)
    pts = []
    for v in d.get('unconnected_items', []):
        its = [i for i in v.get('items', []) if checks._net_of(i['description']) not in hand]
        pads = [i for i in its if i['description'].startswith('Pad')]
        pts += [(i['pos']['x'], i['pos']['y']) for i in (pads or its)]
    bad = set()
    for v in d.get('violations', []):
        if v.get('type') in CONFLICT_TYPES and v.get('severity') == 'error':
            for i in v.get('items', []):
                if i['description'].startswith(('Track', 'Via')):
                    bad.add(checks._net_of(i['description']))
    return set(by_net) - set(hand), pts, bad - set(hand)


def _prune_conflicts(nl, items, hand):
    """Incremental run: drop the cached copper of nets that now collide with something
    (new locked copper, moved parts) or dangle; they are re-routed by the cleanup rounds."""
    import generate
    generate.write_board(auto_items=items)
    _, _, bad = _drc(hand)
    bad -= {'GND'}
    if bad:
        print('autoroute: incremental, re-routing %s' % ', '.join(sorted(bad)))
        names = {str(nl.net_code(n)): n for n in nl.net_names()}
        items = [it for it in items if names.get(str(find(it, 'net')[1])) not in bad]
    return items


def _cleanup(nl, items, all_nets, hand, priority, passes):
    """Cleanup rounds: Freerouting regularly leaves one to three connections open in the
    main run -- a pin its own earlier tracks boxed in, or a long net (VBUS) its rip-up loop
    abandoned although the finished board has room for it.  Each round takes the open
    connections from KiCad DRC, removes the autorouted copper of every net within
    FIX_RADIUS x attempt of the open pads (anything with locked copper, GND and the
    hand-routed nets is never touched; the priority-stage nets may be, an open pin is
    often boxed in by exactly those), and routes those nets plus the open
    ones with everything else fixed, in at most FIX_PASSES passes (routes/auto.fix.ses,
    .fix2.ses, ...).  A round is kept if it leaves fewer nets open than before (it may
    trade a connected neighbour for several open nets; the next round then takes care of
    that one), otherwise discarded; each attempt uses a wider radius; MAX_FIX attempts in
    total.  (Freerouting imports
    DSN wiring as protected whatever its type says, so "rip up the neighbours" is done here
    by leaving their copper out.)
    The DSN is exported from the board as KiCad saved it after a DRC: Freerouting is
    sensitive to item order, and the generated file's order made it give up on VBUS where
    the KiCad-normalised order (which also carries the GUI zones as planes) routes it in
    seconds."""
    import generate
    for i in range(MAX_FIX):
        for f in (fix_ses(i), fix_ses(i) + '.nets'):
            if os.path.exists(f):
                os.remove(f)
    names = {str(nl.net_code(n)): n for n in all_nets}        # item (net N) atoms are strings
    protected = hand | {'GND'} | locked_nets()               # priority nets may be re-routed here: they only needed a head start
    prev, prev_left = None, None
    for attempt in range(MAX_FIX):
        generate.write_board(auto_items=items)
        left, pts, _ = _drc(hand)
        if prev is not None and len(left) >= len(prev_left):    # last round made no progress: drop it
            print('autoroute: cleanup %d left %s open (was %d nets) -> discarded' % (
                attempt, ', '.join(sorted(left)), len(prev_left)))
            items, left = prev, prev_left
            generate.write_board(auto_items=items)
            _, pts, _ = _drc(hand)
        if not left:
            return items
        r = FIX_RADIUS * (attempt + 1)
        near = {names.get(str(find(it, 'net')[1])) for it in items if _dist(it, pts) <= r}
        round_nets = ((near - protected) | left) - {None}       # open nets always get pins (their locked copper stays fixed)
        kept = [it for it in items if names.get(str(find(it, 'net')[1])) not in round_nets]
        if len(kept) != len(items):
            generate.write_board(auto_items=kept)
            _drc(hand)                                          # normalise that board too
        dsn = export_dsn()
        prepare_dsn(dsn, all_nets - round_nets)
        print('autoroute: cleanup %d (r %.1f mm), %s open; re-routing %s (%d passes max) ...' % (
            attempt + 1, r, ', '.join(sorted(left)), ', '.join(sorted(round_nets)), min(passes, FIX_PASSES)))
        _freeroute(dsn, fix_ses(attempt), min(passes, FIX_PASSES))
        prev, prev_left = items, left
        items = kept + ses_to_kicad(nl, fix_ses(attempt), exclude=all_nets - round_nets)
    generate.write_board(auto_items=items)
    left, _, _ = _drc(hand)
    if prev is not None and len(left) >= len(prev_left):
        print('autoroute: cleanup %d left %s open (was %d nets) -> discarded' % (MAX_FIX, ', '.join(sorted(left)), len(prev_left)))
        items = prev
    elif prev is not None and left - prev_left:
        print('autoroute: cleanup %d opened %s (still open: %s)' % (MAX_FIX, ', '.join(sorted(left - prev_left)), ', '.join(sorted(left))))
    return items


def run(reroute=False, passes=40, route_all=False):
    import generate
    items = route(reroute, passes, route_all)
    generate.write_board(auto_items=items)
    return items


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--reroute', action='store_true', help='ignore the cached routes/auto.ses')
    ap.add_argument('--passes', type=int, default=40)
    ap.add_argument('--route-all', action='store_true', help='also autoroute the HAND_ROUTED nets (draft)')
    a = ap.parse_args(argv)
    run(a.reroute, a.passes, a.route_all)
    return 0


if __name__ == '__main__':
    sys.exit(main())
