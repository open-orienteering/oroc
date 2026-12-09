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
        if rot == 0:
            return (x, y - h, x + w, y - 0.1)
        if rot == 180:
            return (x - w, y - h, x, y - 0.1)
        if rot == 90:
            return (x - h, y - w, x - 0.1, y)
        return (x + 0.1, y, x + h, y + w)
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
    probs = []
    fn = sheet.filename
    items = []
    bodies = []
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

    for ref, box, _ in bodies:
        if box[0] < PAGE[0] or box[1] < PAGE[1] or box[2] > PAGE[2] or box[3] > PAGE[3]:
            probs.append(f'{fn}: {ref} body outside page {u(box)}')
    for kind, owner, box, _ in items:
        if box[0] < PAGE[0] or box[1] < PAGE[1] or box[2] > PAGE[2] or box[3] > PAGE[3]:
            probs.append(f'{fn}: {kind} {owner!r} outside page {u(box)}')
    for i in range(len(bodies)):
        for j in range(i + 1, len(bodies)):
            if _inter(bodies[i][1], bodies[j][1], pad=0.05):
                probs.append(f'{fn}: bodies overlap {bodies[i][0]} {u(bodies[i][1])} / {bodies[j][0]} {u(bodies[j][1])}')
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
                continue
            if _seg_hits_box(a, b, box, shrink=0.05):
                probs.append(f'{fn}: {kind} {owner!r} {u(box)} crossed by wire {u(_seg_box(a, b))}')
    for a, b in sheet.wires:
        for ref, bbox, pins in bodies:
            if a in pins or b in pins:
                continue
            if _seg_hits_box(a, b, bbox, shrink=0.3):
                probs.append(f'{fn}: wire {u(_seg_box(a, b))} passes through body of {ref} {u(bbox)}')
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
                probs.append(f'{fn}: wires cross without junction at ({x / GRID:.1f},{y / GRID:.1f})')
    for a, b in ws:
        for ref, bbox, pins in bodies:
            for p in pins:
                if p != a and p != b and _pt_on(p, a, b, tol=0.01):
                    probs.append(f'{fn}: wire {u(_seg_box(a, b))} runs over pin of {ref} at ({p[0] / GRID:.1f},{p[1] / GRID:.1f})')
    return probs


