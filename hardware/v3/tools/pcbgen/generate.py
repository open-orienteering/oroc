"""Generate oroc_v3.kicad_pcb (+ .kicad_pro net settings, .kicad_dru) from code.

    python3 tools/pcbgen/generate.py            # write the board
    python3 tools/pcbgen/generate.py --route    # ... and autoroute the nets that are not hand-routed
    python3 tools/pcbgen/generate.py --route --check          # ... full board (cached autoroute), DRC/parity/outline gates, stats, renders
    python3 tools/pcbgen/generate.py --route --check --fab    # ... and write JLCPCB gerbers/drill/CPL/BOM to fab/ (--fab refuses without --route)

Inputs: the schematic (netlist via kicad-cli), placement.py, labels.py, pad_options.py,
board.py and routes/locked.kicad_tracks (all but board.py are read back from the GUI).
Generated copper: wide battery copper (power_copper.py), GND stitching vias (stitch.py) and
the autorouter output (routes/auto.kicad_tracks).
"""
import argparse
import json
import os
import sys

from common import (PCB_FILE, PRO_FILE, DRU_FILE, LOCKED_FILE, PROJECT_DIR, Sym, S, parse, dump, find, findall,
                    n6, uid, kicad_cli)
import board
import footprints as F
import netlist as N
import placement_io

PCB_VERSION = 20241229          # KiCad 9 dialect; kicad-cli pcb upgrade rewrites it natively


# ---------------------------------------------------------------- pieces
def zone_node(code, name, layers, priority, zname, idx):
    x0, y0, x1, y1 = board.BBOX
    node = S('zone', S('net', code), S('net_name', name))
    if len(layers) == 1:
        node.append(S('layer', layers[0]))
    else:
        node.append(S('layers', *layers))
    node += [S('uuid', uid('zone', zname, idx)), S('name', zname), S('hatch', Sym('edge'), 0.5),
             S('priority', priority),
             S('connect_pads', S('clearance', board.ZONE_CLEARANCE)),
             S('min_thickness', board.ZONE_MIN_THICKNESS), S('filled_areas_thickness', False),
             S('fill', True, S('thermal_gap', board.ZONE_THERMAL_GAP), S('thermal_bridge_width', board.ZONE_THERMAL_BRIDGE)),
             S('polygon', S('pts', S('xy', x0, y0), S('xy', x1, y0), S('xy', x1, y1), S('xy', x0, y1)))]
    return node


def rule_area_node(name, layers, rect, disallow, idx):
    x0, y0, x1, y1 = rect
    node = S('zone', S('net', 0), S('net_name', ''))
    if len(layers) == 1:
        node.append(S('layer', layers[0]))
    else:
        node.append(S('layers', *layers))
    node += [S('uuid', uid('rule_area', name, idx)), S('name', name), S('hatch', Sym('edge'), 0.5),
             S('connect_pads', S('clearance', 0)), S('min_thickness', 0.25), S('filled_areas_thickness', False),
             S('keepout', *[S(k, Sym('not_allowed' if k in disallow else 'allowed'))
                            for k in ('tracks', 'vias', 'pads', 'copperpour', 'footprints')]),
             S('fill', S('thermal_gap', 0.5), S('thermal_bridge_width', 0.5)),
             S('polygon', S('pts', S('xy', x0, y0), S('xy', x1, y0), S('xy', x1, y1), S('xy', x0, y1)))]
    return node


def text_node(text, x, y, rot, layer, idx):
    eff = S('effects', S('font', S('size', 1, 1), S('thickness', 0.1)), S('justify', Sym('left'), Sym('bottom')))
    if layer.startswith('B.'):
        find(eff, 'justify').append(Sym('mirror'))
    return S('gr_text', text, S('at', x, y, rot), S('layer', layer), S('uuid', uid('text', idx)), eff)


def load_locked(nl, path=LOCKED_FILE):
    """Hand-routed copper from routes/locked.kicad_tracks, nets re-resolved by name."""
    if not os.path.exists(path):
        return [], []
    doc = parse(open(path).read())
    items, dropped = [], []
    for it in doc[1:]:
        if not isinstance(it, list) or it[0] not in ('segment', 'arc', 'via', 'zone'):
            continue
        net = find(it, 'net')
        name = net[1] if net else ''
        if it[0] == 'zone':
            nn = find(it, 'net_name')
            name = nn[1] if nn else name
        code = nl.net_code(name) if name else 0
        if name and code is None:
            dropped.append((it[0], name))
            continue
        if net:
            net[1:] = [code]
            if it[0] == 'zone' and not find(it, 'net_name'):
                it.insert(it.index(net) + 1, S('net_name', name))
        items.append(it)
    return items, dropped


