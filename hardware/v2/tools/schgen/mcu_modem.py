"""Sheet 2: CC2340 module, SIM7080G modem, level shifter, SIM, sensors, buzzer.

Coordinates in grid units (2.54 mm), see power_usb.py.
"""
from sheet import Sheet, GRID
from power_usb import U, cap_down, res_v, res_h

SHEET_UUID = '7f1d7f3e-7a1a-5b5e-9c0a-0a0b0c0d0e22'


def side_labels(sh, part, rows, x_label, rot, shape='bidirectional'):
    """Wire pins (number -> net) straight out to a global label at x_label."""
    for num, net in rows:
        p = part.pin(num)
        q = (x_label * GRID, p[1])
        sh.wire(p, q)
        sh.glabel(net, q, rot, shape)


# ----------------------------------------------------------------------------- F: MCU
def cluster_mcu(sh):
    sh.frame(*U(6, 8), *U(69, 62), 'F  CC2340R5 module (RF-BM-2340B1), SWD, VOLTMETER divider')
    u6 = sh.place('U6', at=U(38, 34), fields='above')
    # left column (x = 33)
    sh.wire(u6.pin('1'), U(31, 27)); sh.wire(u6.pin('2'), U(31, 28))
    sh.wire(U(31, 28), U(31, 25)); sh.power('GND', U(31, 25), rot=180)
    side_labels(sh, u6, [('3', 'USB_SEL'), ('4', 'VBUS_DET'), ('5', 'UART_RTS'), ('6', 'HALL_OUT'),
                         ('7', 'UART_RX'), ('8', 'UART_TX'), ('9', 'BUZZER')], 31, 180)
    sh.nc(u6, '10')                                                    # DIO15 spare
    sh.path(u6.pin('11'), U(25, 37), U(25, 35)); sh.power('GND', U(25, 35), rot=180)
    sh.path(u6.pin('13'), U(27, 39), U(27, 41)); sh.power('GND', U(27, 41))
    # VCC via SW3 with decoupling, PWR_FLAG and the MCU_VCC net for the SWD header
    sw3 = sh.place('SW3', at=U(13, 38), fields='above')
    sh.wire(U(8, 38), sw3.pin('1')); sh.power('+3.3V', U(8, 38))
    sh.wire(sw3.pin('2'), U(29, 38)); sh.wire(U(29, 38), u6.pin('12'))
    cap_down(sh, 'C8', 18, 38, fields='left')
    cap_down(sh, 'C9', 21, 38)
    sh.flag(U(22, 38))
    sh.power('MCU_VCC', U(29, 38))
    sh.glabel('ccRESET', u6.pin('14'), 180, 'input')
    sh.wire(u6.pin('15'), U(31, 41)); sh.glabel('SWDIO', U(31, 41), 180)
    # right column (x = 43)
    sh.nc(u6, '30', '29')                                              # DIO7, DIO6 spare
    side_labels(sh, u6, [('28', 'CC_USB_RX'), ('27', 'ACCEL_INT2'), ('26', 'ACCEL_INT1'), ('25', 'I2C_SDA'),
                         ('24', 'I2C_SCL'), ('23', 'MODEM_DTR'), ('22', 'ccFLASH')], 46, 0)
    # DIO5 = VOLTMETER: VBAT / (10M + 4.7M), ~0.4 uA, measured against the internal reference;
    # C21 is the charge reservoir for the ADC sample-and-hold (source impedance ~3 Mohm)
    sh.wire(u6.pin('21'), U(58, 36))
    r18 = res_v(sh, 'R18', 58, 33); sh.power('VBAT', r18.pin('1'))
    r19 = res_v(sh, 'R19', 58, 36, fields='left'); sh.power('GND', r19.pin('2'))
    sh.wire(U(58, 36), U(61, 36))
    cap_down(sh, 'C21', 61, 36)
    side_labels(sh, u6, [('20', 'UART_CTS'), ('19', 'CC_USB_TX'), ('18', 'MODEM_STATUS'), ('17', 'MODEM_PWRKEY'),
                         ('16', 'SWDCK')], 46, 0)
    # pull-ups for the two bootloader-control lines driven by the open-collector auto-reset;
    # from MCU_VCC so that SW3 open really leaves the module unpowered
    r16 = res_v(sh, 'R16', 50, 46); sh.power('MCU_VCC', r16.pin('1'))
    sh.wire(r16.pin('2'), U(50, 50)); sh.glabel('ccRESET', U(50, 50), 270, 'input')
    r17 = res_v(sh, 'R17', 54, 46); sh.power('MCU_VCC', r17.pin('1'))
    sh.wire(r17.pin('2'), U(54, 50)); sh.glabel('ccFLASH', U(54, 50), 270, 'input')
    # Tag-Connect SWD
    j4 = sh.place('J4', at=U(20, 54), fields='left')
    sh.wire(j4.pin('1'), U(19, 48)); sh.power('MCU_VCC', U(19, 48))
    sh.wire(j4.pin('5'), U(19, 60)); sh.power('GND', U(19, 60))
    sh.nc(j4, '6')                                                     # SWO (23,56)
    sh.wire(j4.pin('3'), U(26, 52)); sh.glabel('ccRESET', U(26, 52), 0, 'input')
    sh.wire(j4.pin('4'), U(26, 54)); sh.glabel('SWDCK', U(26, 54), 0)
    sh.wire(j4.pin('2'), U(26, 55)); sh.glabel('SWDIO', U(26, 55), 0)
    # test points
    tp5 = sh.place('TP5', at=U(60, 50), fields='right')
    sh.wire(tp5.pin('1'), U(60, 52)); sh.glabel('UART_RX', U(60, 52), 270)
    tp6 = sh.place('TP6', at=U(65, 50), fields='right')
    sh.wire(tp6.pin('1'), U(65, 52)); sh.glabel('HALL_OUT', U(65, 52), 270)
    sh.text('ROM bootloader: DIO22 RX / DIO20 TX, backdoor DIO23 (ccFLASH) active low.\n'
            'SW3 open: MCU_VCC (module, J4, R16/R17, I2C pull-ups, U8 B side) is unpowered.\n'
            'DIO5 VOLTMETER: 10M / 4.7M from VBAT (~0.4 uA at 6 V), C21 reservoir; use long sample times.',
            U(30, 59.5), size=1.27)


