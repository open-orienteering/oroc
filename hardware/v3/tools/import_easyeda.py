#!/usr/bin/env python3
"""Build the project-local libraries so oroc_v3 has no dependency on global KiCad user libs.

Writes:
  oroc_v3.kicad_sym   hand-made symbols + copies of the EasyEDA symbols we use
  oroc_v3.pretty/     footprints copied from the global EasyEDA.pretty (3D model paths rewritten)
  oroc_v3.3dshapes/   3D models for those footprints (where available)
  fp-lib-table        project footprint lib table
  sym-lib-table       project symbol lib table

The global EasyEDA libs (created by easyeda2kicad) are only needed when running
this script. The outputs are committed; the schematic generator only reads them.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJ = HERE.parent
sys.path.insert(0, str(HERE / 'schgen'))
from sexp import parse, dump, find, findall, Sym  # noqa: E402

SRC_SYM = Path.home() / '.local/share/kicad/9.0/EasyEDA.kicad_sym'
SRC_FP = Path.home() / '.local/share/kicad/9.0/EasyEDA.pretty'
SRC_3D = Path.home() / '.local/share/kicad/9.0/EasyEDA.3dshapes'

# EasyEDA symbols copied verbatim (pin geometry is grid friendly)
COPY_SYMBOLS = ['RF-BM-2340B1', 'TPS62902RPJR', 'SMN-303', 'BH-123A-A5BJ004']
HIDE_PIN_NAMES = {'BH-123A-A5BJ004'}

# footprints referenced by the design
FOOTPRINTS = [
    'BAT-TH_BH-123A-A5BJ004',
    'BUZ-SMD_4P-L8.5-W8.5-P8.50-BR',
    'COMM-SMD_30P-L22.5-W15.6-P1.27_RF-BM-2340B1',
    'COMM-SMD_L17.6-W15.7_A7683E',
    'ESOP-10_L4.9-W3.9-P1.00-LS6.2-BL-EP',
    'SIM-SMD_SMN-303',
    'SOP-8_L4.9-W3.9-P1.27-LS6.0-BL',
    'SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BL-1',
    'USB-C_SMD-TYPE-C-31-M-12_1',
    'VQFN-HR-9_L2.0-W1.5-P0.50-TL',
]

# LCSC ids used to fetch any missing 3D models via easyeda2kicad
LCSC_FOR_3D = {
    'COMM-SMD_L17.6-W15.7_A7683E': 'C20617360',
    'ESOP-10_L4.9-W3.9-P1.00-LS6.2-BL-EP': 'C968586',
    'SOP-8_L4.9-W3.9-P1.27-LS6.0-BL': 'C559216',
    'SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BL-1': 'C7420376',
    'USB-C_SMD-TYPE-C-31-M-12_1': 'C165948',
    'VQFN-HR-9_L2.0-W1.5-P0.50-TL': 'C2870154',
    'BAT-TH_BH-123A-A5BJ004': 'C48687357',      # no model on EasyEDA -> placeholder box below
}

# KiCad-library footprints copied into the project with the model of the actual LCSC part
LIB_COPIES = {
    'U.FL_KH-IPEX-K501-29': ('/usr/share/kicad/footprints/Connector_Coaxial.pretty/'
                             'U.FL_Molex_MCRF_73412-0110_Vertical.kicad_mod', 'ANT-SMD_KH-IPEX-K501-29', 'C411563'),
}

# Footprints without any model anywhere: (name, (x0, y0, x1, y1) body outline in mm, height mm)
PLACEHOLDER_BOXES = {
    'BAT-TH_BH-123A-A5BJ004': ((-21.4, -18.2, 21.5, 18.2), 17.0),    # 2x CR123A holder body
}

# Reduced stencil apertures: the nine 2.5x3.0 mm inner GND pads (69..77) of A7683E get 64% paste
# area (-0.1 ratio per side) so solder volume under the module does not lift the outer pads.
PASTE_MARGIN = {
    'COMM-SMD_L17.6-W15.7_A7683E': (tuple(str(n) for n in range(69, 78)), -0.1),
}

DROP_SILK_TEXT = {}


def drop_silk_text(text, name):
    for label in DROP_SILK_TEXT.get(name, ()):
        text = re.sub(r'\n\t\(fp_text user "%s"\n(?:(?!\n\t\(fp_text ).)*?\n\t\)' % re.escape(label), '', text, count=1, flags=re.S)
    return text


def apply_paste_margin(text, name):
    if name not in PASTE_MARGIN:
        return text
    pads, ratio = PASTE_MARGIN[name]

    def fix(m):
        body = m.group(0)
        if '(solder_paste_margin_ratio' in body:
            body = re.sub(r'\(solder_paste_margin_ratio [^)]*\)', '(solder_paste_margin_ratio %s)' % ratio, body)
        else:
            body = re.sub(r'(\n(\s*)\(layers [^\n]*\))', r'\1\n\2(solder_paste_margin_ratio %s)' % ratio, body, count=1)
        return body
    for num in pads:
        text = re.sub(r'\(pad "%s" [^\n]*\n(?:(?!\n\t\(pad ).)*?\n\t\)' % re.escape(num), fix, text, count=1, flags=re.S)
    return text


# ----------------------------------------------------------------------------- hand symbols
def pin(t, x, y, ang, name, number, hide=False, length=2.54):
    h = ' hide' if hide else ''
    return (f'    (pin {t} line (at {x:g} {y:g} {ang}) (length {length:g}){h}\n'
            f'      (name "{name}" (effects (font (size 1.27 1.27))))\n'
            f'      (number "{number}" (effects (font (size 1.27 1.27))))\n'
            f'    )\n')


def header(name, ref_prefix, value, fp, ds, desc, lcsc, ref_at, val_at, hide_pin_names=False, power=False):
    pn = '(pin_names (offset 0) (hide yes))' if hide_pin_names else '(pin_names (offset 1.016))'
    pw = '    (power)\n    (pin_numbers (hide yes))\n' if power else ''
    ref_hide = ' (hide yes)' if power else ''
    out = f'  (symbol "{name}"\n{pw}    {pn}\n    (exclude_from_sim no) (in_bom yes) (on_board yes)\n'
    out += f'    (property "Reference" "{ref_prefix}" (at {ref_at[0]:g} {ref_at[1]:g} 0) (effects (font (size 1.27 1.27)){ref_hide}))\n'
    out += f'    (property "Value" "{value}" (at {val_at[0]:g} {val_at[1]:g} 0) (effects (font (size 1.27 1.27))))\n'
    out += f'    (property "Footprint" "{fp}" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))\n'
    out += f'    (property "Datasheet" "{ds}" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))\n'
    out += f'    (property "Description" "{desc}" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))\n'
    if lcsc:
        out += f'    (property "LCSC" "{lcsc}" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))\n'
    return out


def rect(x1, y1, x2, y2, fill='background'):
    return f'      (rectangle (start {x1:g} {y1:g}) (end {x2:g} {y2:g}) (stroke (width 0.254) (type default)) (fill (type {fill})))\n'


def a7683e():
    """SIMCom A7683E LTE Cat-1 bis (B1/3/5/7/8/20/28), 85-pad LGA 17.6x15.7 mm (C20617360)."""
    LEFT = [
        (25.40, '34', 'VBAT', 'power_in'), (22.86, '35', 'VBAT', 'power_in'),
        (17.78, '39', 'PWRKEY', 'input'), (15.24, '83', 'RESET', 'input'),
        (10.16, '1', 'UART1_TXD', 'output'), (7.62, '2', 'UART1_RXD', 'input'),
        (5.08, '3', 'UART1_RTS', 'input'), (2.54, '4', 'UART1_CTS', 'output'),
        (0.00, '6', 'DTR', 'input'),
        (-5.08, '24', 'USB_VBUS', 'input'), (-7.62, '25', 'USB_DP', 'bidirectional'),
        (-10.16, '26', 'USB_DM', 'bidirectional'),
        (-15.24, '38', 'ADC', 'input'),
    ]
    RIGHT = [
        (25.40, '32', 'ANT_MAIN', 'passive'),
        (17.78, '40', 'VDD_EXT', 'power_out'),
        (15.24, '41', 'NETLIGHT', 'output'),
        (12.70, '42', 'STATUS', 'output'),
        (5.08, '18', 'SIM1_VDD', 'power_out'),
        (2.54, '15', 'SIM1_DATA', 'bidirectional'),
        (0.00, '16', 'SIM1_CLK', 'output'),
        (-2.54, '17', 'SIM1_RST', 'output'),
        (-5.08, '14', 'SIM1_DET', 'input'),
        (-10.16, '65', 'I2C_SCL', 'bidirectional'),
        (-12.70, '64', 'I2C_SDA', 'bidirectional'),
    ]
    GND = ['8', '13', '19', '21', '27', '30', '31', '33', '36', '37', '45', '63', '66', '67',
           '69', '70', '71', '72', '73', '74', '75', '76', '77']
    # Remaining unused audio/UART3/SIM2/GPIO/debug/NC pads hidden as no_connect so ERC is clean
    NC = ['5', '7', '9', '10', '11', '12', '20', '22', '23', '28', '29', '43', '44',
          '46', '47', '48', '49', '50', '51', '52', '53', '54', '55', '56', '57', '58',
          '59', '60', '61', '62', '68', '78', '79', '80', '81', '82', '84', '85']
    HW, HT, HB, PL = 15.24, 27.94, -17.78, 5.08
    out = header('A7683E', 'U', 'A7683E', 'oroc_v3:COMM-SMD_L17.6-W15.7_A7683E',
                 'https://en.simcom.com/product/A7683E.html',
                 'SIMCom A7683E LTE Cat-1 bis (B1/3/5/7/8/20/28), VBAT 3.4-4.2 V, 1.8 V I/O, LGA 17.6x15.7 mm',
                 'C20617360', (-HW, HT + 2.54), (-HW, HB - 2.54))
    out += '    (symbol "A7683E_0_1"\n' + rect(-HW, HT, HW, HB) + '    )\n    (symbol "A7683E_1_1"\n'
    for y, n, name, t in LEFT:
        out += pin(t, -(HW + PL), y, 0, name, n, length=PL)
    for y, n, name, t in RIGHT:
        out += pin(t, HW + PL, y, 180, name, n, length=PL)
    for i, n in enumerate(GND):
        out += pin('power_in', 0, HB - PL, 90, 'GND', n, hide=(i > 0), length=PL)
    for n in NC:
        out += pin('no_connect', 0, HT + PL, 270, 'NC', n, hide=True, length=PL)
    return out + '    )\n  )\n'


def ch340k():
    """WCH CH340K crystal-less USB-UART bridge with DTR#/RTS# and anti-backfeed I/O, ESOP-10 (C968586)."""
    HW, HT, HB, PL = 10.16, 10.16, -10.16, 5.08
    out = header('CH340K', 'U', 'CH340K', 'oroc_v3:ESOP-10_L4.9-W3.9-P1.00-LS6.2-BL-EP',
                 'https://www.wch-ic.com/products/CH340.html',
                 'USB-UART bridge, crystal-less, DTR#/RTS#, anti-backfeed IO, ESOP-10', 'C968586',
                 (-HW, HT + 2.54), (-HW, HB - 2.54))
    out += '    (symbol "CH340K_0_1"\n' + rect(-HW, HT, HW, HB) + '    )\n    (symbol "CH340K_1_1"\n'
    # Top power pins (VCC=7, V3=10 tied together for 3.3V operation)
    out += pin('power_in', -2.54, HT + PL, 270, 'VCC', '7', length=PL)
    out += pin('power_in', 2.54, HT + PL, 270, 'V3', '10', length=PL)
    # Left: USB pair
    out += pin('bidirectional', -(HW + PL), 2.54, 0, 'UD+', '1', length=PL)
    out += pin('bidirectional', -(HW + PL), 0.00, 0, 'UD-', '2', length=PL)
    # Right: UART + modem control
    out += pin('output', HW + PL, 5.08, 180, 'TXD', '8', length=PL)
    out += pin('input', HW + PL, 2.54, 180, 'RXD', '9', length=PL)
    out += pin('output', HW + PL, -2.54, 180, 'RTS#', '6', length=PL)
    out += pin('output', HW + PL, -5.08, 180, 'DTR#', '4', length=PL)
    out += pin('input', HW + PL, -7.62, 180, 'CTS#', '5', length=PL)
    # Bottom: GND (pin 3 + exposed pad 11)
    out += pin('power_in', 0, HB - PL, 90, 'GND', '3', length=PL)
    out += pin('power_in', 0, HB - PL, 90, 'GND', '11', hide=True, length=PL)
    return out + '    )\n  )\n'