# ----------------------------------------------------------------------------- ERC
def erc():
    out = '/tmp/oroc_v3_erc.json'
    r = subprocess.run(['kicad-cli', 'sch', 'erc', '--severity-all', '--format', 'json', '-o', out,
                        os.path.join(PROJECT_DIR, 'oroc_v3.kicad_sch')], capture_output=True, text=True)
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
    ('/Power and USB/BAT+', [('BT1', '1'), ('J1', '1'), ('Q1', '3'), ('R2', '1')]),
    ('/Power and USB/BAT_MID', [('Q1', '2'), ('Q2', '2'), ('R1', '1')]),
    ('/Power and USB/G_BAT', [('Q1', '1'), ('Q2', '1'), ('R1', '2'), ('Q4', '3')]),
    ('/Power and USB/X_BAT', [('Q4', '1'), ('R2', '2'), ('Q3', '3')]),
    (None, [('Q3', '1'), ('R3', '2'), ('R4', '1')]),
    (None, [('R24', '2'), ('R3', '1')]),
    ('VBAT', [('Q2', '3'), ('D1', '1'), ('C1', '1'), ('TP1', '1'), ('U1', '6'), ('U1', '5'), ('R18', '1')]),
    ('VBUS', [('J3', 'A4B9'), ('J3', 'B4A9'), ('D1', '2'), ('R24', '1'), ('U3', '5'), ('R10', '1'),
              ('U12', '3'), ('C23', '1'), ('TP10', '1')]),
    ('GND', [('BT1', '2'), ('J1', '2'), ('Q3', '2'), ('Q4', '2'), ('R4', '2'), ('C1', '2'), ('U1', '4'), ('U1', '7'),
             ('R6', '2'), ('C2', '2'), ('TP3', '1'), ('U2', '1'), ('U12', '1'), ('C23', '2'), ('C24', '2'),
             ('J3', 'A1B12'), ('J3', 'B1A12'), ('J3', '1'), ('J3', '4'), ('R7', '2'), ('R8', '2'), ('U3', '2'),
             ('R11', '2'), ('U5', '3'), ('U5', '11'), ('C6', '2'), ('U6', '1'), ('U6', '2'), ('U6', '11'), ('U6', '13'),
             ('J4', '5'), ('R19', '2'), ('C21', '2'), ('U13', '4'), ('C25', '2'),
             ('Q12', '2'), ('R40', '2'), ('Q13', '2'), ('R43', '2'), ('C10', '2'), ('C26', '2'), ('C27', '2'), ('C28', '2'),
             ('C11', '2'), ('C12', '2'), ('U7', '8'), ('U7', '13'), ('U7', '77'), ('Q7', '2'), ('R20', '2'), ('J5', '2'),
             ('R31', '2'), ('R33', '2'), ('Q10', '2'), ('U9', '2'), ('J6', '8'), ('J6', '11'), ('J6', 'C5'), ('C16', '1'),
             ('U10', '5'), ('U10', '6'), ('U11', '3'), ('Q8', '2'), ('R26', '2'), ('TP17', '1')]),
    (None, [('R5', '2'), ('R9', '1')]),
    (None, [('U1', '9'), ('R9', '2'), ('R6', '1')]),
    (None, [('U1', '2'), ('L1', '1')]),
    ('/Power and USB/+3V8_BUCK', [('L1', '2'), ('U1', '3'), ('C2', '1'), ('R5', '1'), ('J2', '1'), ('JP1', '1')]),
    ('+3V8', [('J2', '2'), ('JP1', '2'), ('TP2', '1'), ('U2', '3'), ('C3', '1'), ('Q11', '2'), ('R38', '1'), ('C22', '1'),
              ('C29', '1'), ('BZ1', '1'), ('D2', '1')]),
    ('VBAT_MODEM', [('Q11', '3'), ('C10', '1'), ('C26', '1'), ('C27', '1'), ('C28', '1'),
                    ('C11', '1'), ('C12', '1'), ('U7', '34'), ('U7', '35'), ('R27', '1')]),
    (None, [('R27', '2'), ('Q13', '3')]),
    ('+3.3V', [('U2', '2'), ('C4', '1'), ('TP4', '1'), ('U6', '12'), ('C8', '1'), ('C9', '1'), ('J4', '1'),
               ('R16', '1'), ('R17', '1'), ('U13', '8'), ('C25', '1'), ('R29', '1'), ('R41', '1'),
               ('R35', '1'), ('R37', '1'), ('R22', '1'), ('R23', '1'),
               ('U10', '2'), ('U10', '3'), ('U10', '9'), ('U10', '10'), ('C17', '1'), ('U11', '1'), ('C18', '1')]),
    ('+3V3_USB', [('U12', '2'), ('C24', '1'), ('U5', '7'), ('U5', '10'), ('C6', '1')]),
    (None, [('J3', 'A5'), ('R7', '1')]),
    (None, [('J3', 'B5'), ('R8', '1')]),
    ('USB1_D+', [('J3', 'A6'), ('J3', 'B6'), ('U3', '1'), ('U5', '1')]),
    ('USB1_D-', [('J3', 'A7'), ('J3', 'B7'), ('U3', '3'), ('U5', '2')]),
    ('VBUS_DET', [('R10', '2'), ('R11', '1'), ('U6', '4')]),
    (None, [('U5', '8'), ('R12', '1')]),
    ('CC_USB_RX', [('R12', '2'), ('U6', '28')]),
    (None, [('U5', '9'), ('R13', '1')]),
    ('CC_USB_TX', [('R13', '2'), ('U6', '19')]),
    ('USB_RTS', [('U5', '6'), ('Q5', '2'), ('R15', '1')]),
    ('USB_DTR', [('U5', '4'), ('R14', '1'), ('Q6', '2')]),
    (None, [('R14', '2'), ('Q5', '1')]),
    (None, [('R15', '2'), ('Q6', '1')]),
    ('ccRESET', [('Q5', '3'), ('U6', '14'), ('R16', '2'), ('J4', '3')]),
    ('ccFLASH', [('Q6', '3'), ('U6', '22'), ('R17', '2')]),
    ('SWDIO', [('U6', '15'), ('J4', '2')]),
    ('SWDCK', [('U6', '16'), ('J4', '4')]),
    (None, [('U6', '21'), ('R18', '2'), ('R19', '1'), ('C21', '1')]),
    ('FLASH_CS', [('U6', '29'), ('U13', '1'), ('R29', '2')]),
    ('FLASH_SCLK', [('U6', '5'), ('U13', '6')]),
    ('FLASH_MOSI', [('U6', '18'), ('U13', '5')]),
    ('FLASH_MISO', [('U6', '20'), ('U13', '2')]),
    (None, [('U13', '3'), ('U13', '7'), ('R41', '2')]),
    ('MODEM_EN', [('U6', '10'), ('Q12', '1'), ('R40', '1'), ('TP14', '1')]),
    (None, [('Q11', '1'), ('R38', '2'), ('C22', '2'), ('C29', '2'), ('R39', '1')]),
    (None, [('R39', '2'), ('Q12', '3')]),
    ('MODEM_DISCH', [('U6', '30'), ('Q13', '1'), ('R43', '1')]),
    ('UART_TX', [('U6', '8'), ('R30', '1'), ('TP11', '1')]),
    ('UART_RX', [('U6', '7'), ('Q9', '3'), ('R35', '2'), ('TP5', '1')]),
    ('MODEM_DTR', [('U6', '23'), ('R32', '1')]),
    ('MODEM_STATUS_N', [('U6', '3'), ('Q10', '3'), ('R37', '2'), ('TP16', '1')]),
    ('MODEM_PWRKEY', [('U6', '17'), ('Q7', '1'), ('R20', '1'), ('TP15', '1')]),
    (None, [('Q7', '3'), ('U7', '39')]),
    ('M_TXD', [('U7', '1'), ('Q9', '2')]),
    ('M_RXD', [('U7', '2'), ('R30', '2'), ('R31', '1')]),
    ('M_DTR', [('U7', '6'), ('R32', '2'), ('R33', '1')]),
    ('VDD_EXT', [('U7', '40'), ('R34', '1'), ('R36', '1'), ('TP9', '1')]),
    (None, [('R34', '2'), ('Q9', '1')]),
    (None, [('R36', '2'), ('Q10', '1')]),
    (None, [('U7', '32'), ('C15', '1'), ('C13', '1')]),
    (None, [('C15', '2'), ('J5', '1'), ('C14', '1')]),
    (None, [('U7', '41'), ('TP7', '1')]),
    (None, [('U7', '83'), ('TP8', '1')]),
    (None, [('U7', '25'), ('TP18', '1')]),
    (None, [('U7', '26'), ('TP19', '1')]),
    ('M_USB_VBUS', [('U7', '24'), ('TP20', '1')]),
    ('M_BOOT_CFG', [('U7', '82'), ('TP21', '1')]),
    ('M_DBG_TXD', [('U7', '85'), ('TP22', '1')]),
    ('SIM_VDD', [('U7', '18'), ('U9', '5'), ('J6', 'C1'), ('C16', '2')]),
    ('SIM_RST', [('U7', '17'), ('U9', '1'), ('J6', 'C2')]),
    ('SIM_CLK', [('U7', '16'), ('U9', '3'), ('J6', 'C3')]),
    ('SIM_DATA', [('U7', '15'), ('U9', '4'), ('J6', 'C7')]),
    ('I2C_SDA', [('U10', '4'), ('R22', '2'), ('R45', '2'), ('TP13', '1')]),
    ('I2C_SCL', [('U10', '1'), ('R23', '2'), ('R44', '2'), ('TP12', '1')]),
    ('MCU_SDA', [('U6', '25'), ('R45', '1')]),
    ('MCU_SCL', [('U6', '24'), ('R44', '1')]),
    ('ACCEL_INT1', [('U10', '12'), ('U6', '26')]),
    ('ACCEL_INT2', [('U10', '11'), ('U6', '27')]),
    ('HALL_OUT', [('U11', '2'), ('U6', '6'), ('TP6', '1')]),
    ('BUZZER', [('U6', '9'), ('C30', '1')]),
    (None, [('C30', '2'), ('R26', '1'), ('Q8', '1')]),
    (None, [('BZ1', '2'), ('Q8', '3'), ('D2', '2')]),
]