# ----------------------------------------------------------------------------- H: level shifter
def cluster_shifter(sh):
    sh.frame(*U(72, 8), *U(102, 40), 'H  1.8 V <-> 3.3 V level shifter')
    u8 = sh.place('U8', at=U(86, 26), fields='topright')
    # A side = modem (1.8 V VDD_EXT), B side = MCU (MCU_VCC); OE pulled up to VCCA through an
    # RC so the outputs are enabled only after both rails are up (TI: never hard-tie OE)
    sh.path(u8.pin('2'), U(85, 18), U(77, 18)); sh.glabel('VDD_EXT', U(77, 18), 180, 'input')
    sh.path(u8.pin('8'), U(81, 23), U(81, 21))
    r28 = res_v(sh, 'R28', 81, 18, fields='left')
    sh.wire(U(81, 21), U(74, 21))
    cap_down(sh, 'C19', 74, 21, fields='left')
    c15 = sh.place('C15', pin=('2', U(79, 18)), fields='right')
    sh.power('GND', c15.pin('1'), rot=180)
    sh.wire(u8.pin('15'), U(87, 18)); sh.power('MCU_VCC', U(87, 18))
    sh.wire(U(87, 18), U(89, 18))
    c20 = sh.place('C20', pin=('1', U(89, 18)), rot=90, fields='above')
    sh.power('GND', c20.pin('2'))
    side_labels(sh, u8, [('1', 'M_TXD'), ('3', 'M_RXD'), ('4', 'M_RTS'), ('5', 'M_CTS'), ('6', 'M_DTR'), ('7', 'M_STATUS')], 79, 180)
    # channel 1: modem TXD (U7.1, output) -> MCU RXD (DIO12, UART0RXD only); channel 2: MCU TXD
    # (DIO13, UART0TXD only) -> modem RXD (U7.2, input).  The CC2340 IOC mux is fixed, so the
    # crossing has to be here.
    side_labels(sh, u8, [('16', 'UART_RX'), ('14', 'UART_TX'), ('13', 'UART_RTS'), ('12', 'UART_CTS'),
                         ('11', 'MODEM_DTR'), ('10', 'MODEM_STATUS')], 93, 0)
    sh.wire(u8.pin('9'), U(86, 34)); sh.power('GND', U(86, 34))
    sh.text('TXB0106 auto-direction. A side from the modem VDD_EXT (1.8 V): high-Z while\n'
            'the modem is down (MCU: pull-ups on UART_RX/UART_CTS/MODEM_STATUS). No external\n'
            'pull-ups < 50k on translated lines. B side from MCU_VCC (SW3).', U(73, 38.5), size=1.27)


