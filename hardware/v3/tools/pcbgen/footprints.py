"""Footprint loading and instantiation on the board.

Footprints come from the project's `fp-lib-table` (oroc_v2.pretty) or the system
KiCad library.  `instance()` turns a library footprint plus a placement into the
s-expression that goes into the .kicad_pcb, with pad nets, schematic path and
Sheetname/Sheetfile so `kicad-cli pcb drc --schematic-parity` is clean.

Serialization rules (verified against pcbnew 10 as oracle):
  front:  child coordinates unchanged; pad angle = a + R; text angle = a + R
  back:   child y negated, F/B layers swapped, pad angle = R - a,
          text angle = 180 + R - a, texts get `(justify mirror)`
where a is the angle in the library and R the footprint rotation as stored in
`(at x y R)`.
"""
import copy
import math
import os
import re

from common import PROJECT_DIR, Sym, S, parse, find, findall, n6, uid

SYSTEM_FP_DIRS = [os.environ.get('KICAD10_FOOTPRINT_DIR', ''), os.environ.get('KICAD9_FOOTPRINT_DIR', ''),
                  '/usr/share/kicad/footprints']

_lib_table = None
_cache = {}


def _lib_dirs():
    global _lib_table
    if _lib_table is None:
        _lib_table = {}
        path = os.path.join(PROJECT_DIR, 'fp-lib-table')
        if os.path.exists(path):
            for name, uri in re.findall(r'\(name "?([^")]+)"?\)\s*\(type "?KiCad"?\)\s*\(uri "?([^")]+)"?\)', open(path).read()):
                _lib_table[name] = uri.replace('${KIPRJMOD}', PROJECT_DIR)
    return _lib_table


def resolve(lib_id):
    lib, name = lib_id.split(':', 1)
    dirs = [_lib_dirs()[lib]] if lib in _lib_dirs() else [os.path.join(d, lib + '.pretty') for d in SYSTEM_FP_DIRS if d]
    for d in dirs:
        p = os.path.join(d, name + '.kicad_mod')
        if os.path.exists(p):
            return p
    raise FileNotFoundError('footprint %s not found (looked in %s)' % (lib_id, dirs))


def load(lib_id):
    """Parsed library footprint (shared, do not mutate)."""
    if lib_id not in _cache:
        _cache[lib_id] = parse(open(resolve(lib_id)).read())
    return _cache[lib_id]


# ---------------------------------------------------------------- geometry
def rot_pt(x, y, deg):
    """Rotate a footprint-local point by the footprint rotation (KiCad y-down convention)."""
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return x * c + y * s, -x * s + y * c


def _flip_layer(name):
    if name.startswith('F.'):
        return 'B.' + name[2:]
    if name.startswith('B.'):
        return 'F.' + name[2:]
    return name


def _pts_of(node):
    """All (x, y) points that define the geometry of a graphic item (local coords)."""
    pts = []
    for key in ('start', 'end', 'mid', 'center'):
        n = find(node, key)
        if n:
            pts.append((float(n[1]), float(n[2])))
    p = find(node, 'pts')
    if p:
        for xy in p[1:]:
            if xy[0] == 'xy':
                pts.append((float(xy[1]), float(xy[2])))
            elif xy[0] == 'arc':
                pts += _pts_of(xy)
    return pts


def local_bbox(mod, layer_filter=None):
    """Axis-aligned bbox of graphics (+pads) in library coordinates."""
    xs, ys = [], []
    for it in mod:
        if not isinstance(it, list):
            continue
        head = it[0]
        if head in ('fp_line', 'fp_arc', 'fp_circle', 'fp_rect', 'fp_poly'):
            lyr = find(it, 'layer')
            if layer_filter and (not lyr or lyr[1] not in layer_filter):
                continue
            pts = _pts_of(it)
            w = 0.0
            st = find(it, 'stroke')
            if st and find(st, 'width'):
                w = float(find(st, 'width')[1]) / 2
            if head == 'fp_circle':
                (cx, cy), (ex, ey) = pts[0], pts[1]
                r = math.hypot(ex - cx, ey - cy) + w
                pts = [(cx - r, cy - r), (cx + r, cy + r)]
            elif head == 'fp_arc':
                # bbox of the arc's circle is a safe over-estimate only for full arcs; use points + radius chord
                pass
            for x, y in pts:
                xs += [x - w, x + w]
                ys += [y - w, y + w]
        elif head == 'pad' and not layer_filter:
            at = find(it, 'at')
            sz = find(it, 'size')
            x, y = float(at[1]), float(at[2])
            a = float(at[3]) if len(at) > 3 else 0.0
            sx, sy = float(sz[1]) / 2, float(sz[2]) / 2
            for dx, dy in ((-sx, -sy), (sx, -sy), (sx, sy), (-sx, sy)):
                px, py = rot_pt(dx, dy, a)
                xs.append(x + px)
                ys.append(y + py)
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def courtyard_bbox(lib_id):
    """Local courtyard bbox (F.CrtYd), falling back to the overall graphic+pad bbox + 0.25 mm."""
    mod = load(lib_id)
    bb = local_bbox(mod, layer_filter=('F.CrtYd', 'B.CrtYd'))
    if bb is None:
        bb = local_bbox(mod)
        bb = (bb[0] - 0.25, bb[1] - 0.25, bb[2] + 0.25, bb[3] + 0.25)
    return bb


