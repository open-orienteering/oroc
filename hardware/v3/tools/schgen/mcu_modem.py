"""Sheet 2: CC2340 module + 2 MB SPI NOR flash, A7683E modem + load switch, discrete shifters, SIM, sensors, buzzer.

Coordinates in grid units (2.54 mm), see power_usb.py.
"""
from sheet import Sheet, GRID
from power_usb import U, cap_down, res_v, res_h

SHEET_UUID = '7f1d7f3e-7a1a-5b5e-9c0a-0a0b0c0d0e32'


def side_labels(sh, part, rows, x_label, rot, shape='bidirectional'):
    """Wire pins (number -> net) straight out to a global label at x_label."""
    for num, net in rows:
        p = part.pin(num)
        q = (x_label * GRID, p[1])
        sh.wire(p, q)
        sh.glabel(net, q, rot, shape)


# ----------------------------------------------------------------------------- F: MCU + OTA flash
def cluster_mcu(sh):
    sh.frame(*U(6, 8), *U(69, 64), 'F  CC2340R5 module (direct +3.3V), SWD, VOLTMETER, 2 MB SPI flash')
    u6 = sh.place('U6', at=U(39, 36), fields='above')
    # left column (x = 34)
    sh.wire(u6.pin('1'), U(32, 29)); sh.wire(u6.pin('2'), U(32, 30))
    sh.wire(U(32, 30), U(32, 27)); sh.power('GND', U(32, 27), rot=180)
    side_labels(sh, u6, [('3', 'MODEM_STATUS_N'), ('4', 'VBUS_DET'), ('5', 'FLASH_SCLK'), ('6', 'HALL_OUT'),
                         ('7', 'UART_RX'), ('8', 'UART_TX'), ('9', 'BUZZER'), ('10', 'MODEM_EN')], 32, 180)
    sh.path(u6.pin('11'), U(25, 39), U(25, 37)); sh.power('GND', U(25, 37), rot=180)
    sh.path(u6.pin('13'), U(27, 41), U(27, 43)); sh.power('GND', U(27, 43))
    # Direct +3.3V rail (SW3 removed for cost/FX headroom)
    sh.wire(U(14, 40), u6.pin('12'))
    sh.power('+3.3V', U(14, 40))
    cap_down(sh, 'C8', 18, 40, fields='left')
    cap_down(sh, 'C9', 21, 40)
    sh.glabel('ccRESET', u6.pin('14'), 180, 'input')
    sh.wire(u6.pin('15'), U(32, 43)); sh.glabel('SWDIO', U(32, 43), 180)
    # right column (x = 44)
    side_labels(sh, u6, [('30', 'MODEM_DISCH'), ('29', 'FLASH_CS'), ('28', 'CC_USB_RX'), ('27', 'ACCEL_INT2'),
                         ('26', 'ACCEL_INT1'), ('25', 'MCU_SDA'), ('24', 'MCU_SCL'), ('23', 'MODEM_DTR'),
                         ('22', 'ccFLASH')], 47, 0)
    # DIO5 = VOLTMETER: VBAT / (10M + 4.7M), ~0.4 uA (Preferred 0402/0603), C21 reservoir
    sh.wire(u6.pin('21'), U(59, 38))
    r18 = res_v(sh, 'R18', 59, 35); sh.power('VBAT', r18.pin('1'))
    r19 = res_v(sh, 'R19', 59, 38, fields='left'); sh.power('GND', r19.pin('2'))
    sh.wire(U(59, 38), U(62, 38))
    cap_down(sh, 'C21', 62, 38)
    side_labels(sh, u6, [('20', 'FLASH_MISO'), ('19', 'CC_USB_TX'), ('18', 'FLASH_MOSI'), ('17', 'MODEM_PWRKEY'),
                         ('16', 'SWDCK')], 47, 0)
    # pull-ups for ccRESET and ccFLASH to +3.3V
    r16 = res_v(sh, 'R16', 50, 48); sh.power('+3.3V', r16.pin('1'))
    sh.wire(r16.pin('2'), U(50, 52)); sh.glabel('ccRESET', U(50, 52), 270, 'input')
    r17 = res_v(sh, 'R17', 55, 48); sh.power('+3.3V', r17.pin('1'))
    sh.wire(r17.pin('2'), U(55, 52)); sh.glabel('ccFLASH', U(55, 52), 270, 'input')
    # Tag-Connect SWD (pads only, $0 BOM)
    j4 = sh.place('J4', at=U(18, 55), fields='left')
    sh.wire(j4.pin('1'), U(17, 49)); sh.power('+3.3V', U(17, 49))
    sh.wire(j4.pin('5'), U(17, 61)); sh.power('GND', U(17, 61))
    sh.nc(j4, '6')
    sh.wire(j4.pin('3'), U(24, 53)); sh.glabel('ccRESET', U(24, 53), 0, 'input')
    sh.wire(j4.pin('4'), U(24, 55)); sh.glabel('SWDCK', U(24, 55), 0)
    sh.wire(j4.pin('2'), U(24, 56)); sh.glabel('SWDIO', U(24, 56), 0)
    # 2 MB SPI NOR flash (P25Q16H) for OTA staging — SPI0 pins DIO6/8/19/21 avoid ROM bootloader SPI set
    u13 = sh.place('U13', at=U(19, 19), fields='above')
    sh.wire(u13.pin('8'), U(19, 12)); sh.power('+3.3V', U(19, 12))
    sh.wire(U(19, 12), U(24, 12))
    cap_down(sh, 'C25', 24, 12)
    sh.wire(u13.pin('4'), U(19, 26)); sh.power('GND', U(19, 26))
    side_labels(sh, u13, [('1', 'FLASH_CS'), ('6', 'FLASH_SCLK'), ('5', 'FLASH_MOSI'), ('2', 'FLASH_MISO')], 12, 180)
    r29 = res_v(sh, 'R29', 13, 14, fields='left'); sh.power('+3.3V', r29.pin('1'))
    sh.wire(r29.pin('2'), U(13, 17))                       # joins FLASH_CS wire at y=17
    # WP# (pin 3) + HOLD# (pin 7) pulled high to +3.3V via shared R41 (10k)
    r41 = res_v(sh, 'R41', 30, 15); sh.power('+3.3V', r41.pin('1'))
    sh.wire(u13.pin('3'), U(30, 18))
    sh.wire(u13.pin('7'), U(30, 20))
    sh.wire(U(30, 18), U(30, 20))
    # test points
    tp5 = sh.place('TP5', at=U(60, 50), fields='right')
    sh.wire(tp5.pin('1'), U(60, 52)); sh.glabel('UART_RX', U(60, 52), 270)
    tp6 = sh.place('TP6', at=U(65, 50), fields='right')
    sh.wire(tp6.pin('1'), U(65, 52)); sh.glabel('HALL_OUT', U(65, 52), 270)
    sh.text('ROM bootloader: DIO22 RX / DIO20 TX, backdoor DIO23 (ccFLASH) active low.\n'
            'SPI0 flash (P25Q16H): CS=DIO6, SCLK=DIO8, MOSI=DIO19, MISO=DIO21 (no ROM SPI conflict).\n'
            'Direct +3.3V (no SW3). First flash via J4 SWD writes CCFG; then USB/OTA.',
            U(30, 61.5), size=1.27)