# ----------------------------------------------------------------------------- G: modem
def cluster_modem(sh):
    sh.frame(*U(104, 8), *U(158, 70), 'G  SIM7080G LTE-M / NB-IoT modem')
    u7 = sh.place('U7', at=U(134, 36), fields='above')
    # VBAT (3.8 V) with bulk + HF bypass right at the module
    sh.wire(u7.pin('34'), U(123, 21)); sh.wire(u7.pin('35'), U(123, 22))
    sh.path(U(123, 22), U(123, 16), U(106, 16)); sh.power('+3V8', U(106, 16))
    cap_down(sh, 'C10', 109, 16)
    cap_down(sh, 'C11', 114, 16)
    cap_down(sh, 'C12', 119, 16)
    # PWRKEY: open-drain pull to GND through Q7 (modem internal pull-up to VBAT)
    q7 = sh.place('Q7', at=U(115, 26), fields='right')               # G (113,26) D (116,24) S (116,28)
    sh.wire(u7.pin('39'), q7.pin('3'))
    sh.wire(q7.pin('2'), U(116, 30)); sh.power('GND', U(116, 30))
    sh.wire(q7.pin('1'), U(110, 26)); sh.glabel('MODEM_PWRKEY', U(110, 26), 180, 'input')
    r20 = res_v(sh, 'R20', 112, 26, fields='left'); sh.power('GND', r20.pin('2'))
    side_labels(sh, u7, [('20', 'BOOT_CFG')], 124, 180, 'input')       # TP8 (SIMCom: test point)
    # UART1 to the level shifter A side
    side_labels(sh, u7, [('1', 'M_TXD'), ('2', 'M_RXD'), ('3', 'M_RTS'), ('4', 'M_CTS'), ('6', 'M_DTR')], 124, 180)
    sh.nc(u7, '7', '5', '22', '23', '61', '62')                        # RI, DCD, UART2, UART3
    # USB (from the mux, port 2) + VBUS from the mode switch
    side_labels(sh, u7, [('24', 'USB_VBUS'), ('25', 'USB2_D+'), ('26', 'USB2_D-')], 124, 180)
    sh.nc(u7, '12', '11', '10', '9', '38')                             # PCM, ADC
    # RF: pi network footprint (0R series, shunts DNP) to U.FL
    r21 = res_h(sh, 'R21', 145, 21, fields='above')
    sh.wire(u7.pin('32'), r21.pin('1'))
    j5 = sh.place('J5', at=U(154, 21), fields='right')
    sh.wire(r21.pin('2'), j5.pin('1'))
    sh.path(j5.pin('2'), U(156, 23)); sh.power('GND', U(156, 23))
    cap_down(sh, 'C13', 144, 21)
    cap_down(sh, 'C14', 150, 21)
    sh.nc(u7, '68', '44', '43')                                        # GNSS_ANT, ANT_CONTROL
    side_labels(sh, u7, [('40', 'VDD_EXT')], 146, 0, 'output')
    side_labels(sh, u7, [('42', 'M_STATUS')], 146, 0)
    sh.path(u7.pin('41'), U(152, 29))
    tp7 = sh.place('TP7', at=U(152, 29), fields='right')
    tp8 = sh.place('TP8', at=U(150, 46), fields='right')
    sh.wire(tp8.pin('1'), U(150, 48)); sh.glabel('BOOT_CFG', U(150, 48), 270, 'input')
    tp9 = sh.place('TP9', at=U(155, 46), fields='right')
    sh.wire(tp9.pin('1'), U(155, 48)); sh.glabel('VDD_EXT', U(155, 48), 270, 'input')
    side_labels(sh, u7, [('18', 'SIM_VDD'), ('15', 'SIM_DATA'), ('16', 'SIM_CLK'), ('17', 'SIM_RST')], 146, 0)
    sh.nc(u7, '65', '64', '57', '58', '59', '60', '14', '48', '49', '50', '51')
    sh.wire(u7.pin('8'), U(134, 54)); sh.power('GND', U(134, 54))
    sh.text('PWRKEY pulse >= 1 s via Q7 to power on; STATUS reports the modem state.\n'
            'All modem I/O is 1.8 V (VDD_EXT): UART through U8, SIM through U9. USB is 3.3 V-tolerant\n'
            'native USB. C13/C14 are DNP pads for antenna matching. Place C10..C12 at the VBAT pads;\n'
            'VBAT copper >= 1 mm (PowerHi netclass). TP8/TP9: BOOT_CFG / VDD_EXT test points.',
            U(105, 66.5), size=1.27)


