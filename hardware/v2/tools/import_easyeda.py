#!/usr/bin/env python3
"""Build the project-local libraries so oroc_v2 has no dependency on global KiCad user libs.

Writes:
  oroc_v2.kicad_sym   hand-made symbols + copies of the EasyEDA symbols we use
  oroc_v2.pretty/     footprints copied from the global EasyEDA.pretty (3D model paths rewritten)
  oroc_v2.3dshapes/   3D models for those footprints (where available)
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
    'LCC-SMD_SIM7080G',
    'SIM-SMD_SMN-303',
    'SW-SMD_2P-L3.5-W6.1-P2.54-LS9.8',
    'SW-SMD_MST22D18G2',
    'UFDFN-8_L1.7-W1.50-P0.40-BL-EP',
    'UMLP-10_L1.8-W1.4-P0.40-BL',
    'USB-C_SMD-TYPE-C-31-M-12_1',
    'VQFN-HR-9_L2.0-W1.5-P0.50-TL',
]

# LCSC ids used to fetch the 3D models that the original easyeda2kicad run did not bring.
# (easyeda2kicad's own User-Agent is blocked by easyeda.com; fetch_3d_models() patches it.)
LCSC_FOR_3D = {
    'LCC-SMD_SIM7080G': 'C2943992',
    'SW-SMD_MST22D18G2': 'C431544',
    'UMLP-10_L1.8-W1.4-P0.40-BL': 'C11145',
    'USB-C_SMD-TYPE-C-31-M-12_1': 'C165948',
    'VQFN-HR-9_L2.0-W1.5-P0.50-TL': 'C2870154',
    'BAT-TH_BH-123A-A5BJ004': 'C48687357',      # no model on EasyEDA -> placeholder box below
}
# KiCad-library footprints copied into the project with the model of the actual LCSC part
# (the Molex U.FL footprint matches the KH IPEX K501-29 pad for pad, but this KiCad install
# has no Molex step file): name -> (library .kicad_mod, EasyEDA model stem, LCSC id)
LIB_COPIES = {
    'U.FL_KH-IPEX-K501-29': ('/usr/share/kicad/footprints/Connector_Coaxial.pretty/'
                             'U.FL_Molex_MCRF_73412-0110_Vertical.kicad_mod', 'ANT-SMD_KH-IPEX-K501-29', 'C411563'),
}
# Footprints without any model anywhere: (name, (x0, y0, x1, y1) body outline in mm, height mm)
PLACEHOLDER_BOXES = {
    'BAT-TH_BH-123A-A5BJ004': ((-21.4, -18.2, 21.5, 18.2), 17.0),    # 2x CR123A holder body
    'SW-SMD_2P-L3.5-W6.1-P2.54-LS9.8': ((-3.05, -1.75, 3.05, 1.75), 2.5),    # DSIC01LS-P, no model on EasyEDA
}

# Reduced stencil apertures: footprint -> (pad numbers, solder_paste_margin_ratio).  The
# nine 3.1x2.6 mm inner GND pads of the SIM7080G would get 100 % paste otherwise; that much
# solder under the middle lifts the module off its edge pads and voids.  -0.1 per side ->
# 0.8 x 0.8 = 64 % of the pad area (SIMCom: 0.15 mm foil, apertures given only as a figure).
PASTE_MARGIN = {
    'LCC-SMD_SIM7080G': (tuple(str(n) for n in range(69, 78)), -0.1),
}
# Silkscreen user texts dropped from imported footprints: 1 mm "ON"/"1" labels drawn across
# the DIP switch's own outline lines (four silk_overlap warnings, illegible on the board).
DROP_SILK_TEXT = {
    'SW-SMD_2P-L3.5-W6.1-P2.54-LS9.8': ('ON', '1'),
}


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


def sim7080g():
    LEFT = [
        (38.10, '34', 'VBAT', 'power_in'), (35.56, '35', 'VBAT', 'power_in'),
        (30.48, '39', 'PWRKEY', 'input'), (27.94, '20', 'BOOT_CFG', 'input'),
        (22.86, '1', 'UART1_TXD', 'input'), (20.32, '2', 'UART1_RXD', 'output'),
        (17.78, '3', 'UART1_RTS', 'input'), (15.24, '4', 'UART1_CTS', 'output'),
        (12.70, '6', 'UART1_DTR', 'input'), (10.16, '7', 'UART1_RI', 'output'), (7.62, '5', 'UART1_DCD', 'output'),
        (2.54, '22', 'UART2_TXD', 'input'), (0.0, '23', 'UART2_RXD', 'output'),
        (-2.54, '61', 'UART3_TXD', 'input'), (-5.08, '62', 'UART3_RXD', 'output'),
        (-10.16, '24', 'USB_VBUS', 'input'), (-12.70, '25', 'USB_DP', 'bidirectional'), (-15.24, '26', 'USB_DM', 'bidirectional'),
        (-20.32, '12', 'PCM_SYNC', 'bidirectional'), (-22.86, '11', 'PCM_CLK', 'bidirectional'),
        (-25.40, '10', 'PCM_DOUT', 'output'), (-27.94, '9', 'PCM_DIN', 'input'),
        (-33.02, '38', 'ADC', 'input'),
    ]
    RIGHT = [
        (38.10, '32', 'RF_ANT', 'passive'), (35.56, '68', 'GNSS_ANT', 'passive'),
        (30.48, '44', 'ANT_CONTROL0', 'output'), (27.94, '43', 'ANT_CONTROL1', 'output'),
        (22.86, '40', 'VDD_EXT', 'power_out'), (20.32, '42', 'STATUS', 'output'), (17.78, '41', 'NETLIGHT', 'output'),
        (12.70, '18', 'SIM_VDD', 'power_out'), (10.16, '15', 'SIM_DATA', 'bidirectional'),
        (7.62, '16', 'SIM_CLK', 'output'), (5.08, '17', 'SIM_RST', 'output'),
        (0.0, '65', 'I2C_SCL', 'bidirectional'), (-2.54, '64', 'I2C_SDA', 'bidirectional'),
        (-7.62, '57', 'GPIO1', 'bidirectional'), (-10.16, '58', 'GPIO2', 'bidirectional'), (-12.70, '59', 'GPIO3', 'bidirectional'),
        (-15.24, '60', 'GPIO4', 'bidirectional'), (-17.78, '14', 'GPIO5', 'bidirectional'),
        (-22.86, '48', 'SPI_CS', 'bidirectional'), (-25.40, '49', 'SPI_MOSI', 'bidirectional'),
        (-27.94, '50', 'SPI_CLK', 'bidirectional'), (-30.48, '51', 'SPI_MISO', 'bidirectional'),
    ]
    GND = ['8', '13', '19', '21', '27', '30', '31', '33', '36', '37', '45', '63', '66', '67', '69', '70', '71', '72', '73', '74', '75', '76', '77']
    NC = ['28', '29', '46', '47', '52', '53', '54', '55', '56']
    HW, HT, HB, PL = 17.78, 40.64, -35.56, 5.08
    out = header('SIM7080G', 'U', 'SIM7080G', 'oroc_v2:LCC-SMD_SIM7080G',
                 'https://www.simcom.com/product/SIM7080G.html',
                 'SIMCom SIM7080G LTE Cat-M1 / NB-IoT module, VBAT 2.7-4.8 V, 1.8 V I/O, LCC 17.6x15.7 mm',
                 'C2943992', (-HW, HT + 2.54), (-HW, HB - 2.54))
    out += '    (symbol "SIM7080G_0_1"\n' + rect(-HW, HT, HW, HB) + '    )\n    (symbol "SIM7080G_1_1"\n'
    for y, n, name, t in LEFT:
        out += pin(t, -(HW + PL), y, 0, name, n, length=PL)
    for y, n, name, t in RIGHT:
        out += pin(t, HW + PL, y, 180, name, n, length=PL)
    for i, n in enumerate(GND):
        out += pin('power_in', 0, HB - PL, 90, 'GND', n, hide=(i > 0), length=PL)
    for n in NC:
        out += pin('no_connect', 0, HT + PL, 270, 'NC', n, hide=True, length=PL)
    return out + '    )\n  )\n'


def fsusb42():
    # onsemi FSUSB42UMX, UMLP/UQFN-10 1.4 x 1.8 mm (datasheet pin description, UMLP column):
    #   1=D+ 2=D- 3=GND 4=HSD1- 5=HSD1+ 6=HSD2- 7=HSD2+ 8=OE 9=VCC 10=SEL
    # SEL low -> HSD1, high -> HSD2; OE high = disconnect (so OE# on the symbol, tied to GND).
    # "T" pinout: common pair on one short side, HSD2 straight through on the other, HSD1 out
    # the long side, controls on the remaining side -- the three pairs leave in three
    # directions on the board without crossing (TS3USB221 has both ports on one side).
    # Symbol: common port on the left, switched ports on the right, VCC top, GND bottom.
    out = header('FSUSB42UMX', 'U', 'FSUSB42UMX', 'oroc_v2:UMLP-10_L1.8-W1.4-P0.40-BL',
                 'https://www.onsemi.com/pdf/datasheet/fsusb42-d.pdf', 'USB 2.0 HS 1:2 mux/demux, UQFN-10 1.4x1.8', 'C11145',
                 (-7.62, 12.7), (-7.62, -12.7))
    out += '    (symbol "FSUSB42UMX_0_1"\n' + rect(-7.62, 10.16, 7.62, -10.16) + '    )\n    (symbol "FSUSB42UMX_1_1"\n'
    for y, n, name, t in [(2.54, '1', 'D+', 'bidirectional'), (0.0, '2', 'D-', 'bidirectional'),
                          (-5.08, '10', 'SEL', 'input'), (-7.62, '8', 'OE#', 'input')]:
        out += pin(t, -12.7, y, 0, name, n, length=5.08)
    for y, n, name, t in [(5.08, '7', 'HSD2+', 'bidirectional'), (2.54, '6', 'HSD2-', 'bidirectional'),
                          (-2.54, '5', 'HSD1+', 'bidirectional'), (-5.08, '4', 'HSD1-', 'bidirectional')]:
        out += pin(t, 12.7, y, 180, name, n, length=5.08)
    out += pin('power_in', 0, 12.7, 270, 'VCC', '9')
    out += pin('power_in', 0, -12.7, 90, 'GND', '3')
    return out + '    )\n  )\n'


def drv5032():
    # DRV5032FA, SOT-23 (DBZ): 1=VCC 2=OUT 3=GND (datasheet SLVSDC7 pin functions).  Same
    # pin geometry as KiCad's Sensor_Magnetic:DRV5033AJxDBZ so the schematic wiring is unchanged.
    # FA = 20 Hz sampling, 1.3 uA; the 5 Hz FB (C2655033) is the same pinout but JLC has no stock.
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
    # pad names match the EasyEDA TYPE-C-31-M-12 footprint; all pins on the 2.54 grid
    out = header('TYPE_C_16P', 'J', 'TYPE-C-31-M-12', 'oroc_v2:USB-C_SMD-TYPE-C-31-M-12_1', '~',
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


def sw_dpdt():
    # pins: 2/5 commons, 1/4 = A throws, 3/6 = C throws
    out = header('SW_DPDT', 'SW', 'MST22D18G2', 'oroc_v2:SW-SMD_MST22D18G2', '~',
                 'DPDT slide switch, SMD MST22D18G2', 'C431544', (0, 7.62), (0, -10.16), hide_pin_names=True)
    out += '    (symbol "SW_DPDT_0_1"\n' + rect(-2.54, 5.08, 2.54, -7.62)
    out += '      (polyline (pts (xy -2.54 2.54) (xy 0 2.54) (xy 2.54 5.08)) (stroke (width 0) (type default)) (fill (type none)))\n'
    out += '      (polyline (pts (xy -2.54 -5.08) (xy 0 -5.08) (xy 2.54 -2.54)) (stroke (width 0) (type default)) (fill (type none)))\n'
    out += '      (circle (center 0 2.54) (radius 0.508) (stroke (width 0) (type default)) (fill (type none)))\n'
    out += '      (circle (center 0 -5.08) (radius 0.508) (stroke (width 0) (type default)) (fill (type none)))\n'
    out += '    )\n    (symbol "SW_DPDT_1_1"\n'
    out += pin('passive', -5.08, 2.54, 0, 'B', '2')
    out += pin('passive', 5.08, 5.08, 180, 'A', '1')
    out += pin('passive', 5.08, 0.0, 180, 'C', '3')
    out += pin('passive', -5.08, -5.08, 0, 'B', '5')
    out += pin('passive', 5.08, -2.54, 180, 'A', '4')
    out += pin('passive', 5.08, -7.62, 180, 'C', '6')
    return out + '    )\n  )\n'


def emif03():
    # ST EMIF03-SIM02M8: 1 VCC(in) 2 RST-IN 3 CLK-IN 4 DATA-IN 5 DATA-EXT 6 CLK-EXT 7 RST-EXT 8 VCC(ext) 9 GND (EP)
    out = header('EMIF03-SIM02M8', 'U', 'EMIF03-SIM02M8', 'oroc_v2:UFDFN-8_L1.7-W1.50-P0.40-BL-EP',
                 'https://www.st.com/resource/en/datasheet/emif03-sim02m8.pdf',
                 'SIM card EMI filter + ESD protection, UFDFN-8', 'C2969884', (-12.7, 10.16), (-12.7, -10.16))
    out += '    (symbol "EMIF03-SIM02M8_0_1"\n' + rect(-12.7, 7.62, 12.7, -7.62) + '    )\n    (symbol "EMIF03-SIM02M8_1_1"\n'
    out += pin('power_in', -15.24, 5.08, 0, 'VCC', '1')
    out += pin('passive', -15.24, 2.54, 0, 'RST_IN', '2')
    out += pin('passive', -15.24, 0.0, 0, 'CLK_IN', '3')
    out += pin('passive', -15.24, -2.54, 0, 'DATA_IN', '4')
    out += pin('power_out', 15.24, 5.08, 180, 'VCC_EXT', '8')
    out += pin('passive', 15.24, 2.54, 180, 'RST_EXT', '7')
    out += pin('passive', 15.24, 0.0, 180, 'CLK_EXT', '6')
    out += pin('passive', 15.24, -2.54, 180, 'DATA_EXT', '5')
    out += pin('power_in', 0, -10.16, 90, 'GND', '9')
    return out + '    )\n  )\n'


def buzzer():
    # MLT-8530 magnetic buzzer: pads 1 (+) and 2 electrical, 3/4 mechanical
    out = header('MLT-8530', 'BZ', 'MLT-8530', 'oroc_v2:BUZ-SMD_4P-L8.5-W8.5-P8.50-BR',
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
    """Generic rail symbol (same drawing as +3V8)."""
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
                p[2] = p[2].replace('EasyEDA:', 'oroc_v2:')
            if p[1] == 'LCSC Part':
                p[1] = 'LCSC'
        if s[1] in HIDE_PIN_NAMES:
            # pin names drawn inside the body collide with the graphics (battery holder)
            s.insert(2, [Sym('pin_names'), [Sym('offset'), Sym('0')], [Sym('hide'), Sym('yes')]])
        # drop embedded_fonts (KiCad 9 writes it, harmless but keep the file tidy)
        for x in list(s):
            if isinstance(x, list) and x and x[0] == 'embedded_fonts':
                s.remove(x)
        out.append(dump(s, 1).rstrip('\n'))
    missing = set(COPY_SYMBOLS) - {s[1] for s in findall(lib, 'symbol')}
    if missing:
        sys.exit(f'missing in {SRC_SYM}: {missing}')
    return '\n'.join('  ' + t for t in out) + '\n'


def write_symbols():
    text = '(kicad_symbol_lib (version 20241209) (generator "oroc_v2_tools") (generator_version "9.0")\n'
    text += sim7080g() + fsusb42() + type_c_16p() + sw_dpdt() + emif03() + buzzer() + drv5032()
    text += power_3v8() + power_named('+3V3_USB') + power_named('VBAT') + power_named('MCU_VCC')
    text += copy_symbols()
    text += ')\n'
    (PROJ / 'oroc_v2.kicad_sym').write_text(text)
    print('wrote oroc_v2.kicad_sym')


FETCH_3D = '''
import sys
from easyeda2kicad.easyeda import easyeda_api
_init = easyeda_api.EasyedaApi.__init__
def patched(self):
    _init(self)
    self.headers["User-Agent"] = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
easyeda_api.EasyedaApi.__init__ = patched
from easyeda2kicad.__main__ import main
sys.exit(main(["--3d", "--lcsc_id=" + sys.argv[1], "--output", sys.argv[2]]))
'''


def _model_stem(text):
    m = re.search(r'\(model "([^"]+)"', text)
    return os.path.splitext(os.path.basename(m.group(1)))[0] if m else None


def fetch_3d_model(stem, lcsc):
    """Download <stem>.wrl/.step into the global EasyEDA.3dshapes via easyeda2kicad (if missing)."""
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
    """KiCad-library footprints re-homed into oroc_v2.pretty with the real part's 3D model."""
    for name, (lib_path, stem, lcsc) in LIB_COPIES.items():
        text = Path(lib_path).read_text()
        text = re.sub(r'^\(footprint "[^"]+"', f'(footprint "{name}"', text, count=1)
        text = re.sub(r'\(descr "([^"]*)"', lambda m: f'(descr "{m.group(1)} -- KH IPEX K501-29 ({lcsc}), 3D model from EasyEDA"', text, count=1)
        if fetch_3d_model(stem, lcsc):
            for ext in ('.wrl', '.step'):
                if (SRC_3D / f'{stem}{ext}').exists():
                    shutil.copy(SRC_3D / f'{stem}{ext}', d3 / f'{stem}{ext}')
            text = re.sub(r'\(model "[^"]+"', f'(model "${{KIPRJMOD}}/oroc_v2.3dshapes/{stem}.wrl"', text, count=1)
        (dst / f'{name}.kicad_mod').write_text(text)
        print(f'  {name}: copied from {os.path.basename(lib_path)} with model {stem}')


