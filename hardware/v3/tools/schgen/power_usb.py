"""Sheet 1: battery input, VBUS disconnect, 3.90 V buck (ext-FB Basic), dual 3.3 V LDOs, MCU-only USB-C + CH340K.

All coordinates are in grid units (2.54 mm). Clusters are functions placed at
fixed origins; every intra-cluster connection is a real wire, connections to
other clusters / sheets go through global labels and power symbols.
"""
from sheet import Sheet, GRID

SHEET_UUID = '7f1d7f3e-7a1a-5b5e-9c0a-0a0b0c0d0e31'


def U(x, y):
    return (x * GRID, y * GRID)


def cap_down(sh, ref, x, y_top, gnd=True, fields='right'):
    """Vertical capacitor with pin 1 at (x, y_top); pin 2 to a GND symbol 3 units below."""
    c = sh.place(ref, pin=('1', U(x, y_top)), fields=fields)
    if gnd:
        sh.power('GND', c.pin('2'))
    return c


def res_v(sh, ref, x, y_top, fields='right'):
    """Vertical resistor, pin 1 at (x, y_top), pin 2 three units below."""
    return sh.place(ref, pin=('1', U(x, y_top)), fields=fields)


def res_h(sh, ref, x_left, y, fields='above'):
    """Horizontal resistor, pin 1 at (x_left, y), pin 2 three units right."""
    return sh.place(ref, pin=('1', U(x_left, y)), rot=90, fields=fields)


# ----------------------------------------------------------------------------- A: battery
def cluster_battery(sh):
    sh.frame(*U(6, 8), *U(61, 52), 'A  Battery input, VBUS battery disconnect')
    bt = sh.place('BT1', at=U(14, 22), mirror='y', fields='above')
    sh.wire(bt.pin('4'), bt.pin('3'))                      # series link BT1- / BT2+
    sh.path(bt.pin('2'), U(19, 24), U(19, 27)); sh.power('GND', U(19, 27))
    j1 = sh.place('J1', at=U(14, 33), fields='left')
    sh.path(j1.pin('1'), U(21, 33), U(21, 20))
    sh.path(j1.pin('2'), U(18, 34)); sh.power('GND', U(18, 34))
    sh.wire(bt.pin('1'), U(26, 20))
    sh.label('BAT+', U(22, 20))
    q1 = sh.place('Q1', at=U(28, 21), rot=90, fields='above')
    q2 = sh.place('Q2', at=U(40, 21), rot=270, mirror='x', fields='above')
    sh.wire(q1.pin('2'), q2.pin('2'))
    sh.label('BAT_MID', U(31, 20))
    sh.wire(q1.pin('1'), q2.pin('1'))
    sh.label('G_BAT', U(30, 23))
    res_v(sh, 'R1', 34, 20)                                # 1M BAT_MID -> G_BAT (6 uA at 6 V)
    q4 = sh.place('Q4', at=U(37, 31), fields='right')
    sh.wire(q4.pin('3'), U(38, 23))
    sh.wire(q4.pin('2'), U(38, 35)); sh.power('GND', U(38, 35))
    r2 = res_v(sh, 'R2', 33, 28)                           # 100k X_BAT pull-up to BAT+ (60 uA from the cells while VBUS is on, 0 on battery)
    sh.wire(r2.pin('1'), U(33, 27)); sh.label('BAT+', U(33, 27), 180)
    sh.wire(U(30, 31), q4.pin('1'))
    q3 = sh.place('Q3', at=U(29, 35), fields='right')
    sh.wire(q3.pin('3'), U(30, 31))
    sh.label('X_BAT', U(30, 31))
    sh.wire(q3.pin('2'), U(30, 39)); sh.power('GND', U(30, 39))
    # Q3 is an NPN: base divider (R24 1k + R3 4.7k) / R4 1k -> USB-present threshold ~3.9 V at 25 C, 6.7k VBUS bleeder
    r24 = res_v(sh, 'R24', 24, 29, fields='left')
    sh.power('VBUS', r24.pin('1'))
    res_v(sh, 'R3', 24, 32, fields='left')                 # R24 pin 2 lands on R3 pin 1
    r4 = res_v(sh, 'R4', 24, 35, fields='left')
    sh.power('GND', r4.pin('2'))
    sh.wire(U(24, 35), q3.pin('1'))
    sh.wire(q2.pin('3'), U(59, 20))
    d1 = sh.place('D1', pin=('1', U(46, 20)), rot=90, fields='right')
    sh.power('VBUS', d1.pin('2'))
    sh.flag(U(41, 17)); sh.wire(U(41, 17), d1.pin('2'))
    sh.place('TP10', at=U(44, 17), fields='above')
    sh.power('VBAT', U(53, 20))
    cap_down(sh, 'C1', 55, 20, fields='left')
    sh.place('TP1', at=U(58, 24), fields='right'); sh.wire(U(58, 20), U(58, 24))
    sh.flag(U(59, 20))
    sh.text('Battery only: R2 (100k) pulls X_BAT to BAT+ -> Q4 on -> Q1/Q2 on; R1 (1M) draws ~6 uA.\n'
            'VBUS > ~3.9 V (25 C; 4.5 V at -20 C, 3.3 V at 70 C): Q3 on -> X_BAT low -> Q4 off -> Q1/Q2 open, D1 feeds VBAT.\n'
            'Low-leakage D1 (10 nA @ 25 C / 1 uA @ 75 C) + 6.7k bleeder keeps VBUS at 0 V on battery.\n'
            'BT1 is through-hole, on the JLC BOM and soldered by JLCPCB.',
            U(7, 45), size=1.27)