# ----------------------------------------------------------------------------- I: SIM
def cluster_sim(sh):
    sh.frame(*U(104, 74), *U(158, 100), 'I  Nano SIM with EMI filter / ESD')
    u9 = sh.place('U9', at=U(120, 84), fields='above')
    # EMIF03 channels 2-4 are RC filters (RST 100 ohm, CLK 47 ohm, DATA 100 ohm series, 20 pF):
    # channel 3 carries I/O and channel 4 CLK so that the card-side pads (U9 5..8) come out in
    # the SMN-303 pad order (VCC, RST, I/O, CLK) without a crossing; the one unavoidable swap is
    # on the modem side where there is room.  SIM_CLK through the 100 ohm channel: ~5 ns edges
    # on a <= 4 MHz clock, well inside the ISO 7816 budget.
    side_labels(sh, u9, [('1', 'SIM_VDD'), ('2', 'SIM_RST'), ('3', 'SIM_DATA'), ('4', 'SIM_CLK')], 111, 180)
    sh.wire(u9.pin('9'), U(120, 90)); sh.power('GND', U(120, 90))
    j6 = sh.place('J6', at=U(142, 83), fields='above')
    sh.wire(u9.pin('8'), j6.pin('C1'))                                 # VCC
    sh.wire(u9.pin('7'), j6.pin('C2'))                                 # RST
    sh.path(u9.pin('5'), U(127, 85), U(127, 86), U(135, 86), U(135, 84), j6.pin('C3'))   # CLK
    sh.wire(u9.pin('6'), U(128, 84)); sh.label('SIM_IO_F', U(128, 84), 0)                  # I/O (filtered)
    sh.wire(j6.pin('C7'), U(150, 84)); sh.label('SIM_IO_F', U(150, 84), 0)
    c16 = sh.place('C16', pin=('2', U(129, 82)), fields='right')
    sh.power('GND', c16.pin('1'), rot=180)
    sh.path(j6.pin('C5'), U(150, 82), U(150, 80)); sh.power('GND', U(150, 80), rot=180)
    sh.nc(j6, 'CD', 'C6')                                              # CD (148,85), VPP (148,83)
    for n in ('8', '9', '10', '11'):
        sh.wire(j6.pin(n), (j6.pin(n)[0], 89 * GRID))
    sh.wire(U(140, 89), U(144, 89))
    sh.wire(U(142, 89), U(142, 91)); sh.power('GND', U(142, 91))
    sh.text('U9 sits between modem and holder; keep it next to J6. C16 at the SIM VCC pad.',
            U(105, 98.5), size=1.27)


