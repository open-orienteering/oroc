"""Checks run after generation: geometry (collisions, grid, area), ERC, netlist assertions, exports."""
import json
import os
import re
import subprocess

from sheet import GRID, text_box, TEXT_W, TEXT_H
from sexp import parse, find, findall

PROJECT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
PAGE = (10.0, 10.0, 410.0, 287.0)      # A3 usable area (mm)


# ----------------------------------------------------------------------------- geometry
def _inter(a, b, pad=0.0):
    return a[0] < b[2] - pad and b[0] < a[2] - pad and a[1] < b[3] - pad and b[1] < a[3] - pad


def _seg_box(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))


def _seg_hits_box(a, b, box, shrink=0.0):
    """Axis-aligned segment vs box, box shrunk by `shrink` on each side."""
    x1, y1, x2, y2 = box[0] + shrink, box[1] + shrink, box[2] - shrink, box[3] - shrink
    if x1 >= x2 or y1 >= y2:
        return False
    sx1, sy1, sx2, sy2 = _seg_box(a, b)
    return sx1 < x2 and x1 < sx2 and sy1 < y2 and y1 < sy2


def _pt_on(p, a, b, tol=0.05):
    sx1, sy1, sx2, sy2 = _seg_box(a, b)
    if a[0] == b[0]:
        return abs(p[0] - a[0]) < tol and sy1 - tol <= p[1] <= sy2 + tol
    return abs(p[1] - a[1]) < tol and sx1 - tol <= p[0] <= sx2 + tol


def label_box(kind, text, p, rot, size=1.27):
    w = len(text) * size * TEXT_W
    h = size * TEXT_H
    x, y = p
    if kind == 'label':
        # text sits just above (rot 0/180) or beside (90/270) the anchor
        if rot == 0:
            return (x, y - h, x + w, y - 0.1)
        if rot == 180:
            return (x - w, y - h, x, y - 0.1)
        if rot == 90:
            return (x - h, y - w, x - 0.1, y)
        return (x + 0.1, y, x + h, y + w)
    # global label: outline centred on the anchor, arrow + padding adds ~1.5*size
    ext = w + 1.6 * size
    hh = 0.8 * size
    if rot == 0:
        return (x, y - hh, x + ext, y + hh)
    if rot == 180:
        return (x - ext, y - hh, x, y + hh)
    if rot == 90:
        return (x - hh, y - ext, x + hh, y)
    return (x - hh, y, x + hh, y + ext)


def text_block_box(text, p, size, justify='left'):
    lines = text.split('\n')
    w = max(len(l) for l in lines) * size * TEXT_W
    lh = size * 1.55
    x, y = p
    return (x, y - lh * len(lines), x + w, y)