# ----------------------------------------------------------------------------- B: buck
def cluster_buck(sh):
    sh.frame(*U(63, 8), *U(122, 52), 'B  3.90 V buck (TPS62902, external FB Basic) + J2 shunt')
    u1 = sh.place('U1', pin=('6', U(80, 24)), mirror='y', fields='above')
    # MODE/S-CONF (pin 7) = GND -> External FB mode, 2.5 MHz, Auto PFM/PWM with AEE
    sh.path(u1.pin('7'), U(76, 23), U(76, 27)); sh.power('GND', U(76, 27))
    # External FB divider (0.6 V ref): R5 (1M) + R9 (100k) = 1.1M top, R6 (200k) bottom -> 3.90 V (3.0 uA)
    r5a = res_v(sh, 'R5', 70, 14, fields='left')
    sh.wire(r5a.pin('1'), U(70, 13)); sh.label('+3V8_BUCK', U(70, 13), 180)
    r5b = res_v(sh, 'R9', 70, 18, fields='left')
    sh.wire(r5a.pin('2'), r5b.pin('1'))
    r6 = res_v(sh, 'R6', 70, 21, fields='left')
    sh.wire(r6.pin('2'), U(70, 27)); sh.power('GND', U(70, 27))
    sh.wire(u1.pin('9'), U(70, 21))
    sh.nc(u1, '8')                                         # SS/TR open: internal soft start
    # VIN + EN from VBAT
    sh.path(u1.pin('6'), U(78, 24), U(78, 31), U(66, 31)); sh.power('VBAT', U(66, 31))
    sh.wire(u1.pin('5'), U(78, 25))
    sh.nc(u1, '1')                                         # PG open
    # SW -> L1 -> output node (y = 23)
    l1 = sh.place('L1', pin=('1', U(95, 23)), rot=90, fields='above')
    sh.wire(u1.pin('2'), l1.pin('1'))
    sh.wire(l1.pin('2'), U(106, 23))
    sh.path(u1.pin('3'), U(100, 24), U(100, 23))           # VOS senses the output
    sh.wire(u1.pin('4'), U(93, 28)); sh.power('GND', U(93, 28))
    cap_down(sh, 'C2', 104, 23, fields='left')
    sh.label('+3V8_BUCK', U(100, 23))
    # measurement point J2 (DNP) bypassed by the bridged solder jumper JP1 (copper, no part)
    jp1 = sh.place('JP1', pin=('1', U(106, 23)), fields='above')
    sh.wire(jp1.pin('2'), U(112, 23))
    j2 = sh.place('J2', at=U(109, 31), rot=90, fields='below')
    sh.path(j2.pin('1'), U(109, 27), U(106, 27), U(106, 23))
    sh.path(j2.pin('2'), U(110, 28), U(112, 28), U(112, 23))
    sh.wire(U(112, 23), U(120, 23))
    sh.power('+3V8', U(114, 23))
    sh.flag(U(117, 23))
    sh.place('TP2', at=U(120, 23), fields='right')
    tp3 = sh.place('TP3', at=U(105, 31), fields='right')
    sh.wire(tp3.pin('1'), U(105, 33)); sh.power('GND', U(105, 33))
    sh.flag(U(101, 33)); sh.wire(U(101, 33), U(105, 33))
    sh.text('S-CONF = GND (external FB, 2.5 MHz, auto PFM). R5+R9=1.1M, R6=200k (all Basic) -> 3.90 V\n'
            '(3.0 uA divider; 0.5 V margin above A7683E 3.4 V UVLO). C1 = C2 = 22uF 25V 0805 Basic (C45783).\n'
            'JP1 (copper bridge, no part) shorts J2 for out-of-box use; cut JP1 + fit J2 to measure current.',
            U(64, 45), size=1.27)


