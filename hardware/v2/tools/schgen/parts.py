"""Bill of materials for the oroc_v2 schematic: one entry per reference designator.

Reference designators are assigned per cluster (see power_usb.py / mcu_modem.py).
The schematic generator places every entry exactly once; checks.py verifies that.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class PartSpec:
    lib_id: str
    value: str
    footprint: str = None      # None -> take from library symbol
    lcsc: str = ''
    desc: str = ''
    datasheet: str = ''
    dnp: bool = False
    in_bom: bool = True        # False: on the board but not in the BOM/CPL (pad-only Tag-Connect footprint)
    cluster: str = ''


R0402 = 'Resistor_SMD:R_0402_1005Metric'
C0402 = 'Capacitor_SMD:C_0402_1005Metric'
C0603 = 'Capacitor_SMD:C_0603_1608Metric'
C0805 = 'Capacitor_SMD:C_0805_2012Metric'
C1206 = 'Capacitor_SMD:C_1206_3216Metric'
C1210 = 'Capacitor_SMD:C_1210_3225Metric'
SOT23 = 'Package_TO_SOT_SMD:SOT-23'
SOD123 = 'Diode_SMD:D_SOD-123'
# Test points are single 2.54 mm header positions (THT, not fitted): probe the hole from
# either side, or solder a pin / clip a header in for a logic analyser.
TP = 'oroc_v2:TestPin_1x01_P2.54mm'
HDR2 = 'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical'
# DSIC01LS-P (C600988) is a gull-wing part with a 9.8 mm lead span: KiCad's W6.73 J-pin footprint
# does not fit it, so the EasyEDA footprint is imported (tools/import_easyeda.py).
SWDIP = 'oroc_v2:SW-SMD_2P-L3.5-W6.1-P2.54-LS9.8'
# 2.54 mm 1x2 pin header JLC assembles (JXTCONN PZ2.54-0102P-H25; JLC's generic C36717 is discontinued)
HDR2_LCSC = 'C42431819'


def R(value, lcsc, cluster, desc='Resistor 0402'):
    return PartSpec('Device:R', value, R0402, lcsc, desc, cluster=cluster)


def C(value, lcsc, cluster, fp=C0402, desc='Capacitor', dnp=False):
    return PartSpec('Device:C', value, fp, lcsc, desc, dnp=dnp, cluster=cluster)


def TPT(value, cluster):
    return PartSpec('Connector:TestPoint', value, TP, '', 'Test pin, 2.54 mm header position (not fitted)',
                    dnp=True, cluster=cluster)


# LCSC codes for common passives.  Uniroyal 0402 1 % resistors: the MPN encodes the value
# (0402WGF6192TCE = 619 x 10^2).  tools/pcbgen/jlc_verify.py checks every code's catalogue
# value against the schematic value; four of these were wrong once (6.2k for 61.9k, ...).
LCSC = {
    '1k': 'C11702', '4.7k': 'C25900', '5.1k': 'C25905', '10k': 'C25744', '40.2k': 'C25893', '61.9k': 'C25912',
    '68k': 'C36871', '100k': 'C25741', '1M': 'C26083', '4.7M': 'C474132', '10M': 'C144806', '0R': 'C17168',
    '33pF': 'C1562', '100nF': 'C1525', '1uF': 'C52923', '4.7uF': 'C19666', '10uF': 'C19702',
    # MLCC DC bias: the 22 uF and 100 uF parts are 10 V rated, one size up (0805 / 1210)
    '22uF': 'C29277',       # Samsung CL21A226MPQNNNE 22 uF 10 V X5R 0805
    '100uF': 'C23742',      # Samsung CL32A107MPVNNNE 100 uF 10 V X5R 1210
}

PARTS = {}

# ============================================================== sheet 1: power_usb
# -- A: battery input + VBUS disconnect ---------------------------------------
A = 'A battery'
PARTS['BT1'] = PartSpec('oroc_v2:BH-123A-A5BJ004', 'BH-123A-A5BJ004', 'oroc_v2:BAT-TH_BH-123A-A5BJ004', 'C48687357',
                        '2x CR123A battery holder', cluster=A)
PARTS['J1'] = PartSpec('Connector:Conn_01x02_Pin', 'BAT EXT', HDR2, HDR2_LCSC, 'External battery / bench supply (not fitted)',
                       dnp=True, cluster=A)
PARTS['Q1'] = PartSpec('Transistor_FET:AO3401A', 'AO3401A', SOT23, 'C15127', 'P-MOSFET battery switch (reverse blocking)', cluster=A)
PARTS['Q2'] = PartSpec('Transistor_FET:AO3401A', 'AO3401A', SOT23, 'C15127', 'P-MOSFET battery switch (forward blocking)', cluster=A)
PARTS['R1'] = R('1M', LCSC['1M'], A, 'Gate pull-up to BAT_MID (FETs off)')
PARTS['Q3'] = PartSpec('Transistor_FET:2N7002', '2N7002', SOT23, 'C8545', 'VBUS sense: pulls X_BAT low', cluster=A)
PARTS['Q4'] = PartSpec('Transistor_FET:2N7002', '2N7002', SOT23, 'C8545', 'G_BAT driver', cluster=A)
PARTS['R2'] = R('100k', LCSC['100k'], A, 'X_BAT pull-up to BAT+ (not VBAT: the switch must bootstrap on battery alone)')
PARTS['R3'] = R('100k', LCSC['100k'], A, 'VBUS divider top')
PARTS['R4'] = R('1M', LCSC['1M'], A, 'VBUS divider bottom')
PARTS['D1'] = PartSpec('Device:D_Schottky', 'B5819W', SOD123, 'C8598', 'VBUS -> VBAT Schottky', cluster=A)
PARTS['C1'] = C('10uF', LCSC['10uF'], A, C0603, 'VBAT bulk / buck input')
PARTS['TP1'] = TPT('VBAT', A)
PARTS['TP10'] = TPT('VBUS', A)

# -- B: buck 3.8 V ------------------------------------------------------------
B = 'B buck'
PARTS['U1'] = PartSpec('oroc_v2:TPS62902RPJR', 'TPS62902RPJR', 'oroc_v2:VQFN-HR-9_L2.0-W1.5-P0.50-TL', 'C2870154',
                       'Buck 3-17 V in, 2 A, VSET mode', cluster=B)
PARTS['L1'] = PartSpec('Device:L', '1uH', 'Inductor_SMD:L_1008_2520Metric', 'C435392', 'Buck inductor', cluster=B)
PARTS['C2'] = C('22uF', LCSC['22uF'], B, C0805, 'Buck output (10 V 0805: ~15 uF effective at 3.8 V)')
PARTS['R5'] = R('40.2k', LCSC['40.2k'], B, 'S-CONF: VSET mode, 2.5 MHz, auto PFM (1%)')
PARTS['R6'] = R('61.9k', LCSC['61.9k'], B, 'VSET: 3.8 V (1%)')
PARTS['J2'] = PartSpec('Connector:Conn_01x02_Pin', 'I_MEAS', HDR2, HDR2_LCSC, 'Rail break: fit a 2.54 mm shunt; replace it by an ammeter for the total load current', cluster=B)
PARTS['TP2'] = TPT('+3V8', B)
PARTS['TP3'] = TPT('GND', B)

# -- C: LDO 3.3 V -------------------------------------------------------------
Cc = 'C ldo'
PARTS['U2'] = PartSpec('Regulator_Linear:XC6206PxxxMR', 'XC6206P332MR', SOT23, 'C5446', 'LDO 3.3 V 200 mA, 1 uA Iq', cluster=Cc)
PARTS['C3'] = C('1uF', LCSC['1uF'], Cc, desc='LDO input')
PARTS['C4'] = C('1uF', LCSC['1uF'], Cc, desc='LDO output')
PARTS['TP4'] = TPT('+3V3', Cc)

# -- D: USB-C, ESD, mux, mode switch ------------------------------------------
D = 'D usb'
PARTS['J3'] = PartSpec('oroc_v2:TYPE_C_16P', 'TYPE-C-31-M-12', 'oroc_v2:USB-C_SMD-TYPE-C-31-M-12_1', 'C165948',
                       'USB-C receptacle, USB 2.0 16P', cluster=D)
PARTS['R7'] = R('5.1k', LCSC['5.1k'], D, 'CC1 pull-down (UFP)')
PARTS['R8'] = R('5.1k', LCSC['5.1k'], D, 'CC2 pull-down (UFP)')
PARTS['U3'] = PartSpec('Power_Protection:USBLC6-2SC6', 'USBLC6-2SC6', 'Package_TO_SOT_SMD:SOT-23-6', 'C7519', 'USB ESD', cluster=D)
PARTS['U4'] = PartSpec('oroc_v2:FSUSB42UMX', 'FSUSB42UMX', 'oroc_v2:UMLP-10_L1.8-W1.4-P0.40-BL', 'C11145',
                       'USB 2.0 HS 1:2 mux; HSD1 (SEL=0) = modem, HSD2 (SEL=1) = bridge', cluster=D)
PARTS['C5'] = C('100nF', LCSC['100nF'], D, desc='Mux VCC')
PARTS['SW2'] = PartSpec('oroc_v2:SW_DPDT', 'MST22D18G2', 'oroc_v2:SW-SMD_MST22D18G2', 'C431544',
                        'Mode: A = modem USB, C = MCU (bridge)', cluster=D)
PARTS['R9'] = R('100k', LCSC['100k'], D, 'USB_SEL pull-down')
PARTS['R10'] = R('68k', LCSC['68k'], D, 'VBUS_DET divider top')
PARTS['R11'] = R('100k', LCSC['100k'], D, 'VBUS_DET divider bottom')

# -- E: USB-UART bridge + auto-reset -------------------------------------------
E = 'E bridge'
PARTS['U5'] = PartSpec('Interface_USB:CP2102N-Axx-xQFN24', 'CP2102N-A02-GQFN24',
                       'Package_DFN_QFN:QFN-24-1EP_4x4mm_P0.5mm_EP2.6x2.6mm', 'C969151', 'USB-UART bridge', cluster=E)
PARTS['C6'] = C('4.7uF', LCSC['4.7uF'], E, C0603, 'Bridge VDD')
PARTS['C7'] = C('100nF', LCSC['100nF'], E, desc='Bridge VREGIN')
PARTS['R12'] = R('10k', LCSC['10k'], E, 'TXD series (10k: limits back-powering of the unpowered bridge)')
PARTS['R13'] = R('10k', LCSC['10k'], E, 'RXD series (10k: DIO20 into the unpowered CP2102N stays < 0.4 mA)')
PARTS['R27'] = R('1k', LCSC['1k'], E, 'CP2102N RSTb pull-up (driven low internally at POR)')
PARTS['Q5'] = PartSpec('Transistor_BJT:MMBT3904', 'MMBT3904', SOT23, 'C20526', 'Auto-reset: DTR -> RESET', cluster=E)
PARTS['Q6'] = PartSpec('Transistor_BJT:MMBT3904', 'MMBT3904', SOT23, 'C20526', 'Auto-reset: RTS -> FLASH', cluster=E)
PARTS['R14'] = R('10k', LCSC['10k'], E, 'Q5 base')
PARTS['R15'] = R('10k', LCSC['10k'], E, 'Q6 base')

# ============================================================== sheet 2: mcu_modem
# -- F: CC2340 module ---------------------------------------------------------
F = 'F mcu'
PARTS['U6'] = PartSpec('oroc_v2:RF-BM-2340B1', 'RF-BM-2340B1', 'oroc_v2:COMM-SMD_30P-L22.5-W15.6-P1.27_RF-BM-2340B1',
                       'C7500868', 'RF-star CC2340R5 module', cluster=F)
PARTS['SW3'] = PartSpec('Switch:SW_DIP_x01', 'MCU PWR', SWDIP, 'C600988', 'MCU power switch', cluster=F)
PARTS['C8'] = C('10uF', LCSC['10uF'], F, C0603, 'MCU VCC bulk')
PARTS['C9'] = C('100nF', LCSC['100nF'], F, desc='MCU VCC')
PARTS['J4'] = PartSpec('Connector:Conn_ARM_SWD_TagConnect_TC2030', 'TC2030-SWD',
                       'Connector:Tag-Connect_TC2030-IDC-FP_2x03_P1.27mm_Vertical', '', 'Tag-Connect SWD (pads only, nothing to fit)',
                       in_bom=False, cluster=F)
PARTS['R16'] = R('10k', LCSC['10k'], F, 'RESET pull-up')
PARTS['R17'] = R('10k', LCSC['10k'], F, 'ccFLASH (bootloader backdoor) pull-up')
PARTS['R18'] = R('10M', LCSC['10M'], F, 'VOLTMETER divider top')
PARTS['R19'] = R('4.7M', LCSC['4.7M'], F, 'VOLTMETER divider bottom')
PARTS['C21'] = C('100nF', LCSC['100nF'], F, desc='VOLTMETER ADC reservoir (divider is 3 Mohm)')
PARTS['TP5'] = TPT('UART_RX', F)
PARTS['TP6'] = TPT('HALL', F)

# -- G: SIM7080G modem --------------------------------------------------------
G = 'G modem'
PARTS['U7'] = PartSpec('oroc_v2:SIM7080G', 'SIM7080G', 'oroc_v2:LCC-SMD_SIM7080G', 'C2943992', 'LTE-M / NB-IoT modem', cluster=G)
PARTS['C10'] = C('100uF', LCSC['100uF'], G, C1210, 'Modem VBAT bulk (10 V 1210 for DC bias)')
PARTS['C11'] = C('100nF', LCSC['100nF'], G, desc='Modem VBAT')
PARTS['C12'] = C('33pF', LCSC['33pF'], G, desc='Modem VBAT RF bypass')
PARTS['Q7'] = PartSpec('Transistor_FET:2N7002', '2N7002', SOT23, 'C8545', 'PWRKEY open-drain driver', cluster=G)
PARTS['R20'] = R('100k', LCSC['100k'], G, 'PWRKEY gate pull-down')
PARTS['R21'] = R('0R', LCSC['0R'], G, 'Antenna series (pi match)')
PARTS['C13'] = C('DNP', '', G, desc='Antenna pi match (shunt)', dnp=True)
PARTS['C14'] = C('DNP', '', G, desc='Antenna pi match (shunt)', dnp=True)
PARTS['J5'] = PartSpec('Connector:Conn_Coaxial', 'U.FL', 'oroc_v2:U.FL_KH-IPEX-K501-29', 'C411563',
                       'LTE antenna', cluster=G)
PARTS['TP7'] = TPT('NETLIGHT', G)
PARTS['TP8'] = TPT('BOOT_CFG', G)
PARTS['TP9'] = TPT('VDD_EXT', G)

# -- H: level shifter ---------------------------------------------------------
H = 'H shifter'
PARTS['U8'] = PartSpec('Logic_LevelTranslator:TXB0106PW', 'TXB0106PWR', 'Package_SO:TSSOP-16_4.4x5mm_P0.65mm', 'C38253',
                       '1.8 V <-> 3.3 V level shifter', cluster=H)
PARTS['C15'] = C('100nF', LCSC['100nF'], H, desc='VDD_EXT / VCCA')
PARTS['R28'] = R('100k', LCSC['100k'], H, 'OE pull-up to VDD_EXT (RC: OE rises after both rails)')
PARTS['C19'] = C('100nF', LCSC['100nF'], H, desc='OE delay')
PARTS['C20'] = C('100nF', LCSC['100nF'], H, desc='VCCB (MCU_VCC)')

# -- I: SIM --------------------------------------------------------------------
I = 'I sim'
PARTS['U9'] = PartSpec('oroc_v2:EMIF03-SIM02M8', 'EMIF03-SIM02M8', 'oroc_v2:UFDFN-8_L1.7-W1.50-P0.40-BL-EP', 'C2969884',
                       'SIM EMI filter / ESD', cluster=I)
PARTS['J6'] = PartSpec('oroc_v2:SMN-303', 'SMN-303', 'oroc_v2:SIM-SMD_SMN-303', 'C266888', 'Nano SIM holder', cluster=I)
PARTS['C16'] = C('100nF', LCSC['100nF'], I, desc='SIM VCC')

# -- J: sensors + buzzer --------------------------------------------------------
Jc = 'J sensors'
PARTS['U10'] = PartSpec('Sensor_Motion:LIS2DE12', 'LIS2DE12', 'Package_LGA:LGA-12_2x2mm_P0.5mm', 'C155639',
                        'Accelerometer, I2C addr 0x18', cluster=Jc)
PARTS['R22'] = R('4.7k', LCSC['4.7k'], Jc, 'I2C SDA pull-up')
PARTS['R23'] = R('4.7k', LCSC['4.7k'], Jc, 'I2C SCL pull-up')
PARTS['C17'] = C('100nF', LCSC['100nF'], Jc, desc='Accel VDD')
PARTS['U11'] = PartSpec('oroc_v2:DRV5032FA', 'DRV5032FA', SOT23, 'C140921',
                        'Hall switch, omnipolar, 20 Hz, push-pull, 1.3 uA (FB 5 Hz variant C2655033 has no JLC stock)', cluster=Jc)
PARTS['C18'] = C('100nF', LCSC['100nF'], Jc, desc='Hall VCC')
PARTS['BZ1'] = PartSpec('oroc_v2:MLT-8530', 'MLT-8530', 'oroc_v2:BUZ-SMD_4P-L8.5-W8.5-P8.50-BR', 'C94599', 'Magnetic buzzer', cluster=Jc)
PARTS['Q8'] = PartSpec('Transistor_FET:2N7002', '2N7002', SOT23, 'C8545', 'Buzzer low-side driver', cluster=Jc)
PARTS['R25'] = R('1k', LCSC['1k'], Jc, 'Buzzer gate series')
PARTS['R26'] = R('1M', LCSC['1M'], Jc, 'Buzzer gate pull-down')
PARTS['D2'] = PartSpec('Diode:1N4148W', '1N4148W', SOD123, 'C81598', 'Buzzer flyback', cluster=Jc)
# debug pins (drawn as a row in cluster J; TP10 sits at D1 on the power sheet)
PARTS['TP11'] = TPT('UART_TX', Jc)
PARTS['TP12'] = TPT('I2C_SCL', Jc)
PARTS['TP13'] = TPT('I2C_SDA', Jc)
PARTS['TP14'] = TPT('USB_SEL', Jc)
PARTS['TP15'] = TPT('MODEM_PWRKEY', Jc)
PARTS['TP16'] = TPT('MODEM_STATUS', Jc)
PARTS['TP17'] = TPT('GND', Jc)

SHEET_OF = {}
for _ref, _spec in PARTS.items():
    SHEET_OF[_ref] = 'power_usb' if _spec.cluster[0] in 'ABCDE' else 'mcu_modem'


def markdown_table():
    """Refdes table for docs."""
    rows = ['| Ref | Value | Cluster | LCSC | Note |', '|---|---|---|---|---|']

    def key(r):
        import re
        m = re.match(r'([A-Z]+)(\d+)', r)
        return (m.group(1), int(m.group(2)))

    for ref in sorted(PARTS, key=key):
        s = PARTS[ref]
        rows.append(f'| {ref} | {s.value} | {s.cluster} | {s.lcsc} | {s.desc} |')
    return '\n'.join(rows)


if __name__ == '__main__':
    print(markdown_table())
