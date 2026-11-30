"""Symbol library access: load, flatten `extends`, pin geometry, body bounding box."""
import copy
import math
from pathlib import Path

from sexp import parse, find, findall, num, Sym

PROJ = Path(__file__).resolve().parents[2]
SYSTEM = Path('/usr/share/kicad/symbols')
LIBS = {
    'oroc_v2': PROJ / 'oroc_v2.kicad_sym',
}

_cache = {}


def _load(lib):
    if lib not in _cache:
        path = LIBS.get(lib) or (SYSTEM / f'{lib}.kicad_sym')
        if not path.exists():
            raise FileNotFoundError(f'symbol library {lib} not found at {path}')
        _cache[lib] = {s[1]: s for s in findall(parse(path.read_text()), 'symbol')}
    return _cache[lib]


def flattened(lib_id):
    """Return a deep copy of the lib symbol with `extends` resolved and name set to lib_id.

    Derived symbols keep their own properties and take graphics/pins from the base.
    """
    lib, name = lib_id.split(':', 1)
    table = _load(lib)
    if name not in table:
        raise KeyError(f'{lib_id} not in library {lib}')
    s = copy.deepcopy(table[name])
    ext = find(s, 'extends')
    if ext:
        base = copy.deepcopy(table[ext[1]])
        props = {p[1]: p for p in findall(s, 'property')}
        out = [base[0], name]
        for x in base[2:]:
            if isinstance(x, list) and x and x[0] in ('property', 'extends'):
                continue
            out.append(x)
        prop_list = []
        seen = set()
        for p in findall(s, 'property'):
            prop_list.append(props[p[1]])
            seen.add(p[1])
        for p in findall(base, 'property'):
            if p[1] not in seen:
                prop_list.append(p)
        for i, p in enumerate(prop_list):
            out.insert(2 + i, p)
        for sub in findall(out, 'symbol'):
            if isinstance(sub[1], str) and sub[1].startswith(ext[1]):
                sub[1] = name + sub[1][len(ext[1]):]
        s = out
    s[1] = lib_id
    for p in findall(s, 'property'):
        for x in list(p):
            if isinstance(x, list) and x and x[0] == 'id':
                p.remove(x)
    # sub-unit names must be prefixed with the full lib_id-less name; KiCad expects "<name>_<unit>_<style>"
    for sub in findall(s, 'symbol'):
        if isinstance(sub[1], str) and not sub[1].startswith(name + '_'):
            tail = sub[1].split('_')[-2:]
            sub[1] = name + '_' + '_'.join(tail)
    return s


class Pin:
    __slots__ = ('number', 'name', 'x', 'y', 'angle', 'length', 'etype', 'hidden')

    def __init__(self, number, name, x, y, angle, length, etype, hidden):
        self.number, self.name, self.x, self.y = number, name, x, y
        self.angle, self.length, self.etype, self.hidden = angle, length, etype, hidden


def pins(sym, unit=1):
    """Pins of a flattened symbol in library coords (y up)."""
    out = []
    for sub in findall(sym, 'symbol'):
        parts = sub[1].rsplit('_', 2)
        try:
            u = int(parts[1])
        except (ValueError, IndexError):
            u = 0
        if u not in (0, unit):
            continue
        for p in findall(sub, 'pin'):
            at = find(p, 'at')
            hidden = any(isinstance(x, Sym) and x == 'hide' for x in p) or \
                any(isinstance(x, list) and x and x[0] == 'hide' and x[1] == 'yes' for x in p)
            out.append(Pin(find(p, 'number')[1], find(p, 'name')[1], num(at[1]), num(at[2]),
                           num(at[3]) if len(at) > 3 else 0.0, num(find(p, 'length')[1]), str(p[1]), hidden))
    return out


def body_bbox(sym, unit=1):
    """Bounding box (x1, y1, x2, y2) of the symbol graphics in lib coords (y up).

    Pins are not included; see Part.bbox for the full extent.
    """
    xs, ys = [], []

    def add(x, y):
        xs.append(x)
        ys.append(y)

    for sub in findall(sym, 'symbol'):
        parts = sub[1].rsplit('_', 2)
        try:
            u = int(parts[1])
        except (ValueError, IndexError):
            u = 0
        if u not in (0, unit):
            continue
        for g in findall(sub, 'rectangle'):
            s, e = find(g, 'start'), find(g, 'end')
            add(num(s[1]), num(s[2]))
            add(num(e[1]), num(e[2]))
        for g in findall(sub, 'polyline'):
            for xy in findall(find(g, 'pts'), 'xy'):
                add(num(xy[1]), num(xy[2]))
        for g in findall(sub, 'circle'):
            c, r = find(g, 'center'), num(find(g, 'radius')[1])
            add(num(c[1]) - r, num(c[2]) - r)
            add(num(c[1]) + r, num(c[2]) + r)
        for g in findall(sub, 'arc'):
            for k in ('start', 'mid', 'end'):
                p = find(g, k)
                add(num(p[1]), num(p[2]))
    if not xs:
        # pin-only symbol (power symbols): tiny box at origin
        return (-0.5, -0.5, 0.5, 0.5)
    return (min(xs), min(ys), max(xs), max(ys))


def transform(px, py, X, Y, rot, mirror=None):
    """Lib coords (y up) -> sheet coords (y down).

    Verified against kicad-cli netlists: rotation first, then `(mirror x)` flips
    the result vertically and `(mirror y)` flips it horizontally.
    """
    r = math.radians(rot)
    rx = px * math.cos(r) - py * math.sin(r)
    ry = px * math.sin(r) + py * math.cos(r)
    if mirror == 'x':
        ry = -ry
    elif mirror == 'y':
        rx = -rx
    return (round(X + rx, 4), round(Y - ry, 4))
