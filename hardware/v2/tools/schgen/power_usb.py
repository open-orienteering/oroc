"""Sheet 1: battery input, VBUS battery disconnect, 3.8 V buck, 3.3 V LDO, USB-C, mux, bridge.

All coordinates are in grid units (2.54 mm). Clusters are functions placed at
fixed origins; every intra-cluster connection is a real wire, connections to
other clusters / sheets go through global labels and power symbols.
"""
from sheet import Sheet, GRID

SHEET_UUID = '7f1d7f3e-7a1a-5b5e-9c0a-0a0b0c0d0e11'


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
    # holder: mirror y puts BT1+ top-right, BT2- bottom-right
    bt = sh.place('BT1', at=U(14, 22), mirror='y', fields='above')
    sh.wire(bt.pin('4'), bt.pin('3'))                      # series link BT1- / BT2+
    sh.path(bt.pin('2'), U(19, 24), U(19, 27)); sh.power('GND', U(19, 27))
    # external battery / bench supply
    j1 = sh.place('J1', at=U(14, 33), fields='left')
    sh.path(j1.pin('1'), U(21, 33), U(21, 20))
    sh.path(j1.pin('2'), U(18, 34)); sh.power('GND', U(18, 34))
    # BAT+ bus into Q1 drain
    sh.wire(bt.pin('1'), U(26, 20))
    sh.label('BAT+', U(22, 20))
    # back-to-back P-FETs: Q1 D=BAT+, S=BAT_MID ; Q2 S=BAT_MID, D=VBAT
    q1 = sh.place('Q1', at=U(28, 21), rot=90, fields='above')               # D left, S right, G bottom
    q2 = sh.place('Q2', at=U(40, 21), rot=270, mirror='x', fields='above')  # S left, D right, G bottom
    sh.wire(q1.pin('2'), q2.pin('2'))                      # BAT_MID
    sh.label('BAT_MID', U(31, 20))
    sh.wire(q1.pin('1'), q2.pin('1'))                      # G_BAT
    sh.label('G_BAT', U(30, 23))
    r1 = res_v(sh, 'R1', 34, 20)                           # 1M BAT_MID -> G_BAT (FETs off by default)
    # G_BAT driver Q4: D=G_BAT, S=GND, G=X_BAT
    q4 = sh.place('Q4', at=U(37, 31), fields='right')      # G (35,31) D (38,29) S (38,33)
    sh.wire(q4.pin('3'), U(38, 23))
    sh.wire(q4.pin('2'), U(38, 35)); sh.power('GND', U(38, 35))
    # X_BAT: 100k pull-up to BAT+ (pulling up to VBAT would deadlock: VBAT = 0 until Q1/Q2
    # are on), pulled low by Q3 when VBUS present
    r2 = res_v(sh, 'R2', 33, 28)
    sh.wire(r2.pin('1'), U(33, 27)); sh.label('BAT+', U(33, 27), 180)
    sh.wire(U(30, 31), q4.pin('1'))                        # X_BAT bus (R2.2 sits on it)
    q3 = sh.place('Q3', at=U(29, 35), fields='right')      # G (27,35) D (30,33) S (30,37)
    sh.wire(q3.pin('3'), U(30, 31))
    sh.label('X_BAT', U(30, 31))
    sh.wire(q3.pin('2'), U(30, 39)); sh.power('GND', U(30, 39))
    # VBUS sense divider 100k / 1M into Q3 gate
    r3 = res_v(sh, 'R3', 24, 32, fields='left')
    sh.power('VBUS', r3.pin('1'))
    r4 = res_v(sh, 'R4', 24, 35, fields='left')
    sh.power('GND', r4.pin('2'))
    sh.wire(U(24, 35), q3.pin('1'))
    # VBAT bus: Q2 drain -> Schottky from VBUS, bulk cap, test point
    sh.wire(q2.pin('3'), U(59, 20))
    d1 = sh.place('D1', pin=('1', U(46, 20)), rot=90, fields='left')       # K on VBAT, A up to VBUS
    sh.power('VBUS', d1.pin('2'))
    sh.flag(U(41, 17)); sh.wire(U(41, 17), d1.pin('2'))
    sh.place('TP10', at=U(44, 17), fields='above')         # VBUS test pin, on the flag -> D1 wire
    sh.power('VBAT', U(50, 20))
    cap_down(sh, 'C1', 54, 20)
    sh.place('TP1', at=U(56, 20), fields='left')
    sh.flag(U(59, 20))
    sh.text('Battery only: R2 pulls X_BAT to BAT+ -> Q4 on -> Q1/Q2 on; R1 (1M) + R2 path (~6 uA) is the\n'
            'only load on the pack. VBUS present: Q3 on -> X_BAT low -> Q4 off -> G_BAT rises -> Q1/Q2 open,\n'
            'D1 feeds VBAT (~4.6 V); R2 then draws ~60 uA from the pack. Reverse cells blocked by Q1.',
            U(7, 45), size=1.27)