def srv05_4():
    """SRV05-4 4-channel low-capacitance TVS/ESD array, SOT-23-6L (C7420376, Preferred)."""
    HW, HT, HB, PL = 7.62, 7.62, -7.62, 2.54
    out = header('SRV05-4', 'U', 'SRV05-4', 'oroc_v3:SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BL-1',
                 'https://www.lcsc.com/product-detail/C7420376.html',
                 '4-ch low-capacitance ESD TVS array, 5V, SOT-23-6L', 'C7420376',
                 (-HW, HT + 2.54), (-HW, HB - 2.54))
    out += '    (symbol "SRV05-4_0_1"\n' + rect(-HW, HT, HW, HB) + '    )\n    (symbol "SRV05-4_1_1"\n'
    out += pin('passive', -(HW + PL), 2.54, 0, 'IO1', '1', length=PL)
    out += pin('passive', -(HW + PL), -2.54, 0, 'IO2', '3', length=PL)
    out += pin('passive', HW + PL, 2.54, 180, 'IO4', '6', length=PL)
    out += pin('passive', HW + PL, -2.54, 180, 'IO3', '4', length=PL)
    out += pin('power_in', 0, HT + PL, 270, 'VCC', '5', length=PL)
    out += pin('power_in', 0, HB - PL, 90, 'GND', '2', length=PL)
    return out + '    )\n  )\n'


