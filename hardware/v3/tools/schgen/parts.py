"""Bill of materials for the oroc_v3 schematic: one entry per reference designator.

Reference designators are assigned per cluster (see power_usb.py / mcu_modem.py).
The schematic generator places every entry exactly once; checks.py verifies that.

Cost-optimized for JLCPCB Economic PCBA (12 paid Extended SMT lines, 0 THT lines on BOM;
all other passives/semiconductors are Basic or Preferred Extended = $0 feeder loading).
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
R0603 = 'Resistor_SMD:R_0603_1608Metric'
C0402 = 'Capacitor_SMD:C_0402_1005Metric'
C0603 = 'Capacitor_SMD:C_0603_1608Metric'
C0805 = 'Capacitor_SMD:C_0805_2012Metric'
C1206 = 'Capacitor_SMD:C_1206_3216Metric'
SOT23 = 'Package_TO_SOT_SMD:SOT-23'
SOD123 = 'Diode_SMD:D_SOD-123'
TP = 'oroc_v3:TestPin_1x01_P2.54mm'
HDR2 = 'Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical'
HDR2_LCSC = 'C42431819'


def R(value, lcsc, cluster, desc='Resistor 0402', fp=R0402):
    return PartSpec('Device:R', value, fp, lcsc, desc, cluster=cluster)


def C(value, lcsc, cluster, fp=C0402, desc='Capacitor', dnp=False):
    return PartSpec('Device:C', value, fp, lcsc, desc, dnp=dnp, cluster=cluster)


def TPT(value, cluster):
    return PartSpec('Connector:TestPoint', value, TP, '', 'Test pin, 2.54 mm header position (not fitted)',
                    dnp=True, cluster=cluster)


# Every passive below is JLCPCB Basic or Preferred Extended ($0 feeder in Economic PCBA).
LCSC = {
    '0R': 'C17168',         # Basic 0402
    '1k': 'C11702',         # Basic 0402
    '4.7k': 'C25900',       # Basic 0402
    '5.1k': 'C25905',       # Basic 0402
    '10k': 'C25744',        # Basic 0402
    '68k': 'C36871',        # Preferred 0402
    '100k': 'C25741',       # Basic 0402
    '200k': 'C25764',       # Basic 0402
    '1M': 'C26083',         # Basic 0402
    '4.7M': 'C23163',       # Preferred 0603
    '10M': 'C26082',        # Preferred 0402
    '33pF': 'C1562',        # Basic 0402
    '100nF': 'C1525',       # Basic 0402
    '1uF': 'C52923',        # Basic 0402
    '10uF': 'C19702',       # Basic 0603
    '22uF': 'C45783',       # Basic 0805 (Samsung CL21A226MAQNNNE 22uF 25V X5R)
    '47uF': 'C96123',       # Basic 1206 (Samsung CL31A476MPHNNNE 47uF 10V X5R)
}

PARTS = {}

# ============================================================== sheet 1: power_usb
# -- A: battery input + VBUS disconnect ---------------------------------------
A = 'A battery'
PARTS['BT1'] = PartSpec('oroc_v3:BH-123A-A5BJ004', 'BH-123A-A5BJ004', 'oroc_v3:BAT-TH_BH-123A-A5BJ004', 'C48687357',
                        '2x CR123A battery holder (DNP on JLC BOM: hand-solder THT)', dnp=True, cluster=A)
PARTS['J1'] = PartSpec('Connector:Conn_01x02_Pin', 'BAT EXT', HDR2, HDR2_LCSC, 'External battery / bench supply (not fitted)',
                       dnp=True, cluster=A)
PARTS['Q1'] = PartSpec('Transistor_FET:AO3401A', 'AO3401A', SOT23, 'C15127', 'P-MOSFET battery switch (reverse blocking)', cluster=A)
PARTS['Q2'] = PartSpec('Transistor_FET:AO3401A', 'AO3401A', SOT23, 'C15127', 'P-MOSFET battery switch (forward blocking)', cluster=A)
PARTS['R1'] = R('10M', LCSC['10M'], A, 'Gate pull-up to BAT_MID (0.6 uA at 6 V, Preferred 0402)')
PARTS['Q3'] = PartSpec('Transistor_FET:2N7002', '2N7002', SOT23, 'C8545', 'VBUS sense: pulls X_BAT low', cluster=A)
PARTS['Q4'] = PartSpec('Transistor_FET:2N7002', '2N7002', SOT23, 'C8545', 'G_BAT driver', cluster=A)
PARTS['R2'] = R('1M', LCSC['1M'], A, 'X_BAT pull-up to BAT+ (6 uA when VBUS present, bootstraps on battery)')
PARTS['R3'] = R('100k', LCSC['100k'], A, 'VBUS divider top')
PARTS['R4'] = R('1M', LCSC['1M'], A, 'VBUS divider bottom')
PARTS['D1'] = PartSpec('Device:D_Schottky', 'B5819W', SOD123, 'C8598', 'VBUS -> VBAT Schottky', cluster=A)
PARTS['C1'] = C('10uF', LCSC['10uF'], A, C0603, 'VBAT bulk / buck input')
PARTS['TP1'] = TPT('VBAT', A)
PARTS['TP10'] = TPT('VBUS', A)

# -- B: buck 3.90 V (TPS62902 external FB with Basic resistors, 3.0 uA divider) -
B = 'B buck'
PARTS['U1'] = PartSpec('oroc_v3:TPS62902RPJR', 'TPS62902RPJR', 'oroc_v3:VQFN-HR-9_L2.0-W1.5-P0.50-TL', 'C2870154',
                       'Buck 3-17 V in, 2 A, external FB mode (S-CONF=GND, 2.5 MHz auto PFM)', cluster=B)
PARTS['L1'] = PartSpec('Device:L', '1uH', 'Inductor_SMD:L_1008_2520Metric', 'C435392', 'Buck inductor', cluster=B)
PARTS['C2'] = C('22uF', LCSC['22uF'], B, C0805, 'Buck output (25 V 0805 Basic, low DC bias loss)')
PARTS['R5A'] = R('1M', LCSC['1M'], B, 'FB top part 1 (1M + 100k = 1.1M -> 3.90 V)')
PARTS['R5B'] = R('100k', LCSC['100k'], B, 'FB top part 2 (1M + 100k = 1.1M -> 3.90 V)')
PARTS['R6'] = R('200k', LCSC['200k'], B, 'FB bottom (Vref 0.6 V, 3.0 uA divider, Basic 0402)')
PARTS['J2'] = PartSpec('Connector:Conn_01x02_Pin', 'I_MEAS', HDR2, HDR2_LCSC,
                       'Rail break: hand-solder 1x2 header + shunt (DNP on JLC BOM)', dnp=True, cluster=B)
PARTS['TP2'] = TPT('+3V8', B)
PARTS['TP3'] = TPT('GND', B)

# -- C: LDOs 3.3 V (main + USB-only) ------------------------------------------
Cc = 'C ldo'
PARTS['U2'] = PartSpec('Regulator_Linear:XC6206PxxxMR', 'XC6206P332MR', SOT23, 'C5446', 'Main LDO 3.3 V 200 mA, 1 uA Iq', cluster=Cc)
PARTS['C3'] = C('1uF', LCSC['1uF'], Cc, desc='Main LDO input')
PARTS['C4'] = C('1uF', LCSC['1uF'], Cc, desc='Main LDO output')
PARTS['TP4'] = TPT('+3V3', Cc)
PARTS['U12'] = PartSpec('Regulator_Linear:XC6206PxxxMR', 'XC6206P332MR', SOT23, 'C5446',
                        'USB-only LDO 3.3 V (VBUS -> +3V3_USB for CH340K 3.3 V IO, 0 uA on battery)', cluster=Cc)
PARTS['C23'] = C('1uF', LCSC['1uF'], Cc, desc='USB LDO input (VBUS)')
PARTS['C24'] = C('1uF', LCSC['1uF'], Cc, desc='USB LDO output (+3V3_USB)')

# -- D: USB-C + ESD (MCU-only, no mux / no mode switch) -----------------------
D = 'D usb'
PARTS['J3'] = PartSpec('oroc_v3:TYPE_C_16P', 'TYPE-C-31-M-12', 'oroc_v3:USB-C_SMD-TYPE-C-31-M-12_1', 'C165948',
                       'USB-C receptacle, USB 2.0 16P', cluster=D)
PARTS['R7'] = R('5.1k', LCSC['5.1k'], D, 'CC1 pull-down (UFP)')
PARTS['R8'] = R('5.1k', LCSC['5.1k'], D, 'CC2 pull-down (UFP)')
PARTS['U3'] = PartSpec('oroc_v3:SRV05-4', 'SRV05-4', 'oroc_v3:SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BL-1', 'C7420376',
                       'USB ESD TVS array (Preferred SOT-23-6L)', cluster=D)
PARTS['R10'] = R('68k', LCSC['68k'], D, 'VBUS_DET divider top (Preferred 0402)')
PARTS['R11'] = R('100k', LCSC['100k'], D, 'VBUS_DET divider bottom')

# -- E: USB-UART bridge (CH340K @ 3.3 V) + auto-reset -------------------------
E = 'E bridge'
PARTS['U5'] = PartSpec('oroc_v3:CH340K', 'CH340K', 'oroc_v3:ESOP-10_L4.9-W3.9-P1.00-LS6.2-BL-EP', 'C968586',
                       'USB-UART bridge, crystal-less, DTR#/RTS#, anti-backfeed IO', cluster=E)
PARTS['C6'] = C('100nF', LCSC['100nF'], E, desc='Bridge VCC/V3 bypass')
PARTS['R12'] = R('1k', LCSC['1k'], E, 'TXD series (1k: beats CC2340 ROM bootloader pull-up)')
PARTS['R13'] = R('10k', LCSC['10k'], E, 'RXD series (limits current when bridge unpowered)')
PARTS['Q5'] = PartSpec('Transistor_BJT:MMBT3904', 'MMBT3904', SOT23, 'C20526', 'Auto-reset: DTR -> RESET', cluster=E)
PARTS['Q6'] = PartSpec('Transistor_BJT:MMBT3904', 'MMBT3904', SOT23, 'C20526', 'Auto-reset: RTS -> FLASH', cluster=E)
PARTS['R14'] = R('10k', LCSC['10k'], E, 'Q5 base')
PARTS['R15'] = R('10k', LCSC['10k'], E, 'Q6 base')

# ============================================================== sheet 2: mcu_modem
# -- F: CC2340 module + 2 MB SPI NOR flash (no SW3; direct +3.3V) -------------
F = 'F mcu'
PARTS['U6'] = PartSpec('oroc_v3:RF-BM-2340B1', 'RF-BM-2340B1', 'oroc_v3:COMM-SMD_30P-L22.5-W15.6-P1.27_RF-BM-2340B1',
                       'C7500868', 'RF-star CC2340R5 module', cluster=F)
PARTS['C8'] = C('10uF', LCSC['10uF'], F, C0603, 'MCU +3.3V bulk')
PARTS['C9'] = C('100nF', LCSC['100nF'], F, desc='MCU +3.3V bypass')
PARTS['J4'] = PartSpec('Connector:Conn_ARM_SWD_TagConnect_TC2030', 'TC2030-SWD',
                       'Connector:Tag-Connect_TC2030-IDC-FP_2x03_P1.27mm_Vertical', '', 'Tag-Connect SWD (pads only, nothing to fit)',
                       in_bom=False, cluster=F)
PARTS['R16'] = R('10k', LCSC['10k'], F, 'RESET pull-up')
PARTS['R17'] = R('10k', LCSC['10k'], F, 'ccFLASH (bootloader backdoor) pull-up')
PARTS['R18'] = R('10M', LCSC['10M'], F, 'VOLTMETER divider top (Preferred 0402)')
PARTS['R19'] = R('4.7M', LCSC['4.7M'], F, 'VOLTMETER divider bottom (Preferred 0603)', fp=R0603)
PARTS['C21'] = C('100nF', LCSC['100nF'], F, desc='VOLTMETER ADC reservoir')
PARTS['U13'] = PartSpec('oroc_v3:P25Q16H', 'P25Q16H', 'oroc_v3:SOP-8_L4.9-W3.9-P1.27-LS6.0-BL', 'C559216',
                        '2 MB SPI NOR flash for OTA staging (<1 uA deep power-down)', cluster=F)
PARTS['C25'] = C('100nF', LCSC['100nF'], F, desc='SPI flash VCC bypass')
PARTS['R29'] = R('100k', LCSC['100k'], F, 'FLASH_CS pull-up to +3.3V')
PARTS['R41'] = R('10k', LCSC['10k'], F, 'FLASH WP#/HOLD# pull-up to +3.3V')
PARTS['TP5'] = TPT('UART_RX', F)
PARTS['TP6'] = TPT('HALL', F)

# -- G: A7683E modem + high-side soft-start load switch -----------------------
G = 'G modem'
PARTS['U7'] = PartSpec('oroc_v3:A7683E', 'A7683E', 'oroc_v3:COMM-SMD_L17.6-W15.7_A7683E', 'C20617360',
                       'SIMCom A7683E LTE Cat-1 bis (B1/3/5/7/8/20/28)', cluster=G)
PARTS['Q11'] = PartSpec('Transistor_FET:AO3401A', 'AO3401A', SOT23, 'C15127',
                        'Modem high-side load switch (+3V8 -> VBAT_MODEM, ~0 uA off)', cluster=G)
PARTS['Q12'] = PartSpec('Transistor_FET:2N7002', '2N7002', SOT23, 'C8545', 'Modem load-switch gate driver', cluster=G)
PARTS['R38'] = R('100k', LCSC['100k'], G, 'Q11 gate pull-up to +3V8 (off by default)')
PARTS['C22'] = C('100nF', LCSC['100nF'], G, desc='Q11 soft-start cap (~3 ms inrush ramp)')
PARTS['R39'] = R('10k', LCSC['10k'], G, 'Q11 soft-start gate series')
PARTS['R40'] = R('100k', LCSC['100k'], G, 'MODEM_EN pull-down (modem off at boot)')
PARTS['C10A'] = C('47uF', LCSC['47uF'], G, C1206, 'Modem VBAT bulk 1 (10 V 1206 Basic)')
PARTS['C10B'] = C('47uF', LCSC['47uF'], G, C1206, 'Modem VBAT bulk 2 (10 V 1206 Basic)')
PARTS['C10C'] = C('47uF', LCSC['47uF'], G, C1206, 'Modem VBAT bulk 3 (10 V 1206 Basic)')
PARTS['C10D'] = C('47uF', LCSC['47uF'], G, C1206, 'Modem VBAT bulk 4 (10 V 1206 Basic)')
PARTS['C11'] = C('100nF', LCSC['100nF'], G, desc='Modem VBAT HF bypass')
PARTS['C12'] = C('33pF', LCSC['33pF'], G, desc='Modem VBAT RF bypass')
PARTS['Q7'] = PartSpec('Transistor_FET:2N7002', '2N7002', SOT23, 'C8545', 'PWRKEY open-drain driver', cluster=G)
PARTS['R20'] = R('100k', LCSC['100k'], G, 'PWRKEY gate pull-down')
PARTS['R21'] = R('0R', LCSC['0R'], G, 'Antenna series (pi match)')
PARTS['C13'] = C('DNP', '', G, desc='Antenna pi match (shunt)', dnp=True)
PARTS['C14'] = C('DNP', '', G, desc='Antenna pi match (shunt)', dnp=True)
PARTS['J5'] = PartSpec('Connector:Conn_Coaxial', 'U.FL', 'oroc_v3:U.FL_KH-IPEX-K501-29', 'C411563', 'LTE antenna', cluster=G)
PARTS['TP7'] = TPT('NETLIGHT', G)
PARTS['TP8'] = TPT('M_RESET', G)
PARTS['TP9'] = TPT('VDD_EXT', G)
PARTS['TP18'] = TPT('M_USB_DP', G)
PARTS['TP19'] = TPT('M_USB_DM', G)

# -- H: discrete Basic 1.8 V <-> 3.3 V level shifters -------------------------
H = 'H shifter'
PARTS['R30'] = R('4.7k', LCSC['4.7k'], H, 'UART_TX -> M_RXD divider top (3.3 V -> 1.72 V)')
PARTS['R31'] = R('5.1k', LCSC['5.1k'], H, 'UART_TX -> M_RXD divider bottom')
PARTS['R32'] = R('100k', LCSC['100k'], H, 'MODEM_DTR -> M_DTR divider top (16.5 uA)')
PARTS['R33'] = R('100k', LCSC['100k'], H, 'MODEM_DTR -> M_DTR divider bottom')
PARTS['Q9'] = PartSpec('Transistor_BJT:MMBT3904', 'MMBT3904', SOT23, 'C20526', 'Common-base shifter: M_TXD -> UART_RX', cluster=H)
PARTS['R34'] = R('10k', LCSC['10k'], H, 'Q9 base to VDD_EXT (1.8 V)')
PARTS['R35'] = R('4.7k', LCSC['4.7k'], H, 'UART_RX pull-up to +3.3V')
PARTS['Q10'] = PartSpec('Transistor_BJT:MMBT3904', 'MMBT3904', SOT23, 'C20526', 'VDD_EXT detector -> MODEM_STATUS_N (active low)', cluster=H)
PARTS['R36'] = R('100k', LCSC['100k'], H, 'Q10 base from VDD_EXT')
PARTS['R37'] = R('100k', LCSC['100k'], H, 'MODEM_STATUS_N pull-up to +3.3V')

# -- I: SIM (SRV05-4 Preferred ESD + Nano SIM holder) -------------------------
I = 'I sim'
PARTS['U9'] = PartSpec('oroc_v3:SRV05-4', 'SRV05-4', 'oroc_v3:SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BL-1', 'C7420376',
                       'SIM ESD TVS array (Preferred SOT-23-6L, shared with U3)', cluster=I)
PARTS['J6'] = PartSpec('oroc_v3:SMN-303', 'SMN-303', 'oroc_v3:SIM-SMD_SMN-303', 'C266888', 'Nano SIM holder', cluster=I)
PARTS['C16'] = C('100nF', LCSC['100nF'], I, desc='SIM VCC bypass')

# -- J: sensors + buzzer + debug pins -----------------------------------------
Jc = 'J sensors'
PARTS['U10'] = PartSpec('Sensor_Motion:LIS2DE12', 'LIS2DH12TR', 'Package_LGA:LGA-12_2x2mm_P0.5mm', 'C110926',
                        'Accelerometer, pin/reg compatible with LIS2DE12 (WHO_AM_I 0x33), ~2 uA', cluster=Jc)
PARTS['R22'] = R('4.7k', LCSC['4.7k'], Jc, 'I2C SDA pull-up')
PARTS['R23'] = R('4.7k', LCSC['4.7k'], Jc, 'I2C SCL pull-up')
PARTS['C17'] = C('100nF', LCSC['100nF'], Jc, desc='Accel VDD bypass')
PARTS['U11'] = PartSpec('oroc_v3:DRV5032FA', 'DRV5032FA', SOT23, 'C140921',
                        'Hall switch, omnipolar, 20 Hz, push-pull, 1.3 uA', cluster=Jc)
PARTS['C18'] = C('100nF', LCSC['100nF'], Jc, desc='Hall VCC bypass')
PARTS['BZ1'] = PartSpec('oroc_v3:MLT-8530', 'MLT-8530', 'oroc_v3:BUZ-SMD_4P-L8.5-W8.5-P8.50-BR', 'C94599', 'Magnetic buzzer', cluster=Jc)
PARTS['Q8'] = PartSpec('Transistor_FET:2N7002', '2N7002', SOT23, 'C8545', 'Buzzer low-side driver', cluster=Jc)
PARTS['R25'] = R('1k', LCSC['1k'], Jc, 'Buzzer gate series')
PARTS['R26'] = R('1M', LCSC['1M'], Jc, 'Buzzer gate pull-down')
PARTS['D2'] = PartSpec('Diode:1N4148W', '1N4148W', SOD123, 'C81598', 'Buzzer flyback', cluster=Jc)
PARTS['TP11'] = TPT('UART_TX', Jc)
PARTS['TP12'] = TPT('I2C_SCL', Jc)
PARTS['TP13'] = TPT('I2C_SDA', Jc)
PARTS['TP14'] = TPT('MODEM_EN', Jc)
PARTS['TP15'] = TPT('MODEM_PWRKEY', Jc)
PARTS['TP16'] = TPT('MODEM_STATUS_N', Jc)
PARTS['TP17'] = TPT('GND', Jc)

SHEET_OF = {}
for _ref, _spec in PARTS.items():
    SHEET_OF[_ref] = 'power_usb' if _spec.cluster[0] in 'ABCDE' else 'mcu_modem'


def markdown_table():
    rows = ['| Ref | Value | Cluster | LCSC | Note |', '|---|---|---|---|---|']

    def key(r):
        import re
        m = re.match(r'([A-Z]+)(\d+)(.*)', r)
        return (m.group(1), int(m.group(2)), m.group(3))

    for ref in sorted(PARTS, key=key):
        s = PARTS[ref]
        dnp = ' [DNP]' if s.dnp else ''
        rows.append(f'| {ref} | {s.value}{dnp} | {s.cluster} | {s.lcsc} | {s.desc} |')
    return '\n'.join(rows)


if __name__ == '__main__':
    print(markdown_table())