def geometry(sheet):
    """Return a list of human readable collision / layout problems for one sheet."""
    probs = []
    fn = sheet.filename
    items = []          # (kind, owner, box, anchor)
    bodies = []         # (ref, box, pins)
    for ref in sheet.order:
        part = sheet.parts[ref]
        pins = set(part.pins.values())
        bodies.append((ref, part.body, pins))
        for name, text, x, y, rot, just, hide in part.fields:
            if hide:
                continue
            items.append(('field', f'{ref}.{name}', text_box(text, x, y, (rot + part.rot) % 180, 1.27, just), None))
    for kind, text, p, rot, shape in sheet.labels:
        items.append((kind, text, label_box(kind, text, p, rot), p))
    for text, p, size, bold, justify in sheet.texts:
        items.append(('text', text.split('\n')[0][:30], text_block_box(text, p, size), None))
    for p in sheet.ncs:
        items.append(('nc', 'NC', (p[0] - 0.7, p[1] - 0.7, p[0] + 0.7, p[1] + 0.7), p))

    def u(box):
        return '(%.1f,%.1f)-(%.1f,%.1f)' % tuple(v / GRID for v in box)

    # page area
    for ref, box, _ in bodies:
        if box[0] < PAGE[0] or box[1] < PAGE[1] or box[2] > PAGE[2] or box[3] > PAGE[3]:
            probs.append(f'{fn}: {ref} body outside page {u(box)}')
    for kind, owner, box, _ in items:
        if box[0] < PAGE[0] or box[1] < PAGE[1] or box[2] > PAGE[2] or box[3] > PAGE[3]:
            probs.append(f'{fn}: {kind} {owner!r} outside page {u(box)}')
    # body vs body
    for i in range(len(bodies)):
        for j in range(i + 1, len(bodies)):
            if _inter(bodies[i][1], bodies[j][1], pad=0.05):
                probs.append(f'{fn}: bodies overlap {bodies[i][0]} {u(bodies[i][1])} / {bodies[j][0]} {u(bodies[j][1])}')
    # text-ish items vs bodies, vs each other, vs wires
    for idx, (kind, owner, box, anchor) in enumerate(items):
        for ref, bbox, pins in bodies:
            if kind == 'field' and owner.split('.')[0] == ref:
                continue
            if kind == 'nc':
                continue
            if _inter(box, bbox, pad=0.05):
                probs.append(f'{fn}: {kind} {owner!r} {u(box)} overlaps body of {ref} {u(bbox)}')
        for kind2, owner2, box2, anchor2 in items[idx + 1:]:
            if kind == 'nc' and kind2 == 'nc':
                continue
            if _inter(box, box2, pad=0.05):
                probs.append(f'{fn}: {kind} {owner!r} {u(box)} overlaps {kind2} {owner2!r} {u(box2)}')
        if kind == 'nc':
            continue
        for a, b in sheet.wires:
            if anchor is not None and (_pt_on(anchor, a, b)):
                continue        # the wire this label is attached to
            if _seg_hits_box(a, b, box, shrink=0.05):
                probs.append(f'{fn}: {kind} {owner!r} {u(box)} crossed by wire {u(_seg_box(a, b))}')
    # wires through bodies (allowed only when ending on that part's pin)
    for a, b in sheet.wires:
        for ref, bbox, pins in bodies:
            if a in pins or b in pins:
                continue
            if _seg_hits_box(a, b, bbox, shrink=0.3):
                probs.append(f'{fn}: wire {u(_seg_box(a, b))} passes through body of {ref} {u(bbox)}')
    # collinear overlapping wires (would be a hidden short / double wire)
    ws = sheet.wires
    for i in range(len(ws)):
        for j in range(i + 1, len(ws)):
            (a1, b1), (a2, b2) = ws[i], ws[j]
            if a1[0] == b1[0] == a2[0] == b2[0]:
                lo = max(min(a1[1], b1[1]), min(a2[1], b2[1]))
                hi = min(max(a1[1], b1[1]), max(a2[1], b2[1]))
                if hi - lo > 0.01:
                    probs.append(f'{fn}: overlapping vertical wires at x={a1[0] / GRID:.1f} y {lo / GRID:.1f}..{hi / GRID:.1f}')
            elif a1[1] == b1[1] == a2[1] == b2[1]:
                lo = max(min(a1[0], b1[0]), min(a2[0], b2[0]))
                hi = min(max(a1[0], b1[0]), max(a2[0], b2[0]))
                if hi - lo > 0.01:
                    probs.append(f'{fn}: overlapping horizontal wires at y={a1[1] / GRID:.1f} x {lo / GRID:.1f}..{hi / GRID:.1f}')
    # wire crossings without connection (legal, but we want none for readability)
    cross = 0
    for i in range(len(ws)):
        for j in range(i + 1, len(ws)):
            (a1, b1), (a2, b2) = ws[i], ws[j]
            if a1[0] == b1[0] and a2[1] == b2[1]:
                v, h = (a1, b1), (a2, b2)
            elif a1[1] == b1[1] and a2[0] == b2[0]:
                v, h = (a2, b2), (a1, b1)
            else:
                continue
            x = v[0][0]
            y = h[0][1]
            if min(h[0][0], h[1][0]) < x < max(h[0][0], h[1][0]) and min(v[0][1], v[1][1]) < y < max(v[0][1], v[1][1]):
                cross += 1
                probs.append(f'{fn}: wires cross without junction at ({x / GRID:.1f},{y / GRID:.1f})')
    # wire crossing a pin of an unrelated part (ambiguous connection)
    for a, b in ws:
        for ref, bbox, pins in bodies:
            for p in pins:
                if p != a and p != b and _pt_on(p, a, b, tol=0.01):
                    probs.append(f'{fn}: wire {u(_seg_box(a, b))} runs over pin of {ref} at ({p[0] / GRID:.1f},{p[1] / GRID:.1f})')
    return probs


# ----------------------------------------------------------------------------- ERC
def erc():
    out = '/tmp/oroc_v2_erc.json'
    r = subprocess.run(['kicad-cli', 'sch', 'erc', '--severity-all', '--format', 'json', '-o', out,
                        os.path.join(PROJECT_DIR, 'oroc_v2.kicad_sch')], capture_output=True, text=True)
    if r.returncode != 0 and not os.path.exists(out):
        return [f'kicad-cli erc failed: {r.stdout} {r.stderr}'], []
    d = json.load(open(out))
    errors, warnings = [], []
    for s in d['sheets']:
        for v in s['violations']:
            msg = f"{s['path']} {v['type']}: {v['description']} " + '; '.join(i.get('description', '') for i in v['items'])
            (errors if v['severity'] == 'error' else warnings).append(msg)
    return errors, warnings