def p25q16h():
    """Puya P25Q16H-SSH-IR 16 Mbit (2 MB) SPI NOR flash, SOP-8, <1 uA DPD (C559216)."""
    HW, HT, HB, PL = 10.16, 10.16, -10.16, 5.08
    out = header('P25Q16H', 'U', 'P25Q16H', 'oroc_v3:SOP-8_L4.9-W3.9-P1.27-LS6.0-BL',
                 'https://www.lcsc.com/product-detail/C559216.html',
                 '16 Mbit (2 MB) SPI NOR flash, 2.3-3.6 V, <1 uA deep power-down, SOP-8', 'C559216',
                 (-HW, HT + 2.54), (-HW, HB - 2.54))
    out += '    (symbol "P25Q16H_0_1"\n' + rect(-HW, HT, HW, HB) + '    )\n    (symbol "P25Q16H_1_1"\n'
    out += pin('input', -(HW + PL), 5.08, 0, 'CS#', '1', length=PL)
    out += pin('input', -(HW + PL), 2.54, 0, 'SCLK', '6', length=PL)
    out += pin('input', -(HW + PL), 0.00, 0, 'SI', '5', length=PL)
    out += pin('output', -(HW + PL), -2.54, 0, 'SO', '2', length=PL)
    out += pin('input', HW + PL, 2.54, 180, 'WP#', '3', length=PL)
    out += pin('input', HW + PL, -2.54, 180, 'HOLD#', '7', length=PL)
    out += pin('power_in', 0, HT + PL, 270, 'VCC', '8', length=PL)
    out += pin('power_in', 0, HB - PL, 90, 'GND', '4', length=PL)
    return out + '    )\n  )\n'


