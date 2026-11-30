"""Read/write tools/pcbgen/pad_options.py: per-pad settings made in the GUI.

KiCad stores teardrop enables, clearance overrides and zone-connection overrides as
child nodes of the pad inside the board footprint.  The generator rebuilds every
footprint from the library, so these would be lost; readback.py saves the nodes that
differ from the library pad here and footprints.instance() puts them back.
"""
import importlib
import os
import sys

from common import HERE, Sym, parse

PAD_OPTIONS_FILE = os.path.join(HERE, 'pad_options.py')

# pad child nodes worth keeping (anything else on a pad comes from the library footprint)
HEADS = ('teardrops', 'clearance', 'zone_connect', 'thermal_bridge_width', 'thermal_bridge_angle',
         'thermal_gap', 'solder_mask_margin', 'solder_paste_margin', 'solder_paste_margin_ratio')

HEADER = '''"""Per-pad GUI settings: "REF.PAD" -> [s-expression nodes] (teardrops, clearance overrides, ...).

Rewritten by `python3 tools/pcbgen/readback.py` from the board file.  Only nodes that
differ from the library footprint pad are listed; they replace the library node of the
same kind when the board is generated.
"""

PAD_OPTIONS = {
'''


def _atom(a):
    if isinstance(a, Sym):
        return str(a)
    if isinstance(a, str):
        return '"' + a.replace('\\', '\\\\').replace('"', '\\"') + '"'
    return str(a)


def compact(node):
    """one-line s-expression text for a node"""
    if not isinstance(node, list):
        return _atom(node)
    return '(' + ' '.join(compact(x) for x in node) + ')'


def read():
    """{ref: {pad: [node, ...]}}"""
    if not os.path.exists(PAD_OPTIONS_FILE):
        return {}
    if 'pad_options' in sys.modules:
        mod = importlib.reload(sys.modules['pad_options'])
    else:
        sys.path.insert(0, HERE)
        mod = importlib.import_module('pad_options')
    out = {}
    for key, texts in mod.PAD_OPTIONS.items():
        ref, pad = key.split('.', 1)
        out.setdefault(ref, {})[pad] = [parse(t) for t in texts]
    return out


def _ref_key(key):
    ref = key.split('.', 1)[0]
    return (ref.rstrip('0123456789'), int(''.join(c for c in ref if c.isdigit()) or 0), key)


def write(options, path=PAD_OPTIONS_FILE):
    """options: {ref: {pad: [node, ...]}}"""
    flat = {}
    for ref, pads in options.items():
        for pad, nodes in pads.items():
            if nodes:
                flat['%s.%s' % (ref, pad)] = nodes
    lines = [HEADER]
    for key in sorted(flat, key=_ref_key):
        lines.append("    '%s': [\n" % key)
        for node in flat[key]:
            lines.append("        '%s',\n" % compact(node).replace('\\', '\\\\').replace("'", "\\'"))
        lines.append('    ],\n')
    lines.append('}\n')
    text = ''.join(lines)
    old = open(path).read() if os.path.exists(path) else None
    if text != old:
        open(path, 'w').write(text)
    return text != old