# ----------------------------------------------------------------------------- netlist
NET_GROUPS = [
    # (expected net name or None, [(ref, pin), ...]) - every group must be a single net
    ('/Power and USB/BAT+', [('BT1', '1'), ('J1', '1'), ('Q1', '3'), ('R2', '1')]),
    ('/Power and USB/BAT_MID', [('Q1', '2'), ('Q2', '2'), ('R1', '1')]),
    ('/Power and USB/G_BAT', [('Q1', '1'), ('Q2', '1'), ('R1', '2'), ('Q4', '3')]),
    ('/Power and USB/X_BAT', [('Q4', '1'), ('R2', '2'), ('Q3', '3')]),
    (None, [('Q3', '1'), ('R3', '2'), ('R4', '1')]),
    ('VBAT', [('Q2', '3'), ('D1', '1'), ('C1', '1'), ('TP1', '1'), ('U1', '6'), ('U1', '5'), ('R18', '1')]),
    ('VBUS', [('J3', 'A4B9'), ('J3', 'B4A9'), ('D1', '2'), ('R3', '1'), ('U3', '5'), ('R10', '1'),
              ('U5', '8'), ('U5', '7'), ('C7', '1'), ('SW2', '4'), ('TP10', '1')]),
    ('GND', [('BT1', '2'), ('J1', '2'), ('Q3', '2'), ('Q4', '2'), ('R4', '2'), ('C1', '2'), ('U1', '4'), ('R5', '2'),
             ('R6', '2'), ('C2', '2'), ('TP3', '1'), ('U2', '1'), ('J3', 'A1B12'), ('J3', 'B1A12'), ('J3', '1'),
             ('J3', '4'), ('R7', '2'), ('R8', '2'), ('U3', '2'), ('U4', '3'), ('U4', '8'), ('R9', '2'), ('R11', '2'),
             ('SW2', '1'), ('U5', '2'), ('U6', '1'), ('U6', '2'), ('U6', '11'), ('U6', '13'), ('J4', '5'), ('R19', '2'),
             ('C21', '2'), ('U7', '8'), ('U7', '13'), ('U7', '77'), ('Q7', '2'), ('R20', '2'), ('J5', '2'), ('U8', '9'),
             ('C15', '1'), ('C19', '2'), ('C20', '2'), ('U9', '9'), ('J6', '8'), ('J6', '11'), ('J6', 'C5'), ('C16', '1'),
             ('U10', '3'), ('U10', '5'), ('U10', '6'), ('U11', '3'), ('Q8', '2'), ('R26', '2'), ('TP17', '1')]),
    (None, [('U1', '9'), ('R6', '1')]),
    (None, [('U1', '7'), ('R5', '1')]),
    (None, [('U1', '2'), ('L1', '1')]),
    ('/Power and USB/+3V8_BUCK', [('L1', '2'), ('U1', '3'), ('C2', '1'), ('J2', '1')]),
    ('+3V8', [('J2', '2'), ('TP2', '1'), ('U2', '3'), ('C3', '1'), ('U7', '34'), ('U7', '35'),
              ('C10', '1'), ('C11', '1'), ('C12', '1'), ('BZ1', '1'), ('D2', '1')]),
    ('+3.3V', [('U2', '2'), ('C4', '1'), ('TP4', '1'), ('SW3', '1'),
               ('U10', '2'), ('U10', '9'), ('U10', '10'), ('C17', '1'), ('U11', '1'), ('C18', '1')]),
    ('MCU_VCC', [('SW3', '2'), ('C8', '1'), ('C9', '1'), ('U6', '12'), ('J4', '1'), ('R16', '1'), ('R17', '1'),
                 ('U8', '15'), ('C20', '1'), ('R22', '1'), ('R23', '1')]),
    (None, [('J3', 'A5'), ('R7', '1')]),
    (None, [('J3', 'B5'), ('R8', '1')]),
    (None, [('J3', 'A6'), ('J3', 'B6'), ('U3', '1')]),
    (None, [('J3', 'A7'), ('J3', 'B7'), ('U3', '3')]),
    ('/Power and USB/USB0_D+', [('U3', '6'), ('U4', '1')]),
    ('/Power and USB/USB0_D-', [('U3', '4'), ('U4', '2')]),
    ('VBUS_DET', [('R10', '2'), ('R11', '1'), ('U6', '4')]),
    ('USB_SEL', [('U4', '10'), ('R9', '1'), ('SW2', '2'), ('U6', '3'), ('TP14', '1')]),
    ('+3V3_USB', [('U4', '9'), ('C5', '1'), ('SW2', '3'), ('U5', '6'), ('U5', '5'), ('R27', '1'), ('C6', '1')]),
    (None, [('U5', '9'), ('R27', '2')]),
    ('USB_VBUS', [('SW2', '5'), ('U7', '24')]),
    ('USB1_D+', [('U4', '7'), ('U5', '3')]),
    ('USB1_D-', [('U4', '6'), ('U5', '4')]),
    ('USB2_D+', [('U4', '5'), ('U7', '25')]),
    ('USB2_D-', [('U4', '4'), ('U7', '26')]),
    (None, [('U5', '21'), ('R12', '1')]),
    ('CC_USB_RX', [('R12', '2'), ('U6', '28')]),
    (None, [('U5', '20'), ('R13', '1')]),
    ('CC_USB_TX', [('R13', '2'), ('U6', '19')]),
    ('USB_RTS', [('U5', '19'), ('Q5', '2'), ('R15', '1')]),
    ('USB_DTR', [('U5', '23'), ('R14', '1'), ('Q6', '2')]),
    (None, [('R14', '2'), ('Q5', '1')]),
    (None, [('R15', '2'), ('Q6', '1')]),
    ('ccRESET', [('Q5', '3'), ('U6', '14'), ('R16', '2'), ('J4', '3')]),
    ('ccFLASH', [('Q6', '3'), ('U6', '22'), ('R17', '2')]),
    ('SWDIO', [('U6', '15'), ('J4', '2')]),
    ('SWDCK', [('U6', '16'), ('J4', '4')]),
    (None, [('U6', '21'), ('R18', '2'), ('R19', '1'), ('C21', '1')]),
    ('UART_TX', [('U6', '8'), ('U8', '14'), ('TP11', '1')]),
    ('UART_RX', [('U6', '7'), ('U8', '16'), ('TP5', '1')]),
    ('UART_RTS', [('U6', '5'), ('U8', '13')]),
    ('UART_CTS', [('U6', '20'), ('U8', '12')]),
    ('MODEM_DTR', [('U6', '23'), ('U8', '11')]),
    ('MODEM_STATUS', [('U6', '18'), ('U8', '10'), ('TP16', '1')]),
    ('MODEM_PWRKEY', [('U6', '17'), ('Q7', '1'), ('R20', '1'), ('TP15', '1')]),
    (None, [('Q7', '3'), ('U7', '39')]),
    ('M_TXD', [('U8', '1'), ('U7', '1')]),
    ('M_RXD', [('U8', '3'), ('U7', '2')]),
    ('M_RTS', [('U8', '4'), ('U7', '3')]),
    ('M_CTS', [('U8', '5'), ('U7', '4')]),
    ('M_DTR', [('U8', '6'), ('U7', '6')]),
    ('M_STATUS', [('U8', '7'), ('U7', '42')]),
    ('VDD_EXT', [('U7', '40'), ('U8', '2'), ('R28', '1'), ('C15', '2'), ('TP9', '1')]),
    (None, [('U8', '8'), ('R28', '2'), ('C19', '1')]),
    ('BOOT_CFG', [('U7', '20'), ('TP8', '1')]),
    (None, [('U7', '32'), ('R21', '1'), ('C13', '1')]),
    (None, [('R21', '2'), ('J5', '1'), ('C14', '1')]),
    (None, [('U7', '41'), ('TP7', '1')]),
    ('SIM_VDD', [('U7', '18'), ('U9', '1')]),
    ('SIM_DATA', [('U7', '15'), ('U9', '3')]),
    ('SIM_CLK', [('U7', '16'), ('U9', '4')]),
    ('SIM_RST', [('U7', '17'), ('U9', '2')]),
    (None, [('U9', '8'), ('J6', 'C1'), ('C16', '2')]),
    (None, [('U9', '7'), ('J6', 'C2')]),
    (None, [('U9', '5'), ('J6', 'C3')]),
    ('/MCU, modem, sensors/SIM_IO_F', [('U9', '6'), ('J6', 'C7')]),
    ('I2C_SDA', [('U10', '4'), ('R22', '2'), ('U6', '25'), ('TP13', '1')]),
    ('I2C_SCL', [('U10', '1'), ('R23', '2'), ('U6', '24'), ('TP12', '1')]),
    ('ACCEL_INT1', [('U10', '12'), ('U6', '26')]),
    ('ACCEL_INT2', [('U10', '11'), ('U6', '27')]),
    ('HALL_OUT', [('U11', '2'), ('U6', '6'), ('TP6', '1')]),
    ('BUZZER', [('U6', '9'), ('R25', '1')]),
    (None, [('R25', '2'), ('R26', '1'), ('Q8', '1')]),
    (None, [('BZ1', '2'), ('Q8', '3'), ('D2', '2')]),
]
# pins that must be unconnected (no-connect)
NC_PINS = [('U1', '1'), ('U1', '8'), ('J3', 'A8'), ('J3', 'B8'), ('SW2', '6'), ('U5', '18'), ('U5', '22'), ('U5', '24'),
           ('U6', '10'), ('U6', '29'), ('U6', '30'), ('J4', '6'), ('U7', '7'), ('U7', '5'), ('U7', '68'),
           ('J6', 'CD'), ('J6', 'C6')]