def drv5032():
    out = header('DRV5032FA', 'U', 'DRV5032FA', 'Package_TO_SOT_SMD:SOT-23',
                 'https://www.ti.com/lit/ds/symlink/drv5032.pdf',
                 'Omnipolar Hall switch, 20 Hz sampling, 1.3 uA, push-pull, 1.65-5.5 V, SOT-23', 'C140921',
                 (2.54, 12.7), (2.54, 10.16))
    out += '    (symbol "DRV5032FA_0_1"\n' + rect(-5.08, 7.62, 5.08, -7.62) + '    )\n    (symbol "DRV5032FA_1_1"\n'
    out += pin('power_in', -2.54, 10.16, 270, 'VCC', '1')
    out += pin('output', 7.62, 0, 180, 'OUT', '2')
    out += pin('power_in', -2.54, -10.16, 90, 'GND', '3')
    return out + '    )\n  )\n'


def type_c_16p():
    out = header('TYPE_C_16P', 'J', 'TYPE-C-31-M-12', 'oroc_v3:USB-C_SMD-TYPE-C-31-M-12_1', '~',
                 'USB-C receptacle USB 2.0 16P (TYPE-C-31-M-12)', 'C165948', (0, 17.78), (0, -33.02))
    out += '    (symbol "TYPE_C_16P_0_1"\n' + rect(-10.16, 15.24, 10.16, -30.48) + '    )\n    (symbol "TYPE_C_16P_1_1"\n'
    for y, n, name, t in [(12.7, 'A4B9', 'VBUS', 'passive'), (10.16, 'B4A9', 'VBUS', 'passive'),
                          (5.08, 'A5', 'CC1', 'bidirectional'), (2.54, 'B5', 'CC2', 'bidirectional'),
                          (-2.54, 'A6', 'D+', 'bidirectional'), (-5.08, 'B6', 'D+', 'bidirectional'),
                          (-10.16, 'A7', 'D-', 'bidirectional'), (-12.7, 'B7', 'D-', 'bidirectional'),
                          (-17.78, 'A8', 'SBU1', 'bidirectional'), (-20.32, 'B8', 'SBU2', 'bidirectional')]:
        out += pin(t, 15.24, y, 180, name, n, length=5.08)
    for i, (n, name) in enumerate([('A1B12', 'GND'), ('B1A12', 'GND'), ('1', 'SHIELD'), ('2', 'SHIELD'), ('3', 'SHIELD'), ('4', 'SHIELD')]):
        out += pin('passive', -7.62 + i * 2.54, -35.56, 90, name, n, length=5.08)
    return out + '    )\n  )\n'


