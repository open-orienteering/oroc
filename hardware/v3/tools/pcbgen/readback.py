"""Read the KiCad GUI's edits back into code.

    python3 tools/pcbgen/readback.py [--dry-run] [--pcb FILE]

* footprint positions/rotations/sides -> placement.py (moved parts are reported)
* Reference and Value positions (the silkscreen designators) -> labels.py
* per-pad GUI settings (teardrops, clearance/zone-connection overrides) -> pad_options.py
* copper that is `(locked yes)` or belongs to a HAND_ROUTED net (segments, arcs,
  vias) and any zone that generate.py did not create -> routes/locked.kicad_tracks
  (teardrop zones are not kept: KiCad rebuilds them on refill from pad_options.py)
* copper that will be discarded on the next generate (unlocked, not hand-routed,
  i.e. autorouter output or stray tracks) is reported.

Refuses to run if the footprints on the board do not match the schematic (run
generate.py first, so the board and the netlist agree).
"""
import argparse
import os
import sys

from common import PCB_FILE, LOCKED_FILE, ROUTES_DIR, PROJECT_DIR, AUTO_SES, parse, dump, find, findall, uid, ensure_dir
import board
import netlist as N
import placement_io
import labels_io
import pad_options_io

COPPER = ('segment', 'arc', 'via')


def footprint_ref(fp):
    for p in findall(fp, 'property'):
        if p[1] == 'Reference':
            return p[2]
    return None


def item_net(it):
    net = find(it, 'net')
    if not net or len(net) < 2:
        return ''
    if isinstance(net[1], str) and not net[1].replace('.', '').isdigit():
        return net[1]
    if len(net) > 2:
        return net[2]
    nn = find(it, 'net_name')
    return nn[1] if nn else ''


def item_desc(it):
    """one-line description of a copper item: kind, net, layer, position."""
    layer = find(it, 'layer') or find(it, 'layers')
    pos = find(it, 'at') or find(it, 'start')
    end = find(it, 'end')
    where = '(%s, %s)' % (pos[1], pos[2]) if pos else ''
    if end:
        where += ' -> (%s, %s)' % (end[1], end[2])
    return '%-7s %-12s %-8s %s' % (it[0], item_net(it) or '<no net>', ' '.join(layer[1:]) if layer else '', where)


def is_locked(it):
    lk = find(it, 'locked')
    return bool(lk) and lk[1] == 'yes'


def generated_zone_uuids():
    return ({uid('zone', zname, i) for i, (_, _, _, zname) in enumerate(board.ZONES)}
            | {uid('rule_area', name, i) for i, (name, _, _, _) in enumerate(board.RULE_AREAS)})


def generated_uuids(nl, placement):
    """uuids of the copper generate.py creates itself (battery copper, stitch vias, autorouter output)."""
    import power_copper
    import stitch
    out = {find(it, 'uuid')[1] for it in power_copper.items(nl, placement, verbose=False)}
    out |= {find(it, 'uuid')[1] for it in stitch.items(nl, placement, verbose=False)}
    import autoroute
    out |= {find(it, 'uuid')[1] for it in autoroute.all_items(nl)}
    return out


def is_teardrop(zone):
    attr = find(zone, 'attr')
    return bool(attr) and bool(find(attr, 'teardrop'))


def strip_fill(zone):
    return [x for x in zone if not (isinstance(x, list) and x and x[0] in ('filled_polygon', 'filled_segments'))]


def read_board(path=PCB_FILE):
    doc = parse(open(path).read())
    placement = {}
    for fp in findall(doc, 'footprint'):
        ref = footprint_ref(fp)
        at = find(fp, 'at')
        rot = float(at[3]) if len(at) > 3 else 0.0
        side = 'B' if find(fp, 'layer')[1] == 'B.Cu' else 'F'
        placement[ref] = (float(at[1]), float(at[2]), rot, side)
    labels = footprint_labels(doc)
    gen_zones = generated_zone_uuids()
    keep, discard = [], []
    for it in doc[1:]:
        if not isinstance(it, list):
            continue
        if it[0] in COPPER:
            if is_locked(it) or item_net(it) in board.HAND_ROUTED:
                keep.append(it)
            else:
                discard.append(it)
        elif it[0] == 'zone':
            u = find(it, 'uuid')
            if is_teardrop(it):
                continue              # derived: KiCad rebuilds them on refill from the pad/via teardrop settings
            if not u or u[1] not in gen_zones:
                keep.append(strip_fill(it))
    return placement, keep, discard, labels


def footprint_labels(doc):
    """{ref: {Reference|Value: (x, y, rot)}} from the footprint-local property positions."""
    labels = {}
    for fp in findall(doc, 'footprint'):
        ref = footprint_ref(fp)
        if not ref:
            continue
        props = {}
        for p in findall(fp, 'property'):
            if p[1] not in ('Reference', 'Value'):
                continue
            at = find(p, 'at')
            if not at:
                continue
            rot = float(at[3]) if len(at) > 3 else 0.0
            hide = find(p, 'hide')
            hidden = p[1] == 'Reference' and hide is not None and (len(hide) < 2 or hide[1] == 'yes')
            props[p[1]] = (float(at[1]), float(at[2]), rot) + (('hide',) if hidden else ())
        if props:
            labels[ref] = props
    return labels


