"""Schematic sheet builder.

A `Sheet` collects placed parts, wires, labels, power symbols, graphics and
emits a complete `.kicad_sch` document. Geometry helpers keep everything on
the 2.54 mm grid; `finalize()` splits wires at T-junctions and adds junction
dots the way KiCad expects.

Coordinates are sheet coordinates (mm, y down). Rotation follows KiCad:
`rot=90` turns the symbol counter-clockwise on screen.
"""
import math
import uuid
from datetime import date

import libs
from sexp import Sym, fmt, S, prop, find, findall
from parts import PARTS, PartSpec

GRID = 2.54
PROJECT = 'oroc_v2'
ROOT_UUID = '7f1d7f3e-7a1a-5b5e-9c0a-0a0b0c0d0e01'
NS = uuid.UUID('6ba7b811-9dad-11d1-80b4-00c04fd430c8')
FMT_VERSION = 20250114
TEXT_W = 0.95  # approx stroke-font advance per char, as a fraction of size (conservative)
TEXT_H = 1.45  # approx text box height as a fraction of size


def uid(*key):
    return str(uuid.uuid5(NS, ':'.join(str(k) for k in key)))


def P(x, y):
    return (round(x, 4), round(y, 4))


def g(n):
    """n grid units in mm."""
    return round(n * GRID, 4)


def on_grid(p):
    return abs(p[0] / GRID - round(p[0] / GRID)) < 1e-3 and abs(p[1] / GRID - round(p[1] / GRID)) < 1e-3


def text_box(text, x, y, rot, size, justify):
    """Approximate bbox of a text item. justify: 'left' | 'right' | 'center'."""
    w = max(1, len(text)) * size * TEXT_W
    h = size * TEXT_H
    if rot in (0, 180):
        if justify == 'left':
            x1, x2 = x, x + w
        elif justify == 'right':
            x1, x2 = x - w, x
        else:
            x1, x2 = x - w / 2, x + w / 2
        return (x1, y - h / 2, x2, y + h / 2)
    # vertical text: justification is along y (upwards for 90)
    if justify == 'left':
        y1, y2 = y - w, y
    elif justify == 'right':
        y1, y2 = y, y + w
    else:
        y1, y2 = y - w / 2, y + w / 2
    return (x - h / 2, y1, x + h / 2, y2)