NC_PINS = [('U1', '1'), ('U1', '8'), ('J3', 'A8'), ('J3', 'B8'), ('U3', '4'), ('U3', '6'), ('U5', '5'),
           ('J4', '6'), ('U7', '3'), ('U7', '4'), ('U7', '38'), ('U7', '42'),
           ('U7', '14'), ('U7', '64'), ('U7', '65'), ('U9', '6'), ('J6', 'CD'), ('J6', 'C6')]


def netlist():
    out = '/tmp/oroc_v3.net'
    r = subprocess.run(['kicad-cli', 'sch', 'export', 'netlist', '-o', out, os.path.join(PROJECT_DIR, 'oroc_v3.kicad_sch')],
                       capture_output=True, text=True)
    if 'Failed' in r.stdout + r.stderr:
        return [f'netlist export failed: {r.stdout} {r.stderr}']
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
    for name, nodes in net_nodes.items():
        if len(nodes) == 1 and not name.startswith('unconnected-'):
            probs.append(f'net {name} has a single node {nodes[0]}')
    return probs


# ----------------------------------------------------------------------------- export
def export_outputs():
    pdf = os.path.join(PROJECT_DIR, 'schematic.pdf')
    r = subprocess.run(['kicad-cli', 'sch', 'export', 'pdf', '-o', pdf, os.path.join(PROJECT_DIR, 'oroc_v3.kicad_sch')],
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
