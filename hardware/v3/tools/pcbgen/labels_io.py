"""Read/write tools/pcbgen/labels.py: footprint-local Reference and Value positions.

These are the `(at x y rot)` values KiCad stores on the footprint properties, so a
regenerate keeps the silkscreen reference positions arranged in the GUI.
"""
import importlib
import os
import sys

from common import HERE, TOOLS_DIR

LABELS_FILE = os.path.join(HERE, 'labels.py')

HEADER = '''"""Footprint-local Reference and Value positions: ref -> {name: (x, y, rot)}.

Rewritten by `python3 tools/pcbgen/readback.py` from the board file.  Coordinates are
the footprint-local `(at ...)` KiCad saves on the property (reference designators live
on the silkscreen).  A part missing here keeps the footprint library position.
A 4th element 'hide' keeps a designator off the silkscreen (no room for it).
"""

LABELS = {
'''


def clusters():
    sys.path.insert(0, os.path.join(TOOLS_DIR, 'schgen'))
    from parts import PARTS
    return {ref: spec.cluster for ref, spec in PARTS.items()}


def read():
    if not os.path.exists(LABELS_FILE):
        return {}
    if 'labels' in sys.modules:
        mod = importlib.reload(sys.modules['labels'])
    else:
        sys.path.insert(0, HERE)
        mod = importlib.import_module('labels')
    return {ref: dict(props) for ref, props in mod.LABELS.items()}


def _num(v):
    v = round(float(v), 6)
    if v == int(v):
        return str(int(v))
    return ('%.6f' % v).rstrip('0').rstrip('.')


def write(labels, path=LABELS_FILE):
    cl = clusters()
    order = []
    for ref in labels:
        c = cl.get(ref, 'Z other')
        if c not in order:
            order.append(c)
    order.sort()
    lines = [HEADER]
    for c in order:
        lines.append('    # %s\n' % c)
        refs = [r for r in labels if cl.get(r, 'Z other') == c]
        refs.sort(key=lambda r: (r.rstrip('0123456789'), int(''.join(ch for ch in r if ch.isdigit()) or 0)))
        for r in refs:
            parts = []
            for name in ('Reference', 'Value'):
                if name not in labels[r]:
                    continue
                x, y, rot = labels[r][name][:3]
                hide = ", 'hide'" if len(labels[r][name]) > 3 else ''
                parts.append("'%s': (%s, %s, %s%s)" % (name, _num(x), _num(y), _num(rot), hide))
            lines.append("    %-7s {%s},\n" % ("'%s':" % r, ', '.join(parts)))
    lines.append('}\n')
    text = ''.join(lines)
    old = open(path).read() if os.path.exists(path) else None
    if text != old:
        open(path, 'w').write(text)
    return text != old