class Part:
    def __init__(self, sheet, ref, spec: PartSpec, at, rot, mirror, dnp):
        self.sheet, self.ref, self.spec = sheet, ref, spec
        self.at, self.rot, self.mirror, self.dnp = at, rot, mirror, dnp
        self.lib = libs.flattened(spec.lib_id)
        self.unit = 1
        self.libpins = libs.pins(self.lib, self.unit)
        self.pins = {}
        self.pin_dirs = {}
        self.pin_names = {}
        self.pin_types = {}
        self.pin_hidden = {}
        X, Y = at
        for p in self.libpins:
            e = libs.transform(p.x, p.y, X, Y, rot, mirror)
            i = libs.transform(p.x + p.length * math.cos(math.radians(p.angle)),
                               p.y + p.length * math.sin(math.radians(p.angle)), X, Y, rot, mirror)
            dx, dy = e[0] - i[0], e[1] - i[1]
            n = math.hypot(dx, dy) or 1.0
            self.pins[p.number] = P(*e)
            self.pin_dirs[p.number] = (round(dx / n), round(dy / n))
            self.pin_names[p.number] = p.name
            self.pin_types[p.number] = p.etype
            self.pin_hidden[p.number] = p.hidden
        bx1, by1, bx2, by2 = libs.body_bbox(self.lib, self.unit)
        corners = [libs.transform(x, y, X, Y, rot, mirror) for x in (bx1, bx2) for y in (by1, by2)]
        self.body = (min(c[0] for c in corners), min(c[1] for c in corners),
                     max(c[0] for c in corners), max(c[1] for c in corners))
        # pin extents (visible pins only) for the full bbox
        ext = list(self.body)
        for n, e in self.pins.items():
            if self.pin_hidden[n]:
                continue
            ext = [min(ext[0], e[0]), min(ext[1], e[1]), max(ext[2], e[0]), max(ext[3], e[1])]
        self.extent = tuple(ext)
        self.fields = []  # (name, text, x, y, rot, justify, hide)

    # -- geometry -----------------------------------------------------------
    def pin(self, number):
        return self.pins[str(number)]

    def pdir(self, number):
        return self.pin_dirs[str(number)]

    def stub(self, number, length=GRID):
        """Wire from pin outward by `length`; returns the far end."""
        p = self.pin(number)
        dx, dy = self.pdir(number)
        e = P(p[0] + dx * length, p[1] + dy * length)
        self.sheet.wire(p, e)
        return e

    def bbox(self):
        x1, y1, x2, y2 = self.extent
        for name, text, x, y, rot, just, hide in self.fields:
            if hide:
                continue
            tb = text_box(text, x, y, (rot + self.rot) % 180, 1.27, just)
            x1, y1, x2, y2 = min(x1, tb[0]), min(y1, tb[1]), max(x2, tb[2]), max(y2, tb[3])
        return (x1, y1, x2, y2)

    # -- fields -------------------------------------------------------------
    def place_fields(self, mode, value_hide=False):
        bx1, by1, bx2, by2 = self.body
        cx, cy = (bx1 + bx2) / 2, (by1 + by2) / 2
        ref, val = self.ref, self.spec.value
        if mode == 'lib':
            # use the library's own property positions (power symbols)
            X, Y = self.at
            for pname in ('Reference', 'Value'):
                pr = next(p for p in findall(self.lib, 'property') if p[1] == pname)
                at = find(pr, 'at')
                x, y = libs.transform(float(at[1]), float(at[2]), X, Y, self.rot, self.mirror)
                hide = 'hide' in str(pr) or pname == 'Reference'
                text = ref if pname == 'Reference' else val
                self.fields.append((pname, text, x, y, 0, 'center', hide))
            return
        if mode == 'right':
            x = bx2 + 1.0
            self.fields.append(('Reference', ref, x, cy - 1.27, 0, 'left', False))
            self.fields.append(('Value', val, x, cy + 1.27, 0, 'left', value_hide))
        elif mode == 'left':
            x = bx1 - 1.0
            self.fields.append(('Reference', ref, x, cy - 1.27, 0, 'right', False))
            self.fields.append(('Value', val, x, cy + 1.27, 0, 'right', value_hide))
        elif mode == 'above':
            self.fields.append(('Reference', ref, cx, by1 - 3.3, 0, 'center', False))
            self.fields.append(('Value', val, cx, by1 - 1.3, 0, 'center', value_hide))
        elif mode == 'below':
            self.fields.append(('Reference', ref, cx, by2 + 1.3, 0, 'center', False))
            self.fields.append(('Value', val, cx, by2 + 3.3, 0, 'center', value_hide))
        elif mode == 'ab':
            self.fields.append(('Reference', ref, cx, by1 - 1.3, 0, 'center', False))
            self.fields.append(('Value', val, cx, by2 + 1.3, 0, 'center', value_hide))
        elif mode == 'inside':
            self.fields.append(('Reference', ref, cx, cy - 1.27, 0, 'center', False))
            self.fields.append(('Value', val, cx, cy + 1.27, 0, 'center', value_hide))
        elif mode == 'topright':
            # stacked at the right of the body's top rows (for ICs with free top-right rows)
            x = bx2 + 1.0
            self.fields.append(('Reference', ref, x, by1 + GRID, 0, 'left', False))
            self.fields.append(('Value', val, x, by1 + 2 * GRID, 0, 'left', value_hide))
        elif isinstance(mode, tuple) and mode[0] == 'abs':
            # ('abs', (x, y, justify), (x, y, justify)) in grid units
            (rx, ry, rj), (vx, vy, vj) = mode[1], mode[2]
            self.fields.append(('Reference', ref, rx * GRID, ry * GRID, 0, rj, False))
            self.fields.append(('Value', val, vx * GRID, vy * GRID, 0, vj, value_hide))
        else:
            raise ValueError(mode)
        if self.rot in (90, 270):
            # KiCad draws symbol fields rotated with the symbol: store them at 90 so they
            # end up horizontal, and use centre justification (left/right would be
            # re-interpreted in the symbol's local frame).
            fixed = []
            for name, text, x, y, rot, just, hide in self.fields:
                w = len(text) * 1.27 * TEXT_W
                if just == 'left':
                    x += w / 2
                elif just == 'right':
                    x -= w / 2
                fixed.append((name, text, x, y, 90, 'center', hide))
            self.fields = fixed

    # -- output -------------------------------------------------------------
    def sexp(self, path):
        X, Y = self.at
        sym = [Sym('symbol'), S('lib_id', self.spec.lib_id), S('at', X, Y, self.rot)]
        if self.mirror:
            sym.append(S('mirror', Sym(self.mirror)))
        sym += [S('unit', 1), S('exclude_from_sim', False), S('in_bom', self.spec.in_bom and not self.ref.startswith('#')),
                S('on_board', True), S('dnp', bool(self.dnp)), S('uuid', uid(self.sheet.filename, 'sym', self.ref))]

        def eff(hide, just):
            e = [Sym('effects'), [Sym('font'), S('size', 1.27, 1.27)]]
            if just in ('left', 'right'):
                e.append(S('justify', Sym(just)))
            if hide:
                e.append(S('hide', True))
            return e

        for name, text, x, y, rot, just, hide in self.fields:
            sym.append([Sym('property'), name, text, S('at', x, y, rot), eff(hide, just)])
        fp = self.spec.footprint if self.spec.footprint is not None else (prop(self.lib, 'Footprint') or '')
        ds = self.spec.datasheet or prop(self.lib, 'Datasheet') or '~'
        desc = self.spec.desc or prop(self.lib, 'Description') or ''
        sym.append([Sym('property'), 'Footprint', fp, S('at', X, Y, 0), eff(True, None)])
        sym.append([Sym('property'), 'Datasheet', ds, S('at', X, Y, 0), eff(True, None)])
        sym.append([Sym('property'), 'Description', desc, S('at', X, Y, 0), eff(True, None)])
        if self.spec.lcsc:
            sym.append([Sym('property'), 'LCSC', self.spec.lcsc, S('at', X, Y, 0), eff(True, None)])
        seen = set()
        for p in self.libpins:
            if p.number in seen:
                continue
            seen.add(p.number)
            sym.append([Sym('pin'), p.number, S('uuid', uid(self.sheet.filename, 'pin', self.ref, p.number))])
        sym.append([Sym('instances'), [Sym('project'), PROJECT,
                                       [Sym('path'), path, S('reference', self.ref), S('unit', 1)]]])
        return sym