# ----------------------------------------------------------------------------- C: LDOs
def cluster_ldo(sh):
    sh.frame(*U(124, 8), *U(158, 52), 'C  3.3 V LDOs (main + USB-only)')
    # Main LDO: +3V8 -> +3.3V
    u2 = sh.place('U2', pin=('3', U(137, 20)), fields='above')
    sh.wire(U(131, 20), u2.pin('3')); sh.power('+3V8', U(131, 20))
    cap_down(sh, 'C3', 134, 20)
    sh.wire(u2.pin('2'), U(153, 20))
    cap_down(sh, 'C4', 146, 20)
    sh.power('+3.3V', U(153, 20))
    tp4 = sh.place('TP4', at=U(149, 18), fields='right')
    sh.wire(U(149, 20), tp4.pin('1'))
    sh.wire(u2.pin('1'), U(140, 25)); sh.power('GND', U(140, 25))
    # USB-only LDO: VBUS -> +3V3_USB (feeds CH340K at 3.3 V IO; 0 uA on battery)
    u12 = sh.place('U12', pin=('3', U(137, 34)), fields='above')
    sh.wire(U(131, 34), u12.pin('3')); sh.power('VBUS', U(131, 34))
    cap_down(sh, 'C23', 134, 34)
    sh.wire(u12.pin('2'), U(153, 34))
    cap_down(sh, 'C24', 146, 34)
    sh.power('+3V3_USB', U(153, 34))
    sh.wire(u12.pin('1'), U(140, 39)); sh.power('GND', U(140, 39))
    sh.text('U2 (XC6206, 1 uA Iq): +3.3V for MCU, flash, sensors.\n'
            'U12 (MCP1703, 18 V abs max, VBUS only): +3V3_USB for\n'
            'CH340K (survives USB hot-plug ringing; 0 uA on battery).', U(125, 46), size=1.27)


# ----------------------------------------------------------------------------- D: USB-C
def cluster_usb(sh):
    sh.frame(*U(6, 56), *U(72, 100), 'D  USB-C (MCU-only), SRV05-4 ESD, VBUS detect')
    j3 = sh.place('J3', at=U(16, 70), fields='above')
    sh.wire(j3.pin('A4B9'), U(24, 65))
    sh.wire(j3.pin('B4A9'), U(24, 66))
    sh.path(U(24, 66), U(24, 61)); sh.power('VBUS', U(24, 61))
    # CC pull-downs (UFP)
    sh.wire(j3.pin('A5'), U(29, 68))
    r7 = res_v(sh, 'R7', 29, 68); sh.power('GND', r7.pin('2'))
    sh.wire(j3.pin('B5'), U(27, 69))
    r8 = res_v(sh, 'R8', 27, 69, fields='left'); sh.power('GND', r8.pin('2'))
    # D+/D- straight to SRV05-4 shunt ESD (pins 1 & 3) and out to CH340K (USB1_D+/-)
    u3 = sh.place('U3', at=U(42, 75), fields=('abs', (46.5, 72.5, 'left'), (46.5, 77.5, 'left')))
    sh.path(j3.pin('B6'), U(25, 72), U(25, 74), u3.pin('1'))
    sh.wire(j3.pin('A6'), U(24, 71)); sh.wire(U(24, 71), U(24, 72))
    sh.path(U(34, 74), U(34, 65), U(50, 65)); sh.glabel('USB1_D+', U(50, 65), 0)
    sh.path(j3.pin('A7'), U(23, 74), U(23, 76), u3.pin('3'))
    sh.wire(j3.pin('B7'), U(23, 75))
    sh.path(U(32, 76), U(32, 83), U(50, 83)); sh.glabel('USB1_D-', U(50, 83), 0)
    sh.nc(u3, '4', '6')
    sh.nc(j3, 'A8', 'B8')
    # shield / GND pads
    for n in ('A1B12', 'B1A12', '1', '2', '3', '4'):
        p = j3.pin(n)
        sh.wire(p, (p[0], p[1] + GRID))
    sh.wire(U(13, 85), U(18, 85)); sh.power('GND', U(13, 85))
    # ESD power
    sh.path(u3.pin('5'), U(42, 69)); sh.power('VBUS', U(42, 69))
    sh.wire(u3.pin('2'), U(42, 80)); sh.power('GND', U(42, 80))
    # VBUS_DET divider 68k (Preferred) / 100k
    r10 = res_v(sh, 'R10', 58, 61); sh.power('VBUS', r10.pin('1'))
    r11 = res_v(sh, 'R11', 58, 64); sh.power('GND', r11.pin('2'))
    sh.wire(U(58, 64), U(62, 64)); sh.glabel('VBUS_DET', U(62, 64), 0, 'output')
    sh.text('Single-port MCU USB-C (no mux / no mode switch). SRV05-4\n'
            'shunts D+/D- on symmetrical pins 1 & 3 (GND pin 2 between them). Single 90 ohm pair\n'
            'runs straight from J3 -> U3 -> U5 CH340K.', U(7, 96), size=1.27)