# ----------------------------------------------------------------------------- H: discrete Basic shifters
def cluster_shifter(sh):
    sh.frame(*U(72, 8), *U(102, 64), 'H  Discrete Basic 1.8 V <-> 3.3 V shifters')
    # 1. UART_TX (3.3 V) -> M_RXD (1.72 V, 0.34 mA while TX idles high): 4.7k / 5.1k divider
    r30 = res_h(sh, 'R30', 81, 15, fields='above')
    sh.wire(U(79, 15), r30.pin('1')); sh.glabel('UART_TX', U(79, 15), 180, 'input')
    sh.wire(r30.pin('2'), U(92, 15)); sh.glabel('M_RXD', U(92, 15), 0, 'output')
    r31 = res_v(sh, 'R31', 87, 15); sh.power('GND', r31.pin('2'))
    # 2. MODEM_DTR (3.3 V) -> M_DTR (1.65 V): 10k / 10k divider, stiff enough to pull DTR low
    #    against the module's 55-121k internal pull-up (VIL 0.54 V)
    r32 = res_h(sh, 'R32', 81, 25, fields='above')
    sh.wire(U(79, 25), r32.pin('1')); sh.glabel('MODEM_DTR', U(79, 25), 180, 'input')
    sh.wire(r32.pin('2'), U(92, 25)); sh.glabel('M_DTR', U(92, 25), 0, 'output')
    r33 = res_v(sh, 'R33', 87, 25); sh.power('GND', r33.pin('2'))
    # 3. M_TXD (1.8 V) -> UART_RX (3.3 V): non-inverting common-base MMBT3904
    q9 = sh.place('Q9', at=U(87, 39), fields='right')      # B=(85,39) C=(88,37) E=(88,41)
    r34 = res_h(sh, 'R34', 80, 39, fields='above')
    sh.wire(r34.pin('2'), q9.pin('1'))
    sh.wire(r34.pin('1'), U(79, 39)); sh.glabel('VDD_EXT', U(79, 39), 180, 'input')
    r35 = res_v(sh, 'R35', 88, 33); sh.power('+3.3V', r35.pin('1'))
    sh.wire(r35.pin('2'), q9.pin('3'))
    sh.wire(U(88, 36), U(92, 36)); sh.glabel('UART_RX', U(92, 36), 0, 'output')
    sh.wire(q9.pin('2'), U(88, 43)); sh.wire(U(88, 43), U(92, 43)); sh.glabel('M_TXD', U(92, 43), 0, 'input')
    # 4. VDD_EXT (1.8 V) -> MODEM_STATUS_N (active-low open-collector MMBT3904, 0 uA when off)
    q10 = sh.place('Q10', at=U(87, 53), fields='right')    # B=(85,53) C=(88,51) E=(88,55)
    r36 = res_h(sh, 'R36', 80, 53, fields='above')
    sh.wire(r36.pin('2'), q10.pin('1'))
    sh.wire(r36.pin('1'), U(79, 53)); sh.glabel('VDD_EXT', U(79, 53), 180, 'input')
    r37 = res_v(sh, 'R37', 88, 47); sh.power('+3.3V', r37.pin('1'))
    sh.wire(r37.pin('2'), q10.pin('3'))
    sh.wire(U(88, 50), U(92, 50)); sh.glabel('MODEM_STATUS_N', U(92, 50), 0, 'output')
    sh.wire(q10.pin('2'), U(88, 57)); sh.power('GND', U(88, 57))
    sh.text('Discrete shifters, all Basic parts. Q9 non-inverting;\n'
            'Q10 active-low (0 = modem on). 0 uA with the modem\n'
            'off while firmware holds UART_TX and DTR low.', U(73, 62.5), size=1.27)