# ----------------------------------------------------------------------------- B: buck
def cluster_buck(sh):
    sh.frame(*U(63, 8), *U(122, 52), 'B  3.8 V buck (TPS62902, VSET mode) + current measurement point')
    # mirror y: FB/SS/MODE/VIN/EN rows (21..25) on the left, PG/SW/VOS/GND (22..25) on the right
    u1 = sh.place('U1', pin=('6', U(78, 24)), mirror='y', fields='above')
    # FB/VSET 61.9k -> 3.8 V ; MODE/S-CONF 40.2k -> VSET mode, 2.5 MHz, auto PFM
    sh.wire(u1.pin('9'), U(70, 21))
    r6 = res_v(sh, 'R6', 70, 21)
    sh.wire(r6.pin('2'), U(70, 27)); sh.power('GND', U(70, 27))
    sh.wire(u1.pin('7'), U(74, 23))
    r5 = res_v(sh, 'R5', 74, 23, fields='left')
    sh.wire(r5.pin('2'), U(74, 27)); sh.power('GND', U(74, 27))
    sh.nc(u1, '8')                                         # SS/TR open: internal soft start
    # VIN + EN from VBAT
    sh.path(u1.pin('6'), U(76, 24), U(76, 31), U(66, 31)); sh.power('VBAT', U(66, 31))
    sh.wire(u1.pin('5'), U(76, 25))
    sh.nc(u1, '1')                                         # PG open
    # SW -> L1 -> output node (y = 23)
    l1 = sh.place('L1', pin=('1', U(93, 23)), rot=90, fields='above')
    sh.wire(u1.pin('2'), l1.pin('1'))
    sh.wire(l1.pin('2'), U(105, 23))
    sh.path(u1.pin('3'), U(98, 24), U(98, 23))             # VOS senses the output
    sh.wire(u1.pin('4'), U(91, 28)); sh.power('GND', U(91, 28))
    cap_down(sh, 'C2', 103, 23, fields='left')
    sh.label('+3V8_BUCK', U(99, 23))
    # measurement point: J2 with a shunt fitted is the only break in the rail (a 25 mA DIP
    # switch in series with the modem's 0.7 A bursts was not acceptable)
    j2 = sh.place('J2', at=U(108, 31), rot=90, fields='below')
    sh.path(j2.pin('1'), U(108, 27), U(105, 27), U(105, 23))
    sh.path(j2.pin('2'), U(109, 28), U(111, 28), U(111, 23))
    sh.wire(U(111, 23), U(120, 23))
    sh.power('+3V8', U(113, 23))
    sh.flag(U(117, 23))
    sh.place('TP2', at=U(120, 23), fields='right')
    # GND test point + PWR_FLAG for GND
    tp3 = sh.place('TP3', at=U(104, 31), fields='right')
    sh.wire(tp3.pin('1'), U(104, 33)); sh.power('GND', U(104, 33))
    sh.flag(U(100, 33)); sh.wire(U(100, 33), U(104, 33))
    sh.text('S-CONF 40.2k = VSET mode, 2.5 MHz, auto PFM; FB/VSET 61.9k = 3.8 V.\n'
            'v1 had S-CONF = GND (external-FB mode) with FB floating: invalid, fixed here.\n'
            'Input cap is C1 on VBAT (place next to U1 on the PCB). C2 is 10 V 0805 (DC bias).\n'
            'J2: shunt fitted = normal; replace the shunt by an ammeter = total current after the buck.',
            U(64, 44), size=1.27)