TEST_PIN = 'TestPin_1x01_P2.54mm'


def write_test_pin(dst):
    """One unpopulated 2.54 mm header position for the TPn debug pins: the KiCad
    PinHeader_1x01 pad made round (1.7 mm, 1.0 mm hole) with a thin silk ring instead of the
    2.54 mm box (the pins sit on a 3.8 mm grid, the box left no room for the designators),
    0.8 mm designator text, a 2.54 mm courtyard, no 3D model (never fitted)."""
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
    """Grey VRML box (KiCad model units: 0.1 inch) as a mechanical placeholder."""
    x0, y0, x1, y1 = box
    u = 2.54
    xs, ys, zs = (x0 / u, x1 / u), (-y1 / u, -y0 / u), (0.0, height / u)
    pts = [(x, y, z) for z in zs for y in ys for x in xs]
    faces = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]   # outward normals
    path.write_text(
        '#VRML V2.0 utf8\n# placeholder body generated by tools/import_easyeda.py\n'
        'Shape {\n appearance Appearance { material Material { diffuseColor 0.3 0.3 0.3 } }\n'
        ' geometry IndexedFaceSet {\n  solid FALSE\n  coord Coordinate { point [\n'
        + ''.join('   %.4f %.4f %.4f,\n' % p for p in pts)
        + '  ] }\n  coordIndex [\n' + ''.join('   %d, %d, %d, %d, -1,\n' % f for f in faces) + '  ]\n }\n}\n')