# ----------------------------------------------------------------------------- G: modem + load switch
def cluster_modem(sh):
    sh.frame(*U(104, 8), *U(158, 72), 'G  A7683E LTE Cat-1 bis modem + soft-start load switch')
    # High-side load switch: +3V8 -> Q11 (AO3401A, S=pin2 left, D=pin3 right, G=pin1 bottom) -> VBAT_MODEM
    q11 = sh.place('Q11', at=U(118, 15), rot=270, mirror='x', fields='above')   # S=(116,14) D=(120,14) G=(118,17)
    sh.wire(U(106, 14), q11.pin('2')); sh.power('+3V8', U(106, 14))
    r38 = res_v(sh, 'R38', 108, 14, fields='left')         # 100k S-G pull-up
    sh.wire(r38.pin('2'), U(108, 17)); sh.wire(U(108, 17), q11.pin('1'))
    c22 = cap_down(sh, 'C22', 114, 14, gnd=False, fields='right')  # 2 x 1 uF S-G: 18 ms gate ramp limits the inrush
    sh.wire(c22.pin('2'), U(114, 17))
    c29 = cap_down(sh, 'C29', 112, 14, gnd=False, fields='left')
    sh.wire(c29.pin('2'), U(112, 17))
    # Q12 (2N7002) drives Q11 gate via R39 (10k)
    r39 = res_v(sh, 'R39', 118, 17, fields='right')
    q12 = sh.place('Q12', at=U(117, 22), fields='right')   # G=(115,22) D=(118,20) S=(118,24)
    sh.wire(q12.pin('2'), U(118, 26)); sh.power('GND', U(118, 26))
    sh.wire(q12.pin('1'), U(111, 22)); sh.glabel('MODEM_EN', U(111, 22), 180, 'input')
    r40 = res_v(sh, 'R40', 113, 22, fields='left'); sh.power('GND', r40.pin('2'))
    # VBAT_MODEM discharge: driven by DIO7 (MODEM_DISCH) after Q11 has opened (firmware waits 450 ms).
    # R27 = 100R: time constant 14-19 ms with 140-190 uF effective, below 100 mV after 52-70 ms, 1.4 mJ.
    q13 = sh.place('Q13', at=U(128, 23), fields='right')   # G=(126,23) D=(129,21) S=(129,25)
    sh.path(q13.pin('1'), U(120, 23), U(120, 26)); sh.glabel('MODEM_DISCH', U(120, 26), 270, 'input')
    r43 = res_v(sh, 'R43', 125, 23, fields='left'); sh.power('GND', r43.pin('2'))
    r27 = res_v(sh, 'R27', 129, 18, fields='left')         # pin 2 lands on Q13 drain
    sh.wire(r27.pin('1'), U(129, 14))
    sh.wire(q13.pin('2'), U(129, 27)); sh.power('GND', U(129, 27))
    # VBAT_MODEM rail + 4x 47uF Basic bulk + HF/RF bypass
    sh.wire(q11.pin('3'), U(153, 14))
    sh.power('VBAT_MODEM', U(124, 14))
    sh.flag(U(129, 14))
    cap_down(sh, 'C10', 132, 14)
    cap_down(sh, 'C26', 136, 14)
    cap_down(sh, 'C27', 140, 14)
    cap_down(sh, 'C28', 144, 14)
    cap_down(sh, 'C11', 148, 14)
    cap_down(sh, 'C12', 153, 14)
    # A7683E module
    u7 = sh.place('U7', at=U(134, 46), fields='above')
    sh.wire(u7.pin('34'), U(124, 36)); sh.wire(u7.pin('35'), U(124, 37))
    sh.path(U(124, 37), U(124, 33)); sh.power('VBAT_MODEM', U(124, 33))
    # PWRKEY open-drain via Q7
    q7 = sh.place('Q7', at=U(115, 41), fields='right')     # G=(113,41) D=(116,39) S=(116,43)
    sh.wire(u7.pin('39'), q7.pin('3'))
    sh.wire(q7.pin('2'), U(116, 45)); sh.power('GND', U(116, 45))
    sh.wire(q7.pin('1'), U(110, 41)); sh.glabel('MODEM_PWRKEY', U(110, 41), 180, 'input')
    r20 = res_v(sh, 'R20', 112, 41, fields='left'); sh.power('GND', r20.pin('2'))
    # RESET test pin
    sh.wire(u7.pin('83'), U(124, 40)); sh.glabel('M_RESET', U(124, 40), 180, 'input')
    tp8 = sh.place('TP8', at=U(111, 32), fields='left')
    sh.wire(tp8.pin('1'), U(113, 32)); sh.glabel('M_RESET', U(113, 32), 0, 'output')
    # UART1 + DTR to discrete shifters
    side_labels(sh, u7, [('1', 'M_TXD'), ('2', 'M_RXD'), ('6', 'M_DTR')], 124, 180)
    sh.nc(u7, '3', '4', '38')                              # RTS, CTS, ADC unused
    # Modem USB recovery test pins (DNP, vertically separated)
    tp18 = sh.place('TP18', at=U(113, 49), fields='left')
    sh.wire(u7.pin('25'), tp18.pin('1'))
    tp19 = sh.place('TP19', at=U(113, 52), fields='left')
    sh.path(u7.pin('26'), U(116, 50), U(116, 52), tp19.pin('1'))
    # USB_VBUS (attach detect), BOOT_CFG (forced download) and DEBUG_TXD: SIMCom asks for test points so the
    # module can be updated or recovered over USB (TP18/TP19 are useless without USB_VBUS).
    side_labels(sh, u7, [('24', 'M_USB_VBUS'), ('82', 'M_BOOT_CFG')], 124, 180, 'input')
    side_labels(sh, u7, [('85', 'M_DBG_TXD')], 146, 0, 'output')
    for i, (ref, net) in enumerate([('TP20', 'M_USB_VBUS'), ('TP21', 'M_BOOT_CFG'), ('TP22', 'M_DBG_TXD')]):
        tp = sh.place(ref, at=U(108 + 6 * i, 58), fields='above')
        sh.wire(tp.pin('1'), U(108 + 6 * i, 60)); sh.glabel(net, U(108 + 6 * i, 60), 270)
    # RF: pi network (33 pF series = DC block / ESD, shunts DNP pointing UP to stay clear of VDD_EXT below)
    c15 = res_h(sh, 'C15', 145, 36, fields='below')
    sh.wire(u7.pin('32'), c15.pin('1'))
    j5 = sh.place('J5', at=U(154, 36), fields='right')
    sh.wire(c15.pin('2'), j5.pin('1'))
    sh.path(j5.pin('2'), U(156, 38)); sh.power('GND', U(156, 38))
    c13 = sh.place('C13', pin=('1', U(144, 36)), rot=180, fields='left'); sh.power('GND', c13.pin('2'), rot=180)
    c14 = sh.place('C14', pin=('1', U(150, 36)), rot=180, fields='right'); sh.power('GND', c14.pin('2'), rot=180)
    # VDD_EXT + NETLIGHT + SIM1
    side_labels(sh, u7, [('40', 'VDD_EXT')], 146, 0, 'output')
    tp7 = sh.place('TP7', at=U(150, 41), fields='right')
    sh.path(u7.pin('41'), U(148, 40), U(148, 41), tp7.pin('1'))
    sh.nc(u7, '42', '14', '65', '64')                      # STATUS (using VDD_EXT), SIM_DET, I2C
    tp9 = sh.place('TP9', at=U(154, 54), fields='right')
    sh.wire(tp9.pin('1'), U(154, 56)); sh.glabel('VDD_EXT', U(154, 56), 270, 'input')
    side_labels(sh, u7, [('18', 'SIM_VDD'), ('15', 'SIM_DATA'), ('16', 'SIM_CLK'), ('17', 'SIM_RST')], 146, 0)
    sh.wire(u7.pin('8'), U(134, 57)); sh.power('GND', U(134, 57))
    sh.text('MODEM_EN (DIO15) enables Q11 high-side switch (C22+C29 / R39: 18 ms gate ramp, ~1 A inrush, simulated) -> ~0 uA off.\n'
            'MODEM_DISCH (DIO7) turns Q13/R27 on 450 ms after MODEM_EN falls: below 100 mV in ~60 ms. 4x 47uF 10V 1206 bulk.\n'
            'TP8, TP18-TP22: unpopulated RESET, USB (VBUS/DP/DM), BOOT_CFG and DEBUG_TXD recovery pads.',
            U(105, 69.5), size=1.27)