# ----------------------------------------------------------------------------- C: LDO
def cluster_ldo(sh):
    sh.frame(*U(124, 8), *U(158, 52), 'C  3.3 V LDO')
    u2 = sh.place('U2', pin=('3', U(137, 22)), fields='above')
    sh.wire(U(131, 22), u2.pin('3')); sh.power('+3V8', U(131, 22))
    cap_down(sh, 'C3', 134, 22)
    sh.wire(u2.pin('2'), U(153, 22))
    cap_down(sh, 'C4', 146, 22)
    sh.power('+3.3V', U(153, 22))
    tp4 = sh.place('TP4', at=U(149, 20), fields='right')
    sh.wire(U(149, 22), tp4.pin('1'))
    sh.wire(u2.pin('1'), U(140, 27)); sh.power('GND', U(140, 27))
    sh.text('XC6206P332MR: 1 uA Iq, 200 mA. Feeds MCU (via SW3), sensors,\n'
            'level shifter B side, buzzer, pull-ups.', U(124, 44), size=1.27)


# ----------------------------------------------------------------------------- D: USB-C
def cluster_usb(sh):
    sh.frame(*U(6, 56), *U(88, 100), 'D  USB-C, ESD, USB 2.0 mux, mode switch')
    j3 = sh.place('J3', at=U(16, 70), fields='above')
    # VBUS (two pads) -> VBUS rail
    sh.wire(j3.pin('A4B9'), U(24, 65))
    sh.wire(j3.pin('B4A9'), U(24, 66))
    sh.path(U(24, 66), U(24, 61)); sh.power('VBUS', U(24, 61))
    # CC pull-downs (UFP)
    sh.wire(j3.pin('A5'), U(29, 68))
    r7 = res_v(sh, 'R7', 29, 68); sh.power('GND', r7.pin('2'))
    sh.wire(j3.pin('B5'), U(27, 69))
    r8 = res_v(sh, 'R8', 27, 69, fields='left'); sh.power('GND', r8.pin('2'))
    # D+/D- (both pad rows) -> ESD, routed below the CC resistors
    u3 = sh.place('U3', at=U(36, 75), fields=('abs', (38.4, 74, 'left'), (33.6, 78, 'right')))
    sh.path(j3.pin('B6'), U(25, 72), U(25, 75), u3.pin('1'))
    sh.label('USBC_D+', U(30, 75), 0)
    sh.wire(j3.pin('A6'), U(24, 71)); sh.wire(U(24, 71), U(24, 72))
    sh.path(j3.pin('A7'), U(23, 74), U(23, 76), u3.pin('3'))
    sh.label('USBC_D-', U(30, 76), 0)
    sh.wire(j3.pin('B7'), U(23, 75))
    sh.nc(j3, 'A8', 'B8')
    # shield / GND pads
    for n in ('A1B12', 'B1A12', '1', '2', '3', '4'):
        p = j3.pin(n)
        sh.wire(p, (p[0], p[1] + GRID))
    sh.wire(U(13, 85), U(18, 85)); sh.power('GND', U(13, 85))
    # ESD power
    sh.path(u3.pin('5'), U(36, 72), U(38, 72)); sh.glabel('VBUS', U(38, 72), 0, 'input')
    sh.wire(u3.pin('2'), U(36, 80)); sh.power('GND', U(36, 80))
    # VBUS_DET divider 68k / 100k
    r10 = res_v(sh, 'R10', 34, 61); sh.power('VBUS', r10.pin('1'))
    r11 = res_v(sh, 'R11', 34, 64); sh.power('GND', r11.pin('2'))
    sh.wire(U(34, 64), U(37, 64)); sh.glabel('VBUS_DET', U(37, 64), 0, 'output')
    # mux
    u4 = sh.place('U4', at=U(48, 74), fields=('abs', (42.6, 69, 'right'), (42.6, 70, 'right')))
    # named so KiCad pairs them (suffix +/-); auto names "Net-(U4-D+)" end in ')' and are not paired
    sh.path(u3.pin('6'), U(40, 75), U(40, 73), u4.pin('1'))
    sh.label('USB0_D+', U(41, 73), 0)
    sh.path(u3.pin('4'), U(41, 76), U(41, 74), u4.pin('2'))
    sh.label('USB0_D-', U(41, 74), 0)
    sh.path(u4.pin('8'), U(43, 80), U(48, 80))             # OE# -> GND (OE high = disconnect)
    sh.wire(u4.pin('3'), U(48, 81)); sh.power('GND', U(48, 81))
    sh.path(u4.pin('10'), U(42, 76), U(42, 86)); sh.glabel('USB_SEL', U(42, 86), 270, 'input')
    r9 = res_v(sh, 'R9', 40, 82, fields='left'); sh.power('GND', r9.pin('2'))
    sh.wire(r9.pin('1'), U(42, 82))
    sh.wire(u4.pin('9'), U(48, 67)); sh.power('+3V3_USB', U(48, 67))
    sh.flag(U(44, 67)); sh.wire(U(44, 67), U(54, 67))
    cap_down(sh, 'C5', 54, 67)
    # HSD2 (SEL = 1) -> CP2102N bridge (USB1 nets), HSD1 (SEL = 0) -> modem (USB2 nets): the
    # "T" pinout then sends the three pairs off in three directions on the board.
    for n, net in (('7', 'USB1_D+'), ('6', 'USB1_D-'), ('5', 'USB2_D+'), ('4', 'USB2_D-')):
        p = u4.pin(n)
        sh.wire(p, (p[0] + 3 * GRID, p[1])); sh.glabel(net, (p[0] + 3 * GRID, p[1]), 0)
    # mode switch: position A = modem (USB_SEL = 0 -> HSD1, VBUS to modem), position C = MCU
    # (USB_SEL = 1 -> HSD2).  Pole 2 only closes in position A.
    sw2 = sh.place('SW2', at=U(62, 86), fields='above')
    sh.wire(sw2.pin('2'), U(57, 85)); sh.glabel('USB_SEL', U(57, 85), 180, 'output')
    sh.path(sw2.pin('1'), U(68, 84), U(68, 82)); sh.power('GND', U(68, 82), rot=180)
    sh.path(sw2.pin('3'), U(70, 86), U(70, 90)); sh.power('+3V3_USB', U(70, 90), rot=180)
    sh.wire(sw2.pin('5'), U(57, 88)); sh.glabel('USB_VBUS', U(57, 88), 180, 'output')
    sh.wire(sw2.pin('4'), U(66, 87)); sh.glabel('VBUS', U(66, 87), 0, 'input')
    sh.nc(sw2, '6')
    sh.text('SW2 A (modem): USB_SEL = GND -> mux HSD1 (modem), VBUS to modem USB_VBUS.\n'
            'SW2 C (MCU): USB_SEL = +3V3_USB -> mux HSD2 (CP2102N); modem sees no USB_VBUS and can sleep.\n'
            'Both USB branches are 90 ohm differential pairs on the PCB. All of this is powered\n'
            'from VBUS only: zero battery drain when unplugged.', U(7, 95), size=1.27)


