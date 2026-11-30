"""Minimal KiCad s-expression reader/writer.

Atoms are either quoted strings (plain ``str``) or bare symbols (``Sym``).
Numbers are emitted through :func:`fmt` so they look like KiCad's own output.
"""
import re


class Sym(str):
    """Bare atom (not a quoted string)."""
    __slots__ = ()


_tok = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|([^\s()"]+))', re.S)


def parse(text):
    pos = 0
    stack = [[]]
    n = len(text)
    while pos < n:
        m = _tok.match(text, pos)
        if not m:
            if text[pos:].strip() == '':
                break
            raise ValueError('parse error at %d: %r' % (pos, text[pos:pos + 40]))
        pos = m.end()
        if m.group(1):
            stack.append([])
        elif m.group(2):
            lst = stack.pop()
            stack[-1].append(lst)
        elif m.group(3) is not None:
            stack[-1].append(m.group(3).replace('\\n', '\n').replace('\\"', '"').replace('\\\\', '\\'))
        elif m.group(4) is not None:
            stack[-1].append(Sym(m.group(4)))
    assert len(stack) == 1, 'unbalanced'
    return stack[0][0]


def dump(node, indent=0):
    out = []
    _dump(node, indent, out)
    return ''.join(out) + '\n'


def _atom(a):
    if isinstance(a, Sym):
        return str(a)
    if isinstance(a, str):
        return '"' + a.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n') + '"'
    return str(a)


def _dump(node, indent, out):
    if not isinstance(node, list):
        out.append(_atom(node))
        return
    if all(not isinstance(x, list) for x in node):
        out.append('(' + ' '.join(_atom(x) for x in node) + ')')
        return
    out.append('(')
    first = True
    for x in node:
        if isinstance(x, list):
            out.append('\n' + '\t' * (indent + 1))
            _dump(x, indent + 1, out)
        else:
            if not first:
                out.append(' ')
            out.append(_atom(x))
        first = False
    out.append('\n' + '\t' * indent + ')')


def find(node, key):
    """First child list whose head is key."""
    for x in node:
        if isinstance(x, list) and x and x[0] == key:
            return x
    return None


def findall(node, key):
    return [x for x in node if isinstance(x, list) and x and x[0] == key]


def prop(sym, name):
    for p in findall(sym, 'property'):
        if p[1] == name:
            return p[2]
    return None


def num(x):
    return float(x)


def fmt(v):
    v = round(float(v), 4)
    if v == int(v):
        return Sym(str(int(v)))
    return Sym(('%.4f' % v).rstrip('0').rstrip('.'))


def S(*items):
    """Build a list node: S('at', 1, 2) -> [Sym('at'), fmt(1), fmt(2)]."""
    out = []
    for i, it in enumerate(items):
        if i == 0:
            out.append(Sym(it))
        elif isinstance(it, bool):
            out.append(Sym('yes' if it else 'no'))
        elif isinstance(it, (int, float)) and not isinstance(it, Sym):
            out.append(fmt(it))
        else:
            out.append(it)
    return out
