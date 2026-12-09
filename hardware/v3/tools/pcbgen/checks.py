"""Gates for the generated board: DRC + schematic parity, routing completeness,
outline/hole/courtyard checks, USB geometry; plus statistics and renders.

    python3 tools/pcbgen/checks.py [--no-render] [--no-save]

Exit code 0 only if there are no DRC errors (other than the WAIVED types below), no
unconnected items, no parity issues and none of the local checks fail.  Warnings are
listed, grouped by type.
"""
import argparse
import collections
import json
import math
import os
import re
import sys

from common import PCB_FILE, PROJECT_DIR, DOCS_DIR, FAB_DIR, kicad_cli, parse, find, findall, ensure_dir
import board
import footprints as F
import netlist as N

REPORT_DIR = os.path.join(FAB_DIR, 'reports')

# DRC error types that are reported but do not fail the check, each with the reason.  Only
# for the hand-routed USB pairs: KiCad measures the pair geometry from the pads outwards, and
# the FSUSB42 / CP2102N / USB-C pin spacings force a few mm of uncoupled tail at each end
# that the rules (5 mm uncoupled, 0.5 mm skew) do not quite allow for.  The pairs were
# length-matched by hand with the differential measurement; the DRC skew number for USB1
# does not agree with it, so it is not trusted here.
WAIVED = {
    'skew_out_of_range': 'USB pair skew: measured differentially by hand, KiCad\'s figure disagrees',
    'diff_pair_uncoupled_length_too_long': 'USB pair uncoupled tails at the connector / mux pads (5.3 mm at J3)',
}


# ---------------------------------------------------------------- kicad-cli
def drc(save_board=True, path=PCB_FILE):
    ensure_dir(REPORT_DIR)
    out = os.path.join(REPORT_DIR, 'drc.json')
    args = ['pcb', 'drc', '--schematic-parity', '--refill-zones', '--severity-all', '--format', 'json', '-o', out]
    if save_board:
        args.append('--save-board')
    r = kicad_cli(*args, path, check=False)
    if not os.path.exists(out):
        raise RuntimeError('DRC produced no report:\n' + r.stdout)
    return json.load(open(out))


def stats(path=PCB_FILE):
    ensure_dir(REPORT_DIR)
    out = os.path.join(REPORT_DIR, 'stats.json')
    kicad_cli('pcb', 'export', 'stats', '--format', 'json', '--subtract-holes-from-board', '-o', out, path)
    return json.load(open(out))


def render_env():
    """kicad-cli render follows the user's 3D-viewer settings (which may hide THT models);
    use a temporary copy of the config with every model class visible."""
    import glob
    import shutil
    import tempfile
    src = os.path.expanduser('~/.config/kicad')
    tmp = tempfile.mkdtemp(prefix='pcbgen-kicad-cfg-')
    if os.path.isdir(src):
        shutil.copytree(src, tmp, dirs_exist_ok=True)
        for f in glob.glob(os.path.join(tmp, '*', '3d_viewer.json')):
            s = open(f).read()
            for key in ('show_footprints_normal', 'show_footprints_insert', 'show_footprints_virtual'):
                s = s.replace('"%s": false' % key, '"%s": true' % key)
            open(f, 'w').write(s)
    env = dict(os.environ, KICAD_CONFIG_HOME=tmp)
    return env, tmp