class Sheet:
    def __init__(self, filename, title, page, root=False, sheet_uuid=None):
        self.filename = filename
        self.title = title
        self.page = page
        self.root = root
        self.uuid = ROOT_UUID if root else (sheet_uuid or uid('sheetfile', filename))
        # symbol instance path
        self.inst_path = f'/{ROOT_UUID}' if root else f'/{ROOT_UUID}/{self.uuid}'
        self.parts = {}
        self.order = []
        self.wires = []
        self.labels = []     # (kind, text, p, rot, shape)
        self.texts = []      # (text, p, size, bold, justify)
        self.rects = []      # (x1, y1, x2, y2, title)
        self.ncs = []
        self.junction_pts = []
        self.sheets = []     # root only: (name, filename, x, y, w, h, page, uuid)
        # power/flag refs must be unique across the whole project (Annotate checks them)
        self.pwr_n = page * 100
        self.flag_n = page * 100
        self.errors = []

    # -- parts --------------------------------------------------------------
    def place(self, ref, at=None, rot=0, mirror=None, pin=None, fields='auto', value_hide=False):
        """Place part `ref` (from parts.PARTS). Either `at` (symbol origin) or
        `pin=(number, (x, y))` to put a given pin end on a point."""
        if ref in self.parts:
            raise ValueError(f'{ref} placed twice')
        spec = PARTS[ref]
        if pin is not None:
            number, target = pin
            probe = Part(self, ref, spec, (0.0, 0.0), rot, mirror, spec.dnp)
            e = probe.pin(number)
            at = P(target[0] - e[0], target[1] - e[1])
        part = Part(self, ref, spec, P(*at), rot, mirror, spec.dnp)
        if fields == 'auto':
            w = part.body[2] - part.body[0]
            h = part.body[3] - part.body[1]
            fields = 'right' if (h >= w and len(part.pins) <= 3) else 'ab'
        part.place_fields(fields, value_hide)
        self.parts[ref] = part
        self.order.append(ref)
        return part

    def power(self, name, p, rot=0):
        """Power symbol with its pin at p. `name` is the rail (GND, +3.3V, +3V8, VBUS, ...)."""
        self.pwr_n += 1
        ref = f'#PWR{self.pwr_n:03d}'
        lib = {'GND': 'power:GND', '+3.3V': 'power:+3.3V', 'VBUS': 'power:VBUS'}.get(name, f'oroc_v2:{name}')
        spec = PartSpec(lib, name, footprint='', desc=f'Power symbol creates a global label with name "{name}"')
        part = Part(self, ref, spec, P(*p), rot, None, False)
        part.place_fields('lib')
        self.parts[ref] = part
        self.order.append(ref)
        return part

    def flag(self, p):
        self.flag_n += 1
        ref = f'#FLG{self.flag_n:03d}'
        spec = PartSpec('power:PWR_FLAG', 'PWR_FLAG', footprint='', desc='Special symbol for telling ERC where power comes from')
        part = Part(self, ref, spec, P(*p), 0, None, False)
        part.place_fields('lib')
        self.parts[ref] = part
        self.order.append(ref)
        return part

    # -- wiring -------------------------------------------------------------
    def wire(self, a, b):
        a, b = P(*a), P(*b)
        if a == b:
            return
        if a[0] != b[0] and a[1] != b[1]:
            raise ValueError(f'diagonal wire {a}->{b} in {self.filename}')
        self.wires.append((a, b))

    def path(self, *pts):
        """Chain of wires through the given points."""
        for a, b in zip(pts, pts[1:]):
            self.wire(a, b)
        return P(*pts[-1])

    def route(self, a, b, via='h'):
        """L-shaped route from a to b: 'h' goes horizontal first, 'v' vertical first."""
        a, b = P(*a), P(*b)
        if a[0] == b[0] or a[1] == b[1]:
            self.wire(a, b)
        elif via == 'h':
            self.path(a, (b[0], a[1]), b)
        else:
            self.path(a, (a[0], b[1]), b)
        return b

    def junction(self, p):
        self.junction_pts.append(P(*p))

    def nc(self, part, *numbers):
        for n in numbers:
            self.ncs.append(part.pin(n))

    # -- labels / text -----------------------------------------------------
    def glabel(self, text, p, rot=0, shape='bidirectional'):
        self.labels.append(('global_label', text, P(*p), rot, shape))

    def label(self, text, p, rot=0):
        self.labels.append(('label', text, P(*p), rot, None))

    def text(self, text, p, size=1.27, bold=False, justify='left'):
        self.texts.append((text, P(*p), size, bold, justify))

    def frame(self, x1, y1, x2, y2, title):
        self.rects.append((x1, y1, x2, y2, title))
        self.texts.append((title, P(x1 + 1.27, y1 - 1.27), 2.0, True, 'left'))

    def add_sheet(self, name, filename, x, y, w, h, page, sheet_uuid):
        self.sheets.append((name, filename, x, y, w, h, page, sheet_uuid))

    # -- connectivity model ------------------------------------------------
    def pin_points(self):
        pts = {}
        for ref in self.order:
            part = self.parts[ref]
            for n, p in part.pins.items():
                pts.setdefault(p, []).append((ref, n))
        return pts

    def finalize(self):
        """Split wires at T-points and compute junction dots."""
        pins = self.pin_points()
        label_pts = {p for _, _, p, _, _ in self.labels}
        # repeatedly split segments that have a connection point in their interior
        changed = True
        while changed:
            changed = False
            ends = set()
            for a, b in self.wires:
                ends.add(a)
                ends.add(b)
            cand = ends | set(pins) | label_pts
            new = []
            for a, b in self.wires:
                mids = [p for p in cand if p != a and p != b and _on_segment(p, a, b)]
                if not mids:
                    new.append((a, b))
                    continue
                changed = True
                mids.sort(key=lambda p: (p[0] - a[0]) ** 2 + (p[1] - a[1]) ** 2)
                pts = [a] + mids + [b]
                for q, r in zip(pts, pts[1:]):
                    new.append((q, r))
            self.wires = new
        # dedupe identical segments
        seen = set()
        uniq = []
        for a, b in self.wires:
            k = (a, b) if a <= b else (b, a)
            if k in seen:
                continue
            seen.add(k)
            uniq.append((a, b))
        self.wires = uniq
        # junctions: >= 3 connections at a point (wire ends + visible pins)
        count = {}
        for a, b in self.wires:
            count[a] = count.get(a, 0) + 1
            count[b] = count.get(b, 0) + 1
        for p, lst in pins.items():
            vis = [1 for ref, n in lst if not self.parts[ref].pin_hidden[n]]
            count[p] = count.get(p, 0) + len(vis)
        auto = {p for p, c in count.items() if c >= 3 and any(a == p or b == p for a, b in self.wires)}
        self.junctions = sorted(auto | set(self.junction_pts))
        # unconnected pins
        wire_pts = set()
        for a, b in self.wires:
            wire_pts.add(a)
            wire_pts.add(b)
        nc_pts = set(self.ncs)
        for ref in self.order:
            part = self.parts[ref]
            if ref.startswith('#'):
                p = part.pin('1')
                if p not in wire_pts and p not in pins or len(pins.get(p, [])) + (1 if p in wire_pts else 0) < 2:
                    self.errors.append(f'{self.filename}: power symbol {ref} ({part.spec.value}) at {p} touches nothing')
                continue
            for n, p in part.pins.items():
                if part.pin_types[n] == 'no_connect' or part.pin_hidden[n]:
                    continue
                others = [o for o in pins.get(p, []) if o[0] != ref]
                if p in wire_pts or p in label_pts or p in nc_pts or others:
                    continue
                self.errors.append(f'{self.filename}: {ref} pin {n} ({part.pin_names[n]}) at {p} is unconnected')
        for p in self.ncs:
            if p in wire_pts:
                self.errors.append(f'{self.filename}: no-connect at {p} also has a wire')
        # grid
        for ref in self.order:
            part = self.parts[ref]
            for n, p in part.pins.items():
                if not part.pin_hidden[n] and not on_grid(p):
                    self.errors.append(f'{self.filename}: {ref} pin {n} off grid at {p}')
        for _, text, p, _, _ in self.labels:
            if not on_grid(p):
                self.errors.append(f'{self.filename}: label {text} off grid at {p}')

    # -- output -------------------------------------------------------------
    def lib_symbols(self):
        seen = {}
        for ref in self.order:
            part = self.parts[ref]
            seen.setdefault(part.spec.lib_id, part.lib)
        return [Sym('lib_symbols')] + [seen[k] for k in sorted(seen)]

    def sexp(self):
        doc = [Sym('kicad_sch'), S('version', FMT_VERSION), S('generator', 'eeschema'), S('generator_version', '9.0'),
               S('uuid', self.uuid), S('paper', 'A3'),
               [Sym('title_block'), S('title', self.title), S('date', date.today().isoformat()), S('rev', 'v2'),
                S('company', 'OpenROC'), [Sym('comment'), fmt(1), 'Generated by tools/schgen/generate.py - do not edit by hand']],
               self.lib_symbols()]
        for p in self.junctions:
            doc.append([Sym('junction'), S('at', *p), S('diameter', 0), S('color', 0, 0, 0, 0),
                        S('uuid', uid(self.filename, 'junction', p))])
        for p in self.ncs:
            doc.append([Sym('no_connect'), S('at', *p), S('uuid', uid(self.filename, 'nc', p))])
        for a, b in self.wires:
            doc.append([Sym('wire'), [Sym('pts'), S('xy', *a), S('xy', *b)],
                        [Sym('stroke'), S('width', 0), S('type', Sym('default'))],
                        S('uuid', uid(self.filename, 'wire', a, b))])
        for x1, y1, x2, y2, title in self.rects:
            doc.append([Sym('rectangle'), S('start', x1, y1), S('end', x2, y2),
                        [Sym('stroke'), S('width', 0.2), S('type', Sym('dash'))],
                        [Sym('fill'), S('type', Sym('none'))], S('uuid', uid(self.filename, 'rect', title))])
        for text, p, size, bold, justify in self.texts:
            eff = [Sym('effects'), [Sym('font'), S('size', size, size)] + ([S('bold', True)] if bold else []),
                   S('justify', Sym(justify), Sym('bottom'))]
            doc.append([Sym('text'), text, S('exclude_from_sim', False), S('at', p[0], p[1], 0), eff,
                        S('uuid', uid(self.filename, 'text', text, p))])
        for kind, text, p, rot, shape in self.labels:
            just = 'left' if rot in (0, 90) else 'right'
            eff = [Sym('effects'), [Sym('font'), S('size', 1.27, 1.27)], S('justify', Sym(just))]
            node = [Sym(kind), text]
            if shape:
                node.append(S('shape', Sym(shape)))
            node += [S('at', p[0], p[1], rot), S('fields_autoplaced', True), eff,
                     S('uuid', uid(self.filename, kind, text, p))]
            if kind == 'global_label':
                node.append([Sym('property'), 'Intersheetrefs', '${INTERSHEET_REFS}', S('at', p[0], p[1], 0),
                             [Sym('effects'), [Sym('font'), S('size', 1.27, 1.27)], S('justify', Sym(just)), S('hide', True)]])
            doc.append(node)
        for ref in self.order:
            doc.append(self.parts[ref].sexp(self.inst_path))
        for name, filename, x, y, w, h, page, su in self.sheets:
            doc.append([Sym('sheet'), S('at', x, y), S('size', w, h), S('exclude_from_sim', False), S('in_bom', True),
                        S('on_board', True), S('dnp', False), S('fields_autoplaced', True),
                        [Sym('stroke'), S('width', 0.1524), S('type', Sym('solid'))],
                        [Sym('fill'), S('color', 0, 0, 0, 0)], S('uuid', su),
                        [Sym('property'), 'Sheetname', name, S('at', x, y - 0.7, 0),
                         [Sym('effects'), [Sym('font'), S('size', 1.27, 1.27)], S('justify', Sym('left'), Sym('bottom'))]],
                        [Sym('property'), 'Sheetfile', filename, S('at', x, y + h + 0.6, 0),
                         [Sym('effects'), [Sym('font'), S('size', 1.27, 1.27)], S('justify', Sym('left'), Sym('top'))]],
                        [Sym('instances'), [Sym('project'), PROJECT, [Sym('path'), f'/{ROOT_UUID}', S('page', str(page))]]]])
        if self.root:
            doc.append([Sym('sheet_instances'), [Sym('path'), '/', S('page', str(self.page))]])
        doc.append(S('embedded_fonts', False))
        return doc


def _on_segment(p, a, b, tol=0.01):
    (x, y), (x1, y1), (x2, y2) = p, a, b
    if abs((x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)) > tol * max(1.0, abs(x2 - x1) + abs(y2 - y1)):
        return False
    return min(x1, x2) - tol <= x <= max(x1, x2) + tol and min(y1, y2) - tol <= y <= max(y1, y2) + tol