def pad_options(doc, nl):
    """{ref: {pad: [node, ...]}}: pad child nodes (teardrops, clearance, ...) set in the GUI
    that differ from the library footprint's pad.  Pads with the same number are matched in order."""
    import footprints as F
    out = {}
    for fp in findall(doc, 'footprint'):
        ref = footprint_ref(fp)
        comp = nl.components.get(ref)
        if not comp:
            continue
        lib_pads = {}
        for pad in findall(F.load(comp.footprint), 'pad'):
            lib_pads.setdefault(pad[1], []).append(pad)
        seen = {}
        for pad in findall(fp, 'pad'):
            num = pad[1]
            i = seen.get(num, 0)
            seen[num] = i + 1
            cands = lib_pads.get(num, [])
            lib = cands[i] if i < len(cands) else None
            nodes = []
            for child in pad:
                if isinstance(child, list) and child and child[0] in pad_options_io.HEADS:
                    if lib is None or find(lib, child[0]) != child:
                        nodes.append(child)
            if nodes:
                if num in out.get(ref, {}):
                    continue                              # duplicate pad numbers: keep the first
                out.setdefault(ref, {})[num] = nodes
    return out


def write_locked(items, path=LOCKED_FILE):
    ensure_dir(os.path.dirname(path))
    root = [parse('(kicad_tracks)')[0], parse('(version 1)')]
    root += sorted(items, key=dump)          # board order differs between KiCad saves and ours; keep the file stable
    text = dump(root)
    old = open(path).read() if os.path.exists(path) else None
    if text != old:
        open(path, 'w').write(text)
    return text != old


def run(pcb=PCB_FILE, dry_run=False):
    nl = N.export()
    placement, keep, discard, labels = read_board(pcb)
    on_board, in_sch = set(placement), set(nl.components)
    if on_board != in_sch:
        print('REFUSING: footprints on the board differ from the schematic.')
        for r in sorted(in_sch - on_board):
            print('  missing on board: %s' % r)
        for r in sorted(on_board - in_sch):
            print('  not in schematic: %s' % r)
        print('Run tools/pcbgen/generate.py first (it keeps placement.py and routes/locked.kicad_tracks).')
        return 2
    old = placement_io.read()
    moved = [(r, old.get(r), placement[r]) for r in placement if old.get(r) != placement[r]]
    for r, a, b in moved:
        print('moved %-5s %s -> %s' % (r, a, b))
    gen = generated_uuids(nl, placement)
    n_gen = sum(1 for it in discard + keep if (find(it, 'uuid') or [None, None])[1] in gen)
    discard = [it for it in discard if (find(it, 'uuid') or [None, None])[1] not in gen]
    keep = [it for it in keep if (find(it, 'uuid') or [None, None])[1] not in gen]     # battery copper is on HAND_ROUTED nets
    if n_gen:
        print('%d generated copper items (battery copper / GND stitching / autorouter output) are regenerated, not kept' % n_gen)
    by_net = {}
    for it in discard:
        by_net.setdefault(item_net(it), 0)
        by_net[item_net(it)] += 1
    if discard:
        print('%d unlocked copper items on %d nets are NOT kept (lock them or add their net to HAND_ROUTED): %s' % (
            len(discard), len(by_net), ', '.join('%s(%d)' % kv for kv in sorted(by_net.items())[:12]) + (' ...' if len(by_net) > 12 else '')))
        for it in discard[:10]:
            print('  %s' % item_desc(it))
        if len(discard) > 10:
            print('  ...')
    no_net = [it for it in keep if it[0] in COPPER and not item_net(it)]
    if no_net:
        print('WARNING: %d locked copper items have no net; the pours keep clearance around them, so they do not '
              'connect anything. In KiCad select them, press E and set the Net (e.g. GND):' % len(no_net))
        for it in no_net[:10]:
            print('  %s' % item_desc(it))
        if len(no_net) > 10:
            print('  ...')
    n_zone = sum(1 for it in keep if it[0] == 'zone')
    print('%d placements, %d hand-routed/locked copper items (%d zones)' % (len(placement), len(keep), n_zone))
    if dry_run:
        return 0
    changed = placement_io.write(placement)
    print('%s %s' % ('updated' if changed else 'unchanged', os.path.relpath(placement_io.PLACEMENT_FILE, PROJECT_DIR)))
    old_labels = labels_io.read()
    n_moved = sum(1 for r, props in labels.items() if old_labels.get(r) != props)
    changed = labels_io.write(labels)
    print('%s %s (%d footprints with a moved Reference or Value)' % (
        'updated' if changed else 'unchanged', os.path.relpath(labels_io.LABELS_FILE, PROJECT_DIR), n_moved))
    opts = pad_options(parse(open(pcb).read()), nl)
    n_pads = sum(len(p) for p in opts.values())
    changed = pad_options_io.write(opts)
    print('%s %s (%d pads with teardrops or other overrides)' % (
        'updated' if changed else 'unchanged', os.path.relpath(pad_options_io.PAD_OPTIONS_FILE, PROJECT_DIR), n_pads))
    changed = write_locked(keep)
    print('%s %s' % ('updated' if changed else 'unchanged', os.path.relpath(LOCKED_FILE, PROJECT_DIR)))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dry-run', action='store_true', help='report only')
    ap.add_argument('--pcb', default=PCB_FILE)
    a = ap.parse_args(argv)
    return run(a.pcb, a.dry_run)


if __name__ == '__main__':
    sys.exit(main())