def write_footprints():
    dst = PROJ / 'oroc_v2.pretty'
    dst.mkdir(exist_ok=True)
    d3 = PROJ / 'oroc_v2.3dshapes'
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
            return f'(model "${{KIPRJMOD}}/oroc_v2.3dshapes/{base}"'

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
                model = ('\t(model "${KIPRJMOD}/oroc_v2.3dshapes/%s.wrl"\n\t\t(offset (xyz 0 0 0))\n'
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
    for name in PASTE_MARGIN:                      # after the upgrade: the regex assumes the current layout
        p = dst / f'{name}.kicad_mod'
        p.write_text(apply_paste_margin(p.read_text(), name))
    for name in DROP_SILK_TEXT:
        p = dst / f'{name}.kicad_mod'
        p.write_text(drop_silk_text(p.read_text(), name))
    names = FOOTPRINTS + list(LIB_COPIES)
    missing = [n for n in names
               if not any((d3 / f'{_model_stem((dst / f"{n}.kicad_mod").read_text()) or n}{e}').exists() for e in ('.wrl', '.step'))]
    print(f'wrote {len(names)} footprints to oroc_v2.pretty; footprints without a 3D model file: {missing or "none"}')


def upgrade_footprints(dst):
    """Bring the (partly KiCad 5-era) EasyEDA footprints to the current file format so
    tools/pcbgen can parse them with one reader."""
    subprocess.run(['kicad-cli', 'fp', 'upgrade', '--force', str(dst)], check=True, cwd=PROJ)
    fix_npth(dst)


def fix_npth(dst):
    """EasyEDA exports plain mounting holes as PTH pads whose copper equals the drill
    (zero annular ring -> DRC errors).  Make them NPTH without copper."""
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
        '  (lib (name "oroc_v2")(type "KiCad")(uri "${KIPRJMOD}/oroc_v2.pretty")(options "")(descr "oroc_v2 project footprints"))\n)\n')
    (PROJ / 'sym-lib-table').write_text(
        '(sym_lib_table\n  (version 7)\n'
        '  (lib (name "oroc_v2")(type "KiCad")(uri "${KIPRJMOD}/oroc_v2.kicad_sym")(options "")(descr "oroc_v2 project symbols"))\n)\n')
    print('wrote fp-lib-table, sym-lib-table')


if __name__ == '__main__':
    write_symbols()
    write_footprints()
    write_tables()