# ----------------------------------------------------------------------------- I: SIM
def cluster_sim(sh):
    sh.frame(*U(104, 74), *U(158, 100), 'I  Nano SIM with SRV05-4 Preferred ESD')
    # U9 (SRV05-4) on left, J6 (SMN-303) on right, connected via clean global labels (no crossings)
    u9 = sh.place('U9', at=U(118, 86), fields=('abs', (121.5, 82.0, 'left'), (121.5, 83.2, 'left')))
    sh.wire(u9.pin('5'), U(118, 80)); sh.glabel('SIM_VDD', U(118, 80), 90)
    sh.wire(u9.pin('1'), U(112, 85)); sh.glabel('SIM_RST', U(112, 85), 180)
    sh.wire(u9.pin('3'), U(112, 87)); sh.glabel('SIM_CLK', U(112, 87), 180)
    sh.wire(u9.pin('4'), U(124, 87)); sh.glabel('SIM_DATA', U(124, 87), 0)
    sh.nc(u9, '6')
    sh.wire(u9.pin('2'), U(118, 92)); sh.power('GND', U(118, 92))
    j6 = sh.place('J6', at=U(144, 83), fields='above')
    sh.wire(U(132, 82), j6.pin('C1')); sh.glabel('SIM_VDD', U(132, 82), 180)
    c16 = sh.place('C16', pin=('2', U(135, 82)), fields='right')
    sh.power('GND', c16.pin('1'), rot=180)
    sh.wire(U(132, 83), j6.pin('C2')); sh.glabel('SIM_RST', U(132, 83), 180)
    sh.wire(U(132, 84), j6.pin('C3')); sh.glabel('SIM_CLK', U(132, 84), 180)
    sh.wire(j6.pin('C7'), U(152, 84)); sh.glabel('SIM_DATA', U(152, 84), 0)
    sh.path(j6.pin('C5'), U(152, 82), U(152, 80)); sh.power('GND', U(152, 80), rot=180)
    sh.nc(j6, 'CD', 'C6')
    for n in ('8', '9', '10', '11'):
        sh.wire(j6.pin(n), (j6.pin(n)[0], 89 * GRID))
    sh.wire(U(142, 89), U(146, 89))
    sh.wire(U(144, 89), U(144, 91)); sh.power('GND', U(144, 91))
    sh.text('SRV05-4 (same part as U3) provides <1 pF ESD protection on SIM lines.',
            U(105, 98.5), size=1.27)