# ----------------------------------------------------------------------------- J: sensors + buzzer
def cluster_sensors(sh):
    sh.frame(*U(6, 66), *U(102, 100), 'J  Accelerometer, Hall switch, buzzer')
    # LIS2DE12, I2C address 0x18 (SA0 = GND), CS high = I2C mode, RES to GND per datasheet
    u10 = sh.place('U10', at=U(22, 82), fields='topright')
    sh.path(u10.pin('2'), U(12, 80), U(12, 78)); sh.power('+3.3V', U(12, 78))
    sh.glabel('I2C_SDA', u10.pin('4'), 180)
    sh.path(u10.pin('3'), U(12, 82), U(12, 84)); sh.power('GND', U(12, 84))
    sh.glabel('I2C_SCL', u10.pin('1'), 180)
    sh.wire(u10.pin('9'), U(22, 75)); sh.power('+3.3V', U(22, 75))
    sh.path(u10.pin('10'), U(23, 76), U(22, 76))
    c17 = cap_down(sh, 'C17', 32, 75); sh.wire(U(22, 75), c17.pin('1'))
    sh.wire(u10.pin('6'), U(22, 89)); sh.power('GND', U(22, 89))
    side_labels(sh, u10, [('12', 'ACCEL_INT1'), ('11', 'ACCEL_INT2')], 30, 0, 'output')
    sh.path(u10.pin('5'), U(29, 85), U(29, 87)); sh.power('GND', U(29, 87))
    # I2C pull-ups
    r22 = res_v(sh, 'R22', 36, 71); sh.power('MCU_VCC', r22.pin('1'))
    sh.glabel('I2C_SDA', r22.pin('2'), 270)
    r23 = res_v(sh, 'R23', 40, 71); sh.power('MCU_VCC', r23.pin('1'))
    sh.glabel('I2C_SCL', r23.pin('2'), 270)
    # Hall switch, push-pull output (DRV5032FA: 1.3 uA, 20 Hz sampling)
    u11 = sh.place('U11', at=U(47, 82), fields='left')
    sh.wire(u11.pin('1'), U(46, 76)); sh.power('+3.3V', U(46, 76))
    c18 = cap_down(sh, 'C18', 51, 76, fields='left'); sh.wire(U(46, 76), c18.pin('1'))
    sh.wire(u11.pin('3'), U(46, 88)); sh.power('GND', U(46, 88))
    sh.wire(u11.pin('2'), U(55, 82)); sh.glabel('HALL_OUT', U(55, 82), 0, 'output')
    # Buzzer from +3V8 (150 mA peaks would be too much for the 200 mA LDO that also feeds the
    # MCU): low-side N-FET, flyback diode, gate series + pull-down
    bz = sh.place('BZ1', at=U(68, 78), fields='left')
    sh.power('+3V8', bz.pin('1'))
    d2 = sh.place('D2', at=U(72, 77.5), rot=270, fields='right')     # K (72,76) A (72,79)
    sh.wire(bz.pin('1'), d2.pin('1'))
    q8 = sh.place('Q8', at=U(67, 84), fields='right')                 # G (65,84) D (68,82) S (68,86)
    sh.wire(bz.pin('2'), q8.pin('3'))
    sh.path(d2.pin('2'), U(72, 82), U(68, 82))
    sh.wire(q8.pin('2'), U(68, 88)); sh.power('GND', U(68, 88))
    r25 = res_h(sh, 'R25', 62, 84, fields='above')
    sh.wire(r25.pin('1'), U(60, 84)); sh.glabel('BUZZER', U(60, 84), 180, 'input')
    r26 = res_v(sh, 'R26', 65, 84, fields='left'); sh.power('GND', r26.pin('2'))
    # debug pins (unpopulated 2.54 mm header positions), one row; the rails have their own
    # (TP1 VBAT, TP10 VBUS, TP2 +3V8, TP4 +3V3) and the modem TP7..TP9 sit in cluster G
    for i, (ref, net) in enumerate([('TP11', 'UART_TX'), ('TP12', 'I2C_SCL'), ('TP13', 'I2C_SDA'),
                                    ('TP14', 'USB_SEL'), ('TP15', 'MODEM_PWRKEY'), ('TP16', 'MODEM_STATUS')]):
        x, y = 78 + 6 * (i % 4), 72 + 12 * (i // 4)
        tp = sh.place(ref, at=U(x, y), fields='above')
        sh.wire(tp.pin('1'), U(x, y + 2)); sh.glabel(net, U(x, y + 2), 270)
    tp17 = sh.place('TP17', at=U(90, 84), fields='above')
    sh.wire(tp17.pin('1'), U(90, 86)); sh.power('GND', U(90, 86))
    sh.text('Debug pins: 2.54 mm holes, not fitted.\nTP17 = probe ground.', U(77, 96), size=1.27)
    sh.text('BZ1 on +3V8, driven low-side by Q8 (gate R25 1k, pull-down R26 1M), D2 clamps the coil.\n'
            'U11 DRV5032FA push-pull, active low (no pull-up); HALL_OUT also on TP6. I2C pull-ups on MCU_VCC.',
            U(7, 98.5), size=1.27)


def build():
    sh = Sheet('mcu_modem.kicad_sch', 'oroc_v2 - MCU, modem, sensors', 3, sheet_uuid=SHEET_UUID)
    cluster_mcu(sh)
    cluster_shifter(sh)
    cluster_modem(sh)
    cluster_sim(sh)
    cluster_sensors(sh)
    sh.finalize()
    return sh