# ----------------------------------------------------------------------------- E: bridge
def cluster_bridge(sh):
    sh.frame(*U(92, 56), *U(158, 100), 'E  USB-UART bridge + ROM bootloader auto-reset')
    u5 = sh.place('U5', at=U(112, 78), fields=('abs', (113.5, 89, 'left'), (113.5, 90, 'left')))
    # VBUS -> VREGIN + VBUS sense; VDD regulator output = +3V3_USB
    sh.wire(u5.pin('8'), U(104, 74)); sh.power('VBUS', U(104, 74))
    sh.path(u5.pin('7'), U(111, 65), U(103, 65)); sh.power('VBUS', U(103, 65))
    c7 = cap_down(sh, 'C7', 100, 65, fields='left'); sh.wire(c7.pin('1'), U(103, 65))
    sh.path(u5.pin('6'), U(112, 63)); sh.power('+3V3_USB', U(112, 63))
    sh.path(u5.pin('5'), U(113, 65), U(112, 65))
    c6 = cap_down(sh, 'C6', 116, 63); sh.wire(U(112, 63), c6.pin('1'))
    # RSTb: 1k pull-up (the pin is driven low internally at POR / supply events)
    r27 = res_h(sh, 'R27', 103, 69, fields='below')
    sh.wire(r27.pin('2'), u5.pin('9')); sh.power('+3V3_USB', r27.pin('1'))
    sh.wire(u5.pin('2'), U(112, 91)); sh.power('GND', U(112, 91))
    # USB data from mux port 1
    sh.wire(u5.pin('4'), U(104, 75)); sh.glabel('USB1_D-', U(104, 75), 180)
    sh.wire(u5.pin('3'), U(104, 76)); sh.glabel('USB1_D+', U(104, 76), 180)
    # UART to CC2340 ROM bootloader pins (DIO22 = RX, DIO20 = TX) via 10k: with USB unplugged
    # the bridge is unpowered and DIO20 would otherwise push ~3 mA into its RXD clamp diode
    r12 = res_h(sh, 'R12', 120, 69, fields='above')
    sh.wire(u5.pin('21'), r12.pin('1'))
    sh.wire(r12.pin('2'), U(123, 69)); sh.glabel('CC_USB_RX', U(123, 69), 0, 'output')
    r13 = res_h(sh, 'R13', 126, 70, fields='below')
    sh.wire(u5.pin('20'), r13.pin('1'))
    sh.wire(r13.pin('2'), U(131, 70)); sh.glabel('CC_USB_TX', U(131, 70), 0, 'input')
    sh.wire(u5.pin('19'), U(119, 71)); sh.glabel('USB_RTS', U(119, 71), 0, 'output')
    sh.wire(u5.pin('23'), U(119, 74)); sh.glabel('USB_DTR', U(119, 74), 0, 'output')
    sh.nc(u5, '18', '22', '24', '1', '17', '15', '14', '13', '12', '11')
    # auto-reset: DTR -> Q5 -> RESET (emitter RTS), RTS -> Q6 -> FLASH (emitter DTR)
    q5 = sh.place('Q5', at=U(133, 86), fields='right')     # B (131,86) C (134,84) E (134,88)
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
    sh.text('CP2102N powered from VBUS only (VREGIN); +3V3_USB also feeds the mux. R27 1k on RSTb.\n'
            'ESP32-style auto-reset: DTR=0,RTS=1 -> RESET low; DTR=1,RTS=0 -> ccFLASH low (bootloader\n'
            'backdoor DIO23). Both asserted = nothing, so terminals do not hold the MCU in reset.\n'
            'ROM bootloader default UART: RX DIO22 / TX DIO20 (serialIoCfgIndex 2).', U(93, 99), size=1.27)


def build():
    sh = Sheet('power_usb.kicad_sch', 'oroc_v2 - Power and USB', 2, sheet_uuid=SHEET_UUID)
    cluster_battery(sh)
    cluster_buck(sh)
    cluster_ldo(sh)
    cluster_usb(sh)
    cluster_bridge(sh)
    sh.finalize()
    return sh