def buzzer():
    out = header('MLT-8530', 'BZ', 'MLT-8530', 'oroc_v3:BUZ-SMD_4P-L8.5-W8.5-P8.50-BR',
                 'https://lcsc.com/product-detail/Buzzers_MLT-8530_C94599.html',
                 'Magnetic buzzer 3 V, 8.5x8.5 mm SMD', 'C94599', (5.08, 2.54), (5.08, -2.54))
    out += '    (symbol "MLT-8530_0_1"\n'
    out += rect(-1.27, 1.778, 1.27, -1.778, fill='none')
    out += '      (polyline (pts (xy 1.27 1.778) (xy 3.556 3.81) (xy 3.556 -3.81) (xy 1.27 -1.778)) (stroke (width 0) (type default)) (fill (type none)))\n'
    out += '    )\n    (symbol "MLT-8530_1_1"\n'
    out += pin('passive', 0, 5.08, 270, '+', '1', length=2.54)
    out += pin('passive', 0, -5.08, 90, '-', '2', length=2.54)
    out += pin('free', -5.08, 1.27, 0, 'M', '3', hide=True, length=2.54)
    out += pin('free', -5.08, -1.27, 0, 'M', '4', hide=True, length=2.54)
    return out + '    )\n  )\n'


def power_3v8():
    out = header('+3V8', '#PWR', '+3V8', '', '', 'Power symbol creates a global label with name \\"+3V8\\"', '',
                 (0, -3.81), (0, 3.556), hide_pin_names=True, power=True)
    out += '    (symbol "+3V8_0_1"\n'
    out += '      (polyline (pts (xy -0.762 1.27) (xy 0 2.54)) (stroke (width 0) (type default)) (fill (type none)))\n'
    out += '      (polyline (pts (xy 0 0) (xy 0 2.54)) (stroke (width 0) (type default)) (fill (type none)))\n'
    out += '      (polyline (pts (xy 0 2.54) (xy 0.762 1.27)) (stroke (width 0) (type default)) (fill (type none)))\n'
    out += '    )\n    (symbol "+3V8_1_1"\n'
    out += pin('power_in', 0, 0, 90, '+3V8', '1', hide=True, length=0)
    return out + '    )\n  )\n'


def power_named(name):
    return power_3v8().replace('+3V8', name)