def netlist():
    out = '/tmp/oroc_v2.net'
    r = subprocess.run(['kicad-cli', 'sch', 'export', 'netlist', '-o', out, os.path.join(PROJECT_DIR, 'oroc_v2.kicad_sch')],
                       capture_output=True, text=True)
    if 'Failed' in r.stdout + r.stderr:
        return [f'netlist export failed: {r.stdout} {r.stderr}']
    # parse as s-expressions: KiCad 9 and 10 pretty-print the netlist differently
    doc = parse(open(out).read())
    node_net = {}
    net_nodes = {}
    for net in findall(find(doc, 'nets'), 'net'):
        name = find(net, 'name')[1]
        for node in findall(net, 'node'):
            key = (find(node, 'ref')[1], find(node, 'pin')[1])
            node_net[key] = name
            net_nodes.setdefault(name, []).append(key)
    probs = []
    used = {}
    for expect, nodes in NET_GROUPS:
        nets = {}
        for nd in nodes:
            nets.setdefault(node_net.get(nd, '<unconnected>'), []).append(nd)
        if len(nets) != 1:
            probs.append(f'net group {expect or nodes[0]} split: ' +
                         ' | '.join(f'{k}: {v}' for k, v in nets.items()))
            continue
        name = next(iter(nets))
        if expect is not None and name != expect:
            probs.append(f'net {expect} expected for {nodes[0]}, got {name}')
        if name in used and used[name] is not expect:
            probs.append(f'two groups ended up on the same net {name}')
        used[name] = expect
    for nd in NC_PINS:
        if nd in node_net and len(net_nodes.get(node_net[nd], [])) > 1:
            probs.append(f'{nd} should be unconnected but is on {node_net[nd]}')
    # a net with a single node is a dangling wire/label (ignore unconnected pins which KiCad names unconnected-)
    for name, nodes in net_nodes.items():
        if len(nodes) == 1 and not name.startswith('unconnected-'):
            probs.append(f'net {name} has a single node {nodes[0]}')
    return probs


