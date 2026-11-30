"""Read/write tools/pcbgen/placement.py (the committed component placement)."""
import importlib
import os
import sys

from common import HERE, TOOLS_DIR

PLACEMENT_FILE = os.path.join(HERE, 'placement.py')

HEADER = '''"""Component placement for the oroc_v2 PCB: ref -> (x, y, rot, side) in mm / degrees.

Hand-editable.  Rewritten (grouping preserved) by `python3 tools/pcbgen/readback.py`
after moving parts in the KiCad GUI.  rot is the footprint orientation as KiCad stores
it in `(at x y rot)`; side is 'F' or 'B'.  Parts missing here are reported by
generate.py and placed at the board origin.
"""

PLACEMENT = {
'''


def clusters():
    """{ref: cluster name} from the schematic parts table."""
    sys.path.insert(0, os.path.join(TOOLS_DIR, 'schgen'))
    from parts import PARTS
    return {ref: spec.cluster for ref, spec in PARTS.items()}


def read():
    if not os.path.exists(PLACEMENT_FILE):
        return {}
    if 'placement' in sys.modules:
        mod = importlib.reload(sys.modules['placement'])
    else:
        sys.path.insert(0, HERE)
        mod = importlib.import_module('placement')
    return dict(mod.PLACEMENT)


def _num(v):
    v = round(float(v), 6)
    if v == int(v):
        return str(int(v))
    return ('%.6f' % v).rstrip('0').rstrip('.')


def write(placement, path=PLACEMENT_FILE):
    cl = clusters()
    order = []
    for ref in placement:
        c = cl.get(ref, 'Z other')
        if c not in order:
            order.append(c)
    order.sort()
    lines = [HEADER]
    for c in order:
        lines.append('    # %s\n' % c)
        refs = [r for r in placement if cl.get(r, 'Z other') == c]
        refs.sort(key=lambda r: (r.rstrip('0123456789'), int(''.join(ch for ch in r if ch.isdigit()) or 0)))
        for r in refs:
            x, y, rot, side = placement[r]
            lines.append("    %-7s (%s, %s, %s, '%s'),\n" % ("'%s':" % r, _num(x), _num(y), _num(rot), side))
    lines.append('}\n')
    text = ''.join(lines)
    old = open(path).read() if os.path.exists(path) else None
    if text != old:
        open(path, 'w').write(text)
    return text != old