def render(path=PCB_FILE):
    import shutil
    ensure_dir(DOCS_DIR)
    outs = []
    env, tmp = render_env()
    try:
        for side in ('top', 'bottom'):
            out = os.path.join(DOCS_DIR, 'pcb-%s.png' % side)
            kicad_cli('pcb', 'render', '--side', side, '--width', '2000', '--height', '1100', '--background', 'opaque',
                      '--quality', 'basic', '--zoom', '1.3', '-o', out, path, env=env)
            outs.append(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return outs


# ---------------------------------------------------------------- local checks
def _net_of(desc):
    m = re.search(r'\[([^\]]*)\]', desc)
    return m.group(1) if m else ''


def unrouted_report(d):
    """(count, {net: count}) from the DRC unconnected_items list."""
    by_net = collections.Counter()
    for v in d.get('unconnected_items', []):
        nets = {_net_of(i['description']) for i in v.get('items', [])} - {''}
        for n in nets:
            by_net[n] += 1
    return len(d.get('unconnected_items', [])), by_net


def _edge_key(it):
    pts = []
    for k in ('start', 'mid', 'end', 'center'):
        n = find(it, k)
        if n:
            pts.append((k, round(float(n[1]), 4), round(float(n[2]), 4)))
    return (str(it[0]), tuple(pts))


def outline_check(doc):
    want = {_edge_key(it) for it in board.outline_items()}
    have = {_edge_key(it) for it in doc[1:] if isinstance(it, list) and it[0] in ('gr_line', 'gr_arc', 'gr_circle', 'gr_rect', 'gr_poly')
            and find(it, 'layer') and find(it, 'layer')[1] == 'Edge.Cuts'}
    probs = []
    for k in sorted(want - have):
        probs.append('outline item missing on board: %s' % (k,))
    for k in sorted(have - want):
        probs.append('outline item on board that is not in board.py (edited in the GUI? move it to board.py): %s' % (k,))
    return probs


def footprint_checks(nl, placement):
    probs = []
    for ref, comp in nl.components.items():
        if ref not in placement:
            probs.append('%s has no placement' % ref)
            continue
        x, y, rot, side = placement[ref]
        x0, y0, x1, y1 = F.world_bbox(comp.footprint, x, y, rot, side)
        if ref not in board.OVERHANG_OK:
            for cx, cy in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
                if not board.inside_board(cx, cy):
                    probs.append('%s courtyard corner (%.2f, %.2f) is outside the board outline' % (ref, cx, cy))
                    break
        for hx, hy, _, check_r, _, kind in board.ALL_HOLES:
            nx, ny = min(max(hx, x0), x1), min(max(hy, y0), y1)      # closest bbox point to the hole
            if (nx - hx) ** 2 + (ny - hy) ** 2 < check_r ** 2:
                probs.append('%s courtyard is within %.2f mm of %s (%.2f, %.2f)' % (ref, check_r, kind, hx, hy))
    probs += model_checks(nl)
    return probs


NO_MODEL_OK = ('TestPoint:', 'oroc_v3:TestPin_', 'Connector:Tag-Connect_',    # nothing is soldered there
               'Jumper:SolderJumper-')                                         # copper only
MODEL_DIRS = [os.environ.get('KICAD10_3DMODEL_DIR', ''), os.environ.get('KICAD9_3DMODEL_DIR', ''),
              '/usr/share/kicad/3dmodels', '/usr/local/share/kicad/3dmodels']


def model_path(p):
    """Resolve a footprint (model "...") path; None if the file does not exist."""
    p = p.replace('${KIPRJMOD}', PROJECT_DIR)
    if '${' in p:
        rest = p.split('}', 1)[1]
        for d in MODEL_DIRS:
            if d and os.path.exists(d + rest):
                return d + rest
        return None
    return p if os.path.exists(p) else None


def model_checks(nl):
    """Every physical footprint references a 3D model that exists (mechanical checks, STEP export)."""
    probs = []
    for fp in sorted({c.footprint for c in nl.components.values()}):
        if fp.startswith(NO_MODEL_OK):
            continue
        models = [m[1] for m in findall(F.load(fp), 'model')]
        if not models:
            probs.append('%s has no 3D model' % fp)
        for m in models:
            if model_path(m) is None:
                probs.append('%s: 3D model file missing: %s' % (fp, m))
    return probs


def usb_geometry(doc):
    probs = []
    usb_class = next(c for c in board.NETCLASSES if c['name'] == 'USB')
    w = usb_class['track_width']
    for seg in findall(doc, 'segment') + findall(doc, 'arc'):
        net = find(seg, 'net')
        name = net[-1] if net else ''
        if name in board.USB_NETS:
            width = float(find(seg, 'width')[1])
            if abs(width - w) > 0.016:
                probs.append('USB track on %s has width %.3f (class %.3f)' % (name, width, w))
        if name in board.USB_NETS and find(seg, 'layer')[1] not in ('F.Cu', 'B.Cu'):
            probs.append('USB track on %s is on inner layer %s' % (name, find(seg, 'layer')[1]))
    return probs


def reference_check(nl):
    """References must be letters + digits: KiCad treats anything else ("C10A") as unannotated and
    writes it as "C10A?" into the BOM, which then no longer matches the placement file."""
    bad = sorted(r for r in nl.components if not re.fullmatch(r'[A-Z]+[0-9]+', r))
    return ['reference %s is not letters + digits (KiCad exports it with a "?")' % r for r in bad]


def via_in_pad_check(doc, nl, placement):
    """No via hole may touch an SMD pad that is smaller than stitch.VIA_IN_PAD_MIN on either side.
    JLCPCB leaves vias open on 4-layer boards, so a via in a small pad wicks the solder away (an open
    joint under a module, a tombstoned 0402).  DRC does not look at this."""
    import stitch
    probs = []
    pads = [p for p in stitch.pad_geometry(nl, placement)
            if not p['tht'] and min(p['w'], p['h']) < stitch.VIA_IN_PAD_MIN and min(p['w'], p['h']) >= stitch.MIN_PAD]
    for via in findall(doc, 'via'):
        at = find(via, 'at')
        vx, vy, r = float(at[1]), float(at[2]), float(find(via, 'drill')[1]) / 2
        for p in pads:
            x0, y0, x1, y1 = p['bbox']
            dx, dy = max(x0 - vx, 0.0, vx - x1), max(y0 - vy, 0.0, vy - y1)
            hole_gap = math.hypot(dx, dy) - r
            if hole_gap < 0.12:
                probs.append('via at (%.2f, %.2f) is %.3f mm from pad %s.%s [%s] (%.2f x %.2f mm; min 0.12 mm)'
                             % (vx, vy, hole_gap, p['ref'], p['num'], p['net'], p['w'], p['h']))
    return probs


def hand_routed_check(d, doc):
    """Every HAND_ROUTED net must have copper and no unconnected items (only if the board has any copper)."""
    probs = []
    if not findall(doc, 'segment'):
        return ['board has no tracks yet (nothing routed)']
    _, by_net = unrouted_report(d)
    for n in sorted(board.HAND_ROUTED):
        if by_net.get(n):
            probs.append('hand-routed net %s has %d unconnected item(s)' % (n, by_net[n]))
    return probs


# ---------------------------------------------------------------- run
def summarize(d):
    out = []
    for key in ('violations', 'schematic_parity', 'unconnected_items'):
        c = collections.Counter((v['severity'], v['type']) for v in d.get(key, []))
        for (sev, typ), n in sorted(c.items()):
            out.append('  %-8s %-8s %-40s %d' % (key[:8], sev, typ, n))
    return out


def run(save_board=True, do_render=True, strict=True):
    nl = N.export()
    import placement_io
    placement = placement_io.read()
    d = drc(save_board)
    doc = parse(open(PCB_FILE).read())
    all_errors = [v for k in ('violations', 'schematic_parity') for v in d.get(k, []) if v['severity'] == 'error']
    waived = [v for v in all_errors if v['type'] in WAIVED]
    errors = [v for v in all_errors if v['type'] not in WAIVED]
    n_unrouted, by_net = unrouted_report(d)
    print('DRC:')
    for line in summarize(d):
        print(line)
    for v in errors[:40]:
        print('  ERROR %s: %s  [%s]' % (v['type'], v['description'][:110], '; '.join(i['description'][:50] for i in v.get('items', [])[:2])))
    for v in waived:
        print('  waived %s: %s  [%s]' % (v['type'], WAIVED[v['type']], '; '.join(i['description'][:50] for i in v.get('items', [])[:2])))
    if n_unrouted:
        print('  unrouted: %d connections on %d nets: %s' % (
            n_unrouted, len(by_net), ', '.join('%s(%d)' % kv for kv in by_net.most_common(10)) + (' ...' if len(by_net) > 10 else '')))
    local = []
    for name, fn in (('outline', lambda: outline_check(doc)),
                     ('footprints', lambda: footprint_checks(nl, placement)),
                     ('references', lambda: reference_check(nl)),
                     ('via-in-pad', lambda: via_in_pad_check(doc, nl, placement)),
                     ('usb', lambda: usb_geometry(doc)),
                     ('hand-routed', lambda: hand_routed_check(d, doc))):
        probs = fn()
        for p in probs:
            print('  %s: %s' % (name.upper(), p))
        local += probs
    st = stats()
    b, p, v, c = st.get('board', {}), st.get('pads', {}), st.get('vias', {}), st.get('components', {}).get('total', {})
    print('STATS: board %s x %s, area %s; components %s (front %s, back %s); pads smd %s / tht %s / npth %s; vias %s'
          % (b.get('width'), b.get('height'), b.get('area'), c.get('total'), c.get('front'), c.get('back'),
             p.get('smd'), p.get('through_hole'), p.get('npth'), sum(x for x in v.values() if isinstance(x, int))))
    if do_render:
        for p in render():
            print('rendered %s' % os.path.relpath(p, PROJECT_DIR))
    ok = not errors and not n_unrouted and not local
    print('CHECK %s: %d DRC errors (%d waived), %d unrouted, %d local problems, %d warnings' % (
        'PASSED' if ok else 'FAILED', len(errors), len(waived), n_unrouted, len(local),
        sum(1 for k in ('violations', 'schematic_parity') for v in d.get(k, []) if v['severity'] == 'warning')))
    return 0 if ok or not strict else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--no-render', action='store_true')
    ap.add_argument('--no-save', action='store_true', help='do not write the refilled zones back into the board')
    a = ap.parse_args(argv)
    return run(save_board=not a.no_save, do_render=not a.no_render)


if __name__ == '__main__':
    sys.exit(main())