# ----------------------------------------------------------------------------- export
def export_outputs():
    pdf = os.path.join(PROJECT_DIR, 'schematic.pdf')
    r = subprocess.run(['kicad-cli', 'sch', 'export', 'pdf', '-o', pdf, os.path.join(PROJECT_DIR, 'oroc_v2.kicad_sch')],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return [f'pdf export failed: {r.stdout} {r.stderr}']
    docs = os.path.join(PROJECT_DIR, 'docs')
    os.makedirs(docs, exist_ok=True)
    r = subprocess.run(['pdftoppm', '-png', '-r', '110', pdf, os.path.join(docs, 'schematic')], capture_output=True, text=True)
    if r.returncode != 0:
        return [f'pdftoppm failed: {r.stderr}']
    names = {'1': 'root', '2': 'power_usb', '3': 'mcu_modem'}
    for f in sorted(os.listdir(docs)):
        m = re.match(r'schematic-(\d+)\.png$', f)
        if m:
            os.replace(os.path.join(docs, f), os.path.join(docs, f'schematic-{names.get(m.group(1), m.group(1))}.png'))
    return []


def run(sheets, export=True):
    problems = []
    for s in sheets:
        problems += geometry(s)
    erc_err, erc_warn = erc()
    problems += erc_err
    problems += netlist()
    for p in problems:
        print('CHECK:', p)
    for w in erc_warn:
        print('ERC warning:', w)
    print(f'{len(problems)} problems, {len(erc_warn)} ERC warnings')
    if export:
        for p in export_outputs():
            print('EXPORT:', p)
            problems.append(p)
    return 1 if problems else 0