# ---------------------------------------------------------------- board
def build(nl, placement, verbose=True, auto_items=None):
    root = [Sym('kicad_pcb'), S('version', PCB_VERSION), S('generator', 'pcbnew'), S('generator_version', '9.0'),
            S('general', S('thickness', board.BOARD_THICKNESS), S('legacy_teardrops', False)),
            S('paper', board.PAPER)]
    root.append(parse(board.LAYERS_SEXP))
    setup = [Sym('setup'), parse(board.STACKUP_SEXP)]
    setup += parse('(x' + board.SETUP_TAIL_SEXP + ')')[1:]
    root.append(setup)
    root.append(S('net', 0, ''))
    for code, name in nl.nets:
        root.append(S('net', code, name))
    # footprints
    import labels_io
    import pad_options_io
    labels = labels_io.read()
    pad_options = pad_options_io.read()
    missing = [r for r in nl.components if r not in placement]
    extra = [r for r in placement if r not in nl.components]
    if missing and verbose:
        print('WARNING: no placement for %s (placed at board origin)' % ', '.join(missing))
    if extra and verbose:
        print('WARNING: placement.py has parts that are not in the schematic: %s' % ', '.join(extra))
    for ref in sorted(nl.components, key=lambda r: (r.rstrip('0123456789'), int(''.join(c for c in r if c.isdigit()) or 0))):
        comp = nl.components[ref]
        x, y, rot, side = placement.get(ref, (board.BBOX[0], board.BBOX[1], 0, 'F'))
        extra_fields = {k: v for k, v in comp.fields.items() if k not in ('Footprint', 'Datasheet', 'Description')}
        root.append(F.instance(comp, x, y, rot, side, nl, extra_fields, labels.get(ref), pad_options.get(ref)))
    # outline, holes, silk
    root += board.outline_items()
    for i, (text, x, y, rot, layer) in enumerate(board.SILK_TEXTS):
        root.append(text_node(text, x, y, rot, layer, i))
    # hand-routed copper
    locked, dropped = load_locked(nl)
    for kind, name in dropped:
        print('WARNING: dropping locked %s on unknown net %r' % (kind, name))
    root += [it for it in locked if it[0] != 'zone']
    # generated copper (the autorouter sees it as fixed): wide battery copper, GND stitching vias
    import power_copper
    import stitch
    root += power_copper.items(nl, placement, verbose=verbose)
    root += stitch.items(nl, placement, verbose=verbose)
    root += list(auto_items or [])
    # zones
    gnd = nl.net_code('GND')
    for i, (net, layers, prio, zname) in enumerate(board.ZONES):
        code = nl.net_code(net)
        if code is None:
            print('WARNING: zone net %r not in netlist' % net)
            continue
        root.append(zone_node(code, net, layers, prio, zname, i))
    root += [it for it in locked if it[0] == 'zone']
    for i, (name, layers, rect, disallow) in enumerate(board.RULE_AREAS):
        root.append(rule_area_node(name, layers, rect, disallow, i))
    root.append(S('embedded_fonts', False))
    return root, len(locked), len(auto_items or [])


def write_pro():
    pro = json.load(open(PRO_FILE))
    ds = pro.setdefault('board', {}).setdefault('design_settings', {})
    ds['rules'] = board.DESIGN_RULES
    ds['track_widths'] = board.TRACK_WIDTHS
    ds['via_dimensions'] = board.VIA_DIMENSIONS
    ds['diff_pair_dimensions'] = board.DIFF_PAIR_DIMENSIONS
    ns = pro.setdefault('net_settings', {})
    ns['classes'] = board.NETCLASSES
    ns['netclass_patterns'] = board.NETCLASS_PATTERNS
    ns.setdefault('meta', {'version': 5})
    ns.setdefault('net_colors', None)
    ns.setdefault('netclass_assignments', None)
    text = json.dumps(pro, indent=2, ensure_ascii=False) + '\n'
    if open(PRO_FILE).read() != text:
        open(PRO_FILE, 'w').write(text)


def write_dru():
    if not os.path.exists(DRU_FILE) or open(DRU_FILE).read() != board.DRU_TEXT:
        open(DRU_FILE, 'w').write(board.DRU_TEXT)


def write_board(upgrade=True, auto_items=None):
    nl = N.export()
    placement = placement_io.read()
    root, n_locked, n_auto = build(nl, placement, auto_items=auto_items)
    open(PCB_FILE, 'w').write(dump(root))
    if upgrade:
        kicad_cli('pcb', 'upgrade', '--force', PCB_FILE)
    write_pro()
    write_dru()
    with open(PCB_FILE) as f:
        head = ''.join(next(f) for _ in range(4)).replace('\n', ' ').replace('\t', '')
    print('wrote %s: %d footprints, %d nets, %d locked items, %d autorouted items  [%s]' % (
        os.path.relpath(PCB_FILE, PROJECT_DIR), len(nl.components), len(nl.nets), n_locked, n_auto, head.strip()))
    return nl


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--route', action='store_true', help='autoroute the nets that are not hand-routed (Freerouting)')
    ap.add_argument('--reroute', action='store_true', help='ignore the cached routes/auto.ses')
    ap.add_argument('--passes', type=int, default=40, help='Freerouting max passes')
    ap.add_argument('--route-all', action='store_true', help='with --route: also autoroute the HAND_ROUTED nets (draft board)')
    ap.add_argument('--check', action='store_true', help='run DRC / parity / outline gates, stats and renders')
    ap.add_argument('--fab', action='store_true', help='write JLCPCB gerbers/drill/CPL/BOM to fab/ (after the checks)')
    ap.add_argument('--no-upgrade', action='store_true', help='keep the KiCad 9 dialect (skip kicad-cli pcb upgrade)')
    a = ap.parse_args(argv)
    if a.fab and not a.route:
        # Without --route the board is written with the hand-routed copper only; fab files made from it
        # would be an unrouted board that looks complete.  (--route re-uses the cached routes.)
        ap.error('--fab needs --route: python3 tools/pcbgen/generate.py --route --check --fab')
    write_board(upgrade=not a.no_upgrade)
    if not a.route:
        print('NOTE: board written WITHOUT the autorouted copper (hand-routed tracks only); add --route for the full board')
    if a.route:
        import autoroute
        autoroute.run(reroute=a.reroute, passes=a.passes, route_all=a.route_all)
    rc = 0
    if a.check:
        import checks
        rc = checks.run()
    if a.fab:
        import fab
        if rc:
            print('fab: NOTE the checks did not pass; these outputs are for review only')
        rc = fab.run() or rc
    return rc


if __name__ == '__main__':
    sys.exit(main())