def world_bbox(lib_id, x, y, rot, side='F'):
    """Axis-aligned world bbox of the courtyard for a placement."""
    x0, y0, x1, y1 = courtyard_bbox(lib_id)
    if side == 'B':
        y0, y1 = -y1, -y0
    pts = [rot_pt(px, py, rot) for px, py in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    xs = [x + px for px, _ in pts]
    ys = [y + py for _, py in pts]
    return min(xs), min(ys), max(xs), max(ys)


def pad_positions(lib_id, x, y, rot, side='F'):
    """{pad number: (world x, world y)} for a placement."""
    out = {}
    for pad in findall(load(lib_id), 'pad'):
        at = find(pad, 'at')
        px, py = float(at[1]), float(at[2])
        if side == 'B':
            py = -py
        wx, wy = rot_pt(px, py, rot)
        out.setdefault(pad[1], (x + wx, y + wy))
    return out


# ---------------------------------------------------------------- instantiation
_GEOM_KEYS = ('start', 'end', 'mid', 'center', 'xy', 'offset')
_TEXT_HEADS = ('fp_text', 'fp_text_box', 'property')
_ITEM_HEADS = ('fp_line', 'fp_arc', 'fp_circle', 'fp_rect', 'fp_poly', 'fp_text', 'fp_text_box', 'pad', 'zone',
               'group', 'dimension', 'image', 'table')


def _norm(a):
    a = a % 360.0
    return a


def _set_angle(at, angle):
    angle = _norm(angle)
    if angle == 0:
        del at[3:]
    else:
        if len(at) > 3:
            at[3] = n6(angle)
        else:
            at.append(n6(angle))


def _mirror_effects(node):
    eff = find(node, 'effects')
    if eff is None:
        return
    j = find(eff, 'justify')
    if j is None:
        eff.append(S('justify', Sym('mirror')))
    elif Sym('mirror') not in j:
        j.append(Sym('mirror'))


def _transform(node, head, rot, side):
    """In-place transform of one footprint child."""
    back = side == 'B'
    for it in node:
        if not isinstance(it, list) or not it:
            continue
        k = it[0]
        if k in _GEOM_KEYS and back and len(it) >= 3:
            it[2] = n6(-float(it[2]))
        elif k == 'at' and len(it) >= 3:
            a = float(it[3]) if len(it) > 3 else 0.0
            if back:
                it[2] = n6(-float(it[2]))
            if head == 'pad':
                _set_angle(it, (rot - a) if back else (a + rot))
            elif head in _TEXT_HEADS:
                _set_angle(it, (180 + rot - a) if back else (a + rot))
        elif k == 'layer' and back:
            it[1] = _flip_layer(it[1])
        elif k == 'layers' and back:
            for i in range(1, len(it)):
                it[i] = _flip_layer(it[i])
        elif k in ('pts', 'primitives', 'gr_poly', 'gr_line', 'gr_arc', 'gr_circle', 'gr_rect', 'arc', 'polygon', 'filled_polygon'):
            _transform(it, head if k != 'pts' else head, rot, side)
    if back and head in _TEXT_HEADS:
        _mirror_effects(node)


def _zone_to_world(zone, x, y, rot):
    """Footprint zones (keepouts) are stored in absolute board coordinates by KiCad."""
    for key in ('polygon', 'filled_polygon'):
        for poly in findall(zone, key):
            pts = find(poly, 'pts')
            if not pts:
                continue
            for xy in pts[1:]:
                if xy[0] == 'xy':
                    wx, wy = rot_pt(float(xy[1]), float(xy[2]), rot)
                    xy[1], xy[2] = n6(x + wx), n6(y + wy)


def _property(name, value, at, layer, hide, ref, idx, side, size=1.27):
    node = S('property', name, value, S('at', at[0], at[1], at[2]))
    if hide == 'unlocked':
        node.append(S('unlocked', True))
    node.append(S('layer', layer))
    if hide:
        node.append(S('hide', True))
    node.append(S('uuid', uid(ref, 'prop', name, idx)))
    node.append(S('effects', S('font', S('size', size, size), S('thickness', 0.15))))
    if side == 'B':
        _mirror_effects(node)
    return node


def _apply_label(prop, at):
    """Put a read-back (x, y, rot[, 'hide']) onto a property, replacing the library position.
    'hide' keeps the designator off the silkscreen where there is no room for it (it stays on F.Fab).
    """
    node = find(prop, 'at')
    node[1], node[2] = n6(at[0]), n6(at[1])
    _set_angle(node, at[2])
    if len(at) > 3 and at[3] == 'hide' and not find(prop, 'hide'):
        lay = find(prop, 'layer')
        prop.insert(prop.index(lay) + 1 if lay is not None else 3, S('hide', Sym('yes')))


def _apply_pad_options(pad, nodes):
    """replace/add GUI pad settings (teardrops, clearance, ...) keeping the uuid last"""
    for node in nodes:
        pad[:] = [c for c in pad if not (isinstance(c, list) and c and c[0] == node[0])]
        u = pad.pop(-1) if isinstance(pad[-1], list) and pad[-1][0] == 'uuid' else None
        pad.append(copy.deepcopy(node))
        if u is not None:
            pad.append(u)


def instance(comp, x, y, rot, side, netlist, extra_fields=None, labels=None, pad_options=None):
    """Board footprint node for component `comp` (netlist.Component) at a placement.
    labels: {Reference|Value: (x, y, rot)} from labels.py; pad_options: {pad: [nodes]} from pad_options.py."""
    lib_id = comp.footprint
    mod = copy.deepcopy(load(lib_id))
    ref = comp.ref
    back = side == 'B'
    out = [Sym('footprint'), lib_id]
    out.append(S('layer', 'B.Cu' if back else 'F.Cu'))
    out.append(S('uuid', uid(ref, 'footprint')))
    out.append(S('at', n6(x), n6(y), *([n6(rot)] if float(rot) != 0 else [])))
    props_done = set()
    pads_done = set()
    children = []
    attr = None
    model = None
    tail = []
    idx = 0
    for it in mod[2:]:
        if not isinstance(it, list):
            continue
        head = it[0]
        idx += 1
        if head in ('version', 'generator', 'generator_version', 'layer', 'uuid', 'at', 'path', 'sheetname', 'sheetfile'):
            continue
        if head in ('descr', 'tags'):
            out.append(it)
            continue
        if head == 'property':
            name = it[1]
            if name == 'Reference':
                it[2] = ref
            elif name == 'Value':
                it[2] = comp.value
            elif name == 'Datasheet':
                it[2] = comp.fields.get('Datasheet', '') or ''
            elif name == 'Description':
                it[2] = comp.fields.get('Description', '') or ''
            props_done.add(name)
            _transform(it, head, rot, side)
            if labels and name in labels:
                _apply_label(it, labels[name])
            u = find(it, 'uuid')
            if u:
                u[1] = uid(ref, 'prop', name, idx)
            elif len(it) > 3:
                it.append(S('uuid', uid(ref, 'prop', name, idx)))
            out.append(it)
            continue
        if head == 'attr':
            attr = it
            continue
        if head == 'model':
            model = it
            continue
        if head == 'embedded_fonts':
            continue
        if head not in _ITEM_HEADS:
            out.append(it)                      # scalar settings (clearance, jumper flags, ...)
            continue
        # graphics, pads, zones, groups
        _transform(it, head, rot, side)
        if head == 'zone':
            _zone_to_world(it, x, y, rot)
        u = find(it, 'uuid')
        if u:
            u[1] = uid(ref, head, idx)
        else:
            it.append(S('uuid', uid(ref, head, idx)))
        if head == 'pad':
            net = netlist.pins.get((ref, it[1]))
            if net and it[1] != '':
                code, name, pf, pt = net
                u = it.pop(-1)                      # keep uuid last
                it.append(S('net', code, name))
                if pf:
                    it.append(S('pinfunction', pf))
                if pt:
                    it.append(S('pintype', pt))
                it.append(u)
            if pad_options and it[1] in pad_options and it[1] not in pads_done:
                _apply_pad_options(it, pad_options[it[1]])
                pads_done.add(it[1])
        children.append(it)
    # standard properties the library may lack, then extra fields (LCSC etc.); hidden on F.Fab
    std = [('Datasheet', comp.fields.get('Datasheet', '') or ''), ('Description', comp.fields.get('Description', '') or '')]
    for name, value in std + [(k, v) for k, v in (extra_fields or {}).items() if v not in (None, '')]:
        if name in props_done:
            continue
        props_done.add(name)
        out.append(_property(name, value, (0, 0, _norm(rot) if not back else _norm(180 + rot)),
                             'B.Fab' if back else 'F.Fab', True, ref, name, side))
    out.append(S('path', comp.path))
    out.append(S('sheetname', comp.sheet_name))
    out.append(S('sheetfile', comp.sheet_file))
    # attributes follow the schematic symbol (as Update-PCB-from-schematic does)
    attr = [a for a in (attr or [Sym('attr')]) if a not in ('dnp', 'exclude_from_bom')]
    if comp.dnp:
        attr.append(Sym('dnp'))
    if comp.exclude_from_bom:
        attr.append(Sym('exclude_from_bom'))
    if len(attr) > 1:
        out.append(attr)
    out += children
    out.append(S('embedded_fonts', False))
    if model is not None:
        out.append(model)
    out += tail
    return out