# ----------------------------------------------------------------------------- EasyEDA copies
def copy_symbols():
    lib = parse(SRC_SYM.read_text())
    out = []
    for s in findall(lib, 'symbol'):
        if s[1] not in COPY_SYMBOLS:
            continue
        for p in findall(s, 'property'):
            if p[1] == 'Footprint':
                p[2] = p[2].replace('EasyEDA:', 'oroc_v3:')
            if p[1] == 'LCSC Part':
                p[1] = 'LCSC'
        if s[1] in HIDE_PIN_NAMES:
            s.insert(2, [Sym('pin_names'), [Sym('offset'), Sym('0')], [Sym('hide'), Sym('yes')]])
        for x in list(s):
            if isinstance(x, list) and x and x[0] == 'embedded_fonts':
                s.remove(x)
        out.append(dump(s, 1).rstrip('\n'))
    missing = set(COPY_SYMBOLS) - {s[1] for s in findall(lib, 'symbol')}
    if missing:
        sys.exit(f'missing in {SRC_SYM}: {missing}')
    return '\n'.join('  ' + t for t in out) + '\n'


def write_symbols():
    text = '(kicad_symbol_lib (version 20241209) (generator "oroc_v3_tools") (generator_version "9.0")\n'
    text += a7683e() + ch340k() + srv05_4() + p25q16h() + type_c_16p() + buzzer() + drv5032()
    text += power_3v8() + power_named('+3V3_USB') + power_named('VBAT') + power_named('VBAT_MODEM')
    text += copy_symbols()
    text += ')\n'
    (PROJ / 'oroc_v3.kicad_sym').write_text(text)
    print('wrote oroc_v3.kicad_sym')


FETCH_3D = '''
import sys
from easyeda2kicad.easyeda import easyeda_api
_init = easyeda_api.EasyedaApi.__init__
def patched(self):
    _init(self)
    self.headers["User-Agent"] = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
easyeda2kicad.easyeda.easyeda_api.EasyedaApi.__init__ = patched
from easyeda2kicad.__main__ import main
sys.exit(main(["--3d", "--lcsc_id=" + sys.argv[1], "--output", sys.argv[2]]))
'''


def _model_stem(text):
    m = re.search(r'\(model "([^"]+)"', text)
    return os.path.splitext(os.path.basename(m.group(1)))[0] if m else None


def fetch_3d_model(stem, lcsc):
    SRC_3D.mkdir(parents=True, exist_ok=True)
    if (SRC_3D / f'{stem}.wrl').exists():
        return True
    print(f'  fetching 3D model {stem} ({lcsc}) ...')
    r = subprocess.run([sys.executable, '-c', FETCH_3D, lcsc, str(SRC_3D.with_suffix(''))],
                       capture_output=True, text=True)
    if r.returncode != 0 or not (SRC_3D / f'{stem}.wrl').exists():
        print(f'  WARNING: no 3D model fetched for {stem}: {(r.stderr or r.stdout).strip().splitlines()[-1:]}')
        return False
    return True


def fetch_3d_models():
    for name, lcsc in LCSC_FOR_3D.items():
        if name in PLACEHOLDER_BOXES:
            continue
        fetch_3d_model(_model_stem((SRC_FP / f'{name}.kicad_mod').read_text()) or name, lcsc)


def write_lib_copies(dst, d3):
    for name, (lib_path, stem, lcsc) in LIB_COPIES.items():
        text = Path(lib_path).read_text()
        text = re.sub(r'^\(footprint "[^"]+"', f'(footprint "{name}"', text, count=1)
        text = re.sub(r'\(descr "([^"]*)"', lambda m: f'(descr "{m.group(1)} -- KH IPEX K501-29 ({lcsc}), 3D model from EasyEDA"', text, count=1)
        if fetch_3d_model(stem, lcsc):
            for ext in ('.wrl', '.step'):
                if (SRC_3D / f'{stem}{ext}').exists():
                    shutil.copy(SRC_3D / f'{stem}{ext}', d3 / f'{stem}{ext}')
            text = re.sub(r'\(model "[^"]+"', f'(model "${{KIPRJMOD}}/oroc_v3.3dshapes/{stem}.wrl"', text, count=1)
        (dst / f'{name}.kicad_mod').write_text(text)
        print(f'  {name}: copied from {os.path.basename(lib_path)} with model {stem}')


TEST_PIN = 'TestPin_1x01_P2.54mm'