# ----------------------------------------------------------------------------- J: sensors + buzzer
def cluster_sensors(sh):
    sh.frame(*U(6, 66), *U(102, 100), 'J  Accelerometer (LIS2DH12TR), Hall switch, buzzer')
    u10 = sh.place('U10', at=U(22, 82), fields='topright')
    sh.path(u10.pin('2'), U(12, 80), U(12, 78)); sh.power('+3.3V', U(12, 78))
    sh.glabel('I2C_SDA', u10.pin('4'), 180)
    # SA0 strapped HIGH (address 0x19): the pin has an internal ~23k pull-up, so strapping it to GND
    # would cost ~0.14 mA unless firmware disconnects the pull-up.
    sh.path(u10.pin('3'), U(12, 82), U(12, 80))
    sh.glabel('I2C_SCL', u10.pin('1'), 180)
    sh.wire(u10.pin('9'), U(22, 75)); sh.power('+3.3V', U(22, 75))
    sh.path(u10.pin('10'), U(23, 76), U(22, 76))
    c17 = cap_down(sh, 'C17', 32, 75); sh.wire(U(22, 75), c17.pin('1'))
    sh.wire(u10.pin('6'), U(22, 89)); sh.power('GND', U(22, 89))
    side_labels(sh, u10, [('12', 'ACCEL_INT1'), ('11', 'ACCEL_INT2')], 30, 0, 'output')
    sh.path(u10.pin('5'), U(29, 85), U(29, 87)); sh.power('GND', U(29, 87))
    # I2C pull-ups to +3.3V
    r22 = res_v(sh, 'R22', 36, 71); sh.power('+3.3V', r22.pin('1'))
    sh.glabel('I2C_SDA', r22.pin('2'), 270)
    r23 = res_v(sh, 'R23', 40, 71); sh.power('+3.3V', r23.pin('1'))
    sh.glabel('I2C_SCL', r23.pin('2'), 270)
    # Series resistors between the MCU pins and the bus (TI erratum I2C_01, see parts.py)
    r44 = res_h(sh, 'R44', 34, 92, fields='above')
    sh.glabel('MCU_SCL', r44.pin('1'), 180); sh.glabel('I2C_SCL', r44.pin('2'), 0)
    r45 = res_h(sh, 'R45', 34, 96, fields='above')
    sh.glabel('MCU_SDA', r45.pin('1'), 180); sh.glabel('I2C_SDA', r45.pin('2'), 0)
    # Hall switch
    u11 = sh.place('U11', at=U(47, 82), fields='left')
    sh.wire(u11.pin('1'), U(46, 76)); sh.power('+3.3V', U(46, 76))
    c18 = cap_down(sh, 'C18', 51, 76, fields='left'); sh.wire(U(46, 76), c18.pin('1'))
    sh.wire(u11.pin('3'), U(46, 88)); sh.power('GND', U(46, 88))
    sh.wire(u11.pin('2'), U(55, 82)); sh.glabel('HALL_OUT', U(55, 82), 0, 'output')
    # Buzzer from +3V8
    bz = sh.place('BZ1', at=U(68, 78), fields='left')
    sh.power('+3V8', bz.pin('1'))
    d2 = sh.place('D2', at=U(72, 77.5), rot=270, fields='right')
    sh.wire(bz.pin('1'), d2.pin('1'))
    q8 = sh.place('Q8', at=U(67, 84), fields='right')
    sh.wire(bz.pin('2'), q8.pin('3'))
    sh.path(d2.pin('2'), U(72, 82), U(68, 82))
    sh.wire(q8.pin('2'), U(68, 88)); sh.power('GND', U(68, 88))
    c30 = res_h(sh, 'C30', 61, 84, fields='above')         # gate AC coupling: a stuck-high pin cannot hold BZ1 on
    sh.wire(c30.pin('2'), U(65, 84))
    sh.wire(c30.pin('1'), U(59, 84)); sh.glabel('BUZZER', U(59, 84), 180, 'input')
    r26 = res_v(sh, 'R26', 65, 84, fields='left'); sh.power('GND', r26.pin('2'))
    # debug pins (unpopulated 2.54 mm header positions)
    for i, (ref, net) in enumerate([('TP11', 'UART_TX'), ('TP12', 'I2C_SCL'), ('TP13', 'I2C_SDA'),
                                    ('TP14', 'MODEM_EN'), ('TP15', 'MODEM_PWRKEY'), ('TP16', 'MODEM_STATUS_N')]):
        x, y = 78 + 7 * (i % 3), 72 + 12 * (i // 3)
        tp = sh.place(ref, at=U(x, y), fields='above')
        sh.wire(tp.pin('1'), U(x, y + 2)); sh.glabel(net, U(x, y + 2), 270)
    tp17 = sh.place('TP17', at=U(99, 72), fields='above')
    sh.wire(tp17.pin('1'), U(99, 74)); sh.power('GND', U(99, 74))
    sh.text('Debug pins: 2.54 mm holes, not fitted.\nTP17 = probe ground.', U(77, 96), size=1.27)
    sh.text('LIS2DH12TR (WHO_AM_I=0x33, ~3 uA at 10 Hz), SA0 = +3.3V -> I2C address 0x19.\n'
            'BZ1 on +3V8 via Q8 (AO3400A) / D2; gate AC-coupled by C30 (1 s with R26). U11 DRV5032FA push-pull (1.6 uA).',
            U(7, 98.5), size=1.27)


def build():
    sh = Sheet('mcu_modem.kicad_sch', 'oroc_v3 - MCU, modem, sensors', 3, sheet_uuid=SHEET_UUID)
    cluster_mcu(sh)
    cluster_shifter(sh)
    cluster_modem(sh)
    cluster_sim(sh)
    cluster_sensors(sh)
    sh.finalize()
    return sh