# ----------------------------------------------------------------------------- E: bridge
def cluster_bridge(sh):
    sh.frame(*U(76, 56), *U(158, 100), 'E  CH340K USB-UART bridge (3.3 V) + ROM bootloader auto-reset')
    u5 = sh.place('U5', at=U(98, 76), fields='above')
    # VCC (pin 7) + V3 (pin 10) tied to +3V3_USB -> 3.3 V logic IO, 0 uA when USB unplugged
    sh.wire(u5.pin('7'), U(97, 68))
    sh.wire(u5.pin('10'), U(99, 68))
    sh.wire(U(97, 68), U(104, 68))
    sh.power('+3V3_USB', U(97, 68))
    cap_down(sh, 'C6', 104, 68)
    sh.wire(u5.pin('3'), U(98, 84)); sh.power('GND', U(98, 84))
    # USB data
    sh.wire(u5.pin('1'), U(89, 75)); sh.glabel('USB1_D+', U(89, 75), 180)
    sh.wire(u5.pin('2'), U(89, 76)); sh.glabel('USB1_D-', U(89, 76), 180)
    # UART to CC2340 ROM bootloader pins (DIO22 = RX, DIO20 = TX)
    # R12 = R13 = 100R (the CH340K TXD/RXD pins are diode-isolated and only weakly pulled up, so little series resistance)
    r12 = res_h(sh, 'R12', 110, 72, fields='above')
    sh.path(u5.pin('8'), U(107, 74), U(107, 72), r12.pin('1'))
    sh.wire(r12.pin('2'), U(116, 72)); sh.glabel('CC_USB_RX', U(116, 72), 0, 'output')
    r13 = res_h(sh, 'R13', 110, 75, fields='above')
    sh.wire(u5.pin('9'), r13.pin('1'))
    sh.wire(r13.pin('2'), U(116, 75)); sh.glabel('CC_USB_TX', U(116, 75), 0, 'input')
    sh.wire(u5.pin('6'), U(110, 77)); sh.glabel('USB_RTS', U(110, 77), 0, 'output')
    sh.path(u5.pin('4'), U(107, 78), U(107, 79), U(110, 79)); sh.glabel('USB_DTR', U(110, 79), 0, 'output')
    sh.nc(u5, '5')                                         # CTS# unused
    # ESP32-style auto-reset: DTR -> Q5 -> RESET (emitter RTS), RTS -> Q6 -> FLASH (emitter DTR)
    q5 = sh.place('Q5', at=U(133, 86), fields='right')
    r14 = res_h(sh, 'R14', 128, 86, fields='above')
    sh.wire(r14.pin('2'), q5.pin('1'))
    sh.wire(r14.pin('1'), U(125, 86)); sh.glabel('USB_DTR', U(125, 86), 180, 'input')
    sh.wire(q5.pin('3'), U(134, 82)); sh.glabel('ccRESET', U(134, 82), 90, 'output')
    sh.wire(q5.pin('2'), U(134, 90)); sh.glabel('USB_RTS', U(134, 90), 270, 'input')
    q6 = sh.place('Q6', at=U(151, 86), fields='right')
    r15 = res_h(sh, 'R15', 146, 86, fields='above')
    sh.wire(r15.pin('2'), q6.pin('1'))
    sh.wire(r15.pin('1'), U(143, 86)); sh.glabel('USB_RTS', U(143, 86), 180, 'input')
    sh.wire(q6.pin('3'), U(152, 82)); sh.glabel('ccFLASH', U(152, 82), 90, 'output')
    sh.wire(q6.pin('2'), U(152, 90)); sh.glabel('USB_DTR', U(152, 90), 270, 'input')
    sh.text('CH340K powered from +3V3_USB (VBUS via U12): 3.3 V logic. TXD, RXD, RTS# do not back-feed when unpowered (DTR# is push-pull).\n'
            'R12 = R13 = 100R. R16 = 100k (reset), R17 = 10k (DIO23 backdoor).\n'
            'Auto-reset: DTR=0,RTS=1 -> ccRESET low; DTR=1,RTS=0 -> ccFLASH (DIO23) low.',
            U(77, 97), size=1.27)


def build():
    sh = Sheet('power_usb.kicad_sch', 'oroc_v3 - Power and USB', 2, sheet_uuid=SHEET_UUID)
    cluster_battery(sh)
    cluster_buck(sh)
    cluster_ldo(sh)
    cluster_usb(sh)
    cluster_bridge(sh)
    sh.finalize()
    return sh