def write_test_pin(dst):
    text = f'''(footprint "{TEST_PIN}"
	(version 20241229)
	(generator "pcbnew")
	(generator_version "9.0")
	(layer "F.Cu")
	(descr "Test pin: one 2.54 mm pin header position, 1.0 mm hole, not fitted (probe the hole or solder a pin in)")
	(tags "test point pin header 2.54mm")
	(property "Reference" "REF**" (at 0 -1.9 0) (layer "F.SilkS")
		(effects (font (size 0.8 0.8) (thickness 0.12))))
	(property "Value" "VAL**" (at 0 1.9 0) (layer "F.Fab")
		(effects (font (size 0.8 0.8) (thickness 0.12))))
	(property "Datasheet" "" (at 0 0 0) (layer "F.Fab") (hide yes)
		(effects (font (size 1.27 1.27) (thickness 0.15))))
	(property "Description" "" (at 0 0 0) (layer "F.Fab") (hide yes)
		(effects (font (size 1.27 1.27) (thickness 0.15))))
	(attr through_hole exclude_from_pos_files exclude_from_bom)
	(fp_circle (center 0 0) (end 1.1 0) (stroke (width 0.12) (type solid)) (fill no) (layer "F.SilkS"))
	(fp_rect (start -1.27 -1.27) (end 1.27 1.27) (stroke (width 0.1) (type solid)) (fill no) (layer "F.Fab"))
	(fp_rect (start -1.27 -1.27) (end 1.27 1.27) (stroke (width 0.05) (type solid)) (fill no) (layer "F.CrtYd"))
	(pad "1" thru_hole circle (at 0 0) (size 1.7 1.7) (drill 1) (layers "*.Cu" "*.Mask")
		(remove_unused_layers no))
)
'''
    (dst / f'{TEST_PIN}.kicad_mod').write_text(text)
    print(f'  {TEST_PIN}: generated')


def write_box_wrl(path, box, height):
    x0, y0, x1, y1 = box
    u = 2.54
    xs, ys, zs = (x0 / u, x1 / u), (-y1 / u, -y0 / u), (0.0, height / u)
    pts = [(x, y, z) for z in zs for y in ys for x in xs]
    faces = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    path.write_text(
        '#VRML V2.0 utf8\n# placeholder body generated by tools/import_easyeda.py\n'
        'Shape {\n appearance Appearance { material Material { diffuseColor 0.3 0.3 0.3 } }\n'
        ' geometry IndexedFaceSet {\n  solid FALSE\n  coord Coordinate { point [\n'
        + ''.join('   %.4f %.4f %.4f,\n' % p for p in pts)
        + '  ] }\n  coordIndex [\n' + ''.join('   %d, %d, %d, %d, -1,\n' % f for f in faces) + '  ]\n }\n}\n')


def write_footprints():
    dst = PROJ / 'oroc_v3.pretty'
    dst.mkdir(exist_ok=True)
    d3 = PROJ / 'oroc_v3.3dshapes'
    d3.mkdir(exist_ok=True)
    fetch_3d_models()
    for name in FOOTPRINTS:
        src = SRC_FP / f'{name}.kicad_mod'
        text = src.read_text()

        def fix_model(m):
            base = os.path.basename(m.group(1))
            stem = os.path.splitext(base)[0]
            for ext in ('.wrl', '.step'):
                cand = SRC_3D / (stem + ext)
                if cand.exists():
                    shutil.copy(cand, d3 / cand.name)
            return f'(model "${{KIPRJMOD}}/oroc_v3.3dshapes/{base}"'

        text = re.sub(r'\(model "([^"]+)"', fix_model, text)
        if '(model ' not in text:
            if name in PLACEHOLDER_BOXES:
                write_box_wrl(d3 / f'{name}.wrl', *PLACEHOLDER_BOXES[name])
                print(f'  {name}: placeholder box model')
            else:
                for ext in ('.wrl', '.step'):
                    if (SRC_3D / f'{name}{ext}').exists():
                        shutil.copy(SRC_3D / f'{name}{ext}', d3 / f'{name}{ext}')
            if (d3 / f'{name}.wrl').exists():
                model = ('\t(model "${KIPRJMOD}/oroc_v3.3dshapes/%s.wrl"\n\t\t(offset (xyz 0 0 0))\n'
                         '\t\t(scale (xyz 1 1 1))\n\t\t(rotate (xyz 0 0 0))\n\t)\n' % name)
                text = text.rstrip()
                assert text.endswith(')')
                text = text[:-1].rstrip('\n') + '\n' + model + ')\n'
            else:
                print(f'  WARNING: {name} has no 3D model')
        (dst / src.name).write_text(text)
    write_lib_copies(dst, d3)
    write_test_pin(dst)
    upgrade_footprints(dst)
    for name in PASTE_MARGIN:
        p = dst / f'{name}.kicad_mod'
        p.write_text(apply_paste_margin(p.read_text(), name))
    for name in DROP_SILK_TEXT:
        p = dst / f'{name}.kicad_mod'
        p.write_text(drop_silk_text(p.read_text(), name))
    names = FOOTPRINTS + list(LIB_COPIES)
    missing = [n for n in names
               if not any((d3 / f'{_model_stem((dst / f"{n}.kicad_mod").read_text()) or n}{e}').exists() for e in ('.wrl', '.step'))]
    print(f'wrote {len(names)} footprints to oroc_v3.pretty; footprints without a 3D model file: {missing or "none"}')


def upgrade_footprints(dst):
    subprocess.run(['kicad-cli', 'fp', 'upgrade', '--force', str(dst)], check=True, cwd=PROJ)
    fix_npth(dst)


def fix_npth(dst):
    for path in sorted(dst.glob('*.kicad_mod')):
        doc = parse(path.read_text())
        changed = False
        for pad in findall(doc, 'pad'):
            if pad[2] != 'thru_hole' or pad[1] != '':
                continue
            size, drill = find(pad, 'size'), find(pad, 'drill')
            if not drill or len(drill) < 2:
                continue
            d = float(drill[1])
            if abs(float(size[1]) - d) < 1e-6 and abs(float(size[2]) - d) < 1e-6:
                pad[2] = Sym('np_thru_hole')
                layers = find(pad, 'layers')
                layers[1:] = ['*.Cu', '*.Mask']
                changed = True
        if changed:
            path.write_text(dump(doc))
            print(f'  {path.name}: zero-annulus PTH pads made NPTH')


def write_tables():
    (PROJ / 'fp-lib-table').write_text(
        '(fp_lib_table\n  (version 7)\n'
        '  (lib (name "oroc_v3")(type "KiCad")(uri "${KIPRJMOD}/oroc_v3.pretty")(options "")(descr "oroc_v3 project footprints"))\n)\n')
    (PROJ / 'sym-lib-table').write_text(
        '(sym_lib_table\n  (version 7)\n'
        '  (lib (name "oroc_v3")(type "KiCad")(uri "${KIPRJMOD}/oroc_v3.kicad_sym")(options "")(descr "oroc_v3 project symbols"))\n)\n')
    print('wrote fp-lib-table, sym-lib-table')


# The generated libraries have since been corrected by hand against the datasheets.  A plain re-run
# would silently put the EasyEDA originals back, and the board would still pass DRC.
HAND_PATCHES = [
    'oroc_v3.pretty/USB-C_SMD-TYPE-C-31-M-12_1.kicad_mod: four power pads 0.6 x 1.3 mm rect (0.2 mm VBUS-GND gap); '
    '3D model offset (0, -2.47, 0), which the enclosure check relies on',
    'oroc_v3.pretty/ESOP-10_L4.9-W3.9-P1.00-LS6.2-BL-EP.kicad_mod: paste reduction on the exposed pad (pad 11)',
    'oroc_v3.pretty/BAT-TH_BH-123A-A5BJ004.kicad_mod: locating-peg hole 2.0 mm; the four silkscreen polarity marks',
    'oroc_v3.pretty/U.FL_KH-IPEX-K501-29.kicad_mod: 3D model rotation (the JLCPCB rotation is in pcbgen/fab.py)',
    'oroc_v3.kicad_sym: A7683E pins 82 (BOOT_CFG) and 85 (DEBUG_TXD)',
]


if __name__ == '__main__':
    if '--force' not in sys.argv[1:]:
        print('import_easyeda.py rebuilds oroc_v3.kicad_sym and oroc_v3.pretty from the EasyEDA libraries and would\n'
              'overwrite these hand corrections:\n  - ' + '\n  - '.join(HAND_PATCHES) + '\n'
              'Nothing was written.  It is not part of the normal build (the libraries are checked in as they are).\n'
              'To re-import anyway: back up oroc_v3.kicad_sym and oroc_v3.pretty, run with --force, then re-apply\n'
              'the corrections and compare with `diff -r`.')
        sys.exit(1)
    write_symbols()
    write_footprints()
    write_tables()
