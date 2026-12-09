"""Bill of materials for the oroc_v3 schematic: one entry per reference designator.

Reference designators are assigned per cluster (see power_usb.py / mcu_modem.py).
The schematic generator places every entry exactly once; checks.py verifies that.

JLCPCB lists U6, U7 and U10 as "Standard Only", so the board needs Standard PCBA, where every
BOM line pays a loading fee: reuse an existing value before adding a new line.  References must
be letters + digits only (KiCad treats "C10A" as unannotated and exports it as "C10A?").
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
R1206 = 'Resistor_SMD:R_1206_3216Metric'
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


# Every passive below is JLCPCB Basic or Preferred Extended.
LCSC = {
    '100R': 'C25076',       # Basic 0402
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
                        '2x CR123A battery holder (through-hole, hand-soldered by JLCPCB)', cluster=A)
PARTS['J1'] = PartSpec('Connector:Conn_01x02_Pin', 'BAT EXT', HDR2, HDR2_LCSC, 'External battery / bench supply (not fitted)',
                       dnp=True, cluster=A)
PARTS['Q1'] = PartSpec('Transistor_FET:AO3401A', 'AO3401A', SOT23, 'C15127', 'P-MOSFET battery switch (reverse blocking)', cluster=A)
PARTS['Q2'] = PartSpec('Transistor_FET:AO3401A', 'AO3401A', SOT23, 'C15127', 'P-MOSFET battery switch (forward blocking)', cluster=A)
PARTS['R1'] = R('1M', LCSC['1M'], A, 'Gate pull-up to BAT_MID (6 uA at 6 V; immune to hot Q4 leakage and cuts USB plug-in reverse pulse 4.7x)')
# Q3 is an NPN, not a FET.  It has to sink the R2 current (about 45 uA) before Q4 lets go, so its Vbe is
# about 0.58 V at 25 C; with the 4.7k + 1k / 1k base divider (x 6.7) the USB-present threshold is about
# 3.8-4.0 V at 25 C, 4.4-4.6 V at -20 C and 3.2-3.4 V at 70 C (-15 mV/K).  That is high enough for the
# battery to take over before VBAT reaches the buck UVLO when USB is unplugged (up to 60 C), and low
# enough to open Q1/Q2 on a 4.4 V USB supply down to about 0 C.  Below that a weak USB supply leaves the
# cells connected: do not leave exhausted cells in the holder on USB in the cold (they would be charged).
# The 6.7k divider is also the VBUS bleeder.
PARTS['Q3'] = PartSpec('Transistor_BJT:MMBT3904', 'MMBT3904', SOT23, 'C20526', 'VBUS sense (NPN, ~3.9 V threshold at 25 C): pulls X_BAT low', cluster=A)
PARTS['Q4'] = PartSpec('Transistor_FET:2N7002', '2N7002', SOT23, 'C8545', 'G_BAT driver', cluster=A)
PARTS['R2'] = R('100k', LCSC['100k'], A, 'X_BAT pull-up to BAT+ (60 uA from the cells while on USB, 0 uA on battery; sets the Q3 collector current and so the VBUS threshold)')
PARTS['R24'] = R('1k', LCSC['1k'], A, 'VBUS sense divider top part 1 (1k + 4.7k = 5.7k)')
PARTS['R3'] = R('4.7k', LCSC['4.7k'], A, 'VBUS sense divider top part 2 (1k + 4.7k = 5.7k)')
PARTS['R4'] = R('1k', LCSC['1k'], A, 'VBUS sense divider bottom (base-emitter); divider doubles as 6.7k VBUS bleeder')
PARTS['D1'] = PartSpec('Device:D_Schottky', 'RB168MM-40', SOD123, 'C509936', 'VBUS -> VBAT ultra-low-leakage Schottky (ROHM 40 V 1 A, 10 nA @ 6 V 25 C / 1 uA @ 75 C)', cluster=A)
PARTS['C1'] = C('22uF', LCSC['22uF'], A, C0805, 'Buck input at U1 VIN/GND (25 V 0805: ~8 uF effective at 6.6 V; TI needs >= 3 uF)')
PARTS['TP1'] = TPT('VBAT', A)
PARTS['TP10'] = TPT('VBUS', A)

# -- B: buck 3.90 V (TPS62902 external FB with Basic resistors, 3.0 uA divider) -
B = 'B buck'
PARTS['U1'] = PartSpec('oroc_v3:TPS62902RPJR', 'TPS62902RPJR', 'oroc_v3:VQFN-HR-9_L2.0-W1.5-P0.50-TL', 'C2870154',
                       'Buck 3-17 V in, 2 A, external FB mode (S-CONF=GND, 2.5 MHz auto PFM)', cluster=B)
PARTS['L1'] = PartSpec('Device:L', '1uH', 'Inductor_SMD:L_1008_2520Metric', 'C435392', 'Buck inductor', cluster=B)
PARTS['C2'] = C('22uF', LCSC['22uF'], B, C0805, 'Buck output (25 V 0805 Basic, low DC bias loss)')
PARTS['R5'] = R('1M', LCSC['1M'], B, 'FB top part 1 (1M + 100k = 1.1M -> 3.90 V)')
PARTS['R9'] = R('100k', LCSC['100k'], B, 'FB top part 2 (1M + 100k = 1.1M -> 3.90 V)')
PARTS['R6'] = R('200k', LCSC['200k'], B, 'FB bottom (Vref 0.6 V, 3.0 uA divider, Basic 0402)')
PARTS['J2'] = PartSpec('Connector:Conn_01x02_Pin', 'I_MEAS', HDR2, HDR2_LCSC,
                       'Rail break: parallel with JP1 (cut JP1 + fit 1x2 header to measure current)', dnp=True, cluster=B)
# JP1: copper bridge in parallel with J2, closed as manufactured, so no part and no BOM line.  Cut the strip
# between its pads to open the rail; a solder blob over the pads (or a shunt on J2) closes it again.
PARTS['JP1'] = PartSpec('Jumper:SolderJumper_2_Bridged', 'Bridged', 'Jumper:SolderJumper-2_P1.3mm_Bridged_Pad1.0x1.5mm', '',
                        'J2 bypass: bridged solder jumper (0.6 mm copper strip, closed as made)', in_bom=False, cluster=B)
PARTS['TP2'] = TPT('+3V8', B)
PARTS['TP3'] = TPT('GND', B)

# -- C: LDOs 3.3 V (main + USB-only) ------------------------------------------
Cc = 'C ldo'
PARTS['U2'] = PartSpec('Regulator_Linear:XC6206PxxxMR', 'XC6206P332MR', SOT23, 'C5446', 'Main LDO 3.3 V 200 mA, 1 uA Iq', cluster=Cc)
PARTS['C3'] = C('1uF', LCSC['1uF'], Cc, desc='Main LDO input')
PARTS['C4'] = C('1uF', LCSC['1uF'], Cc, desc='Main LDO output')
PARTS['TP4'] = TPT('+3V3', Cc)
PARTS['U12'] = PartSpec('Regulator_Linear:MCP1703Ax-330xxTT', 'MCP1703T-3302E/CB', SOT23, 'C53352',
                        'USB-only LDO 3.3 V (16 V op / 18 V abs max, 250 mA, 1 uF MLCC stable; 0 uA on battery)', cluster=Cc)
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
                       'USB-UART bridge, crystal-less, DTR#/RTS#, no back-feed on TXD/RXD/RTS#', cluster=E)
PARTS['C6'] = C('1uF', LCSC['1uF'], E, desc='Bridge VCC/V3 bypass; with C24 it gives U12 (MCP1703) more than its 1 uF minimum effective output capacitance')
PARTS['R12'] = R('100R', LCSC['100R'], E, 'TXD series (100R: preserves VOL margin with CH340K anti-backfeed diode + DIO22 pull-up)')
PARTS['R13'] = R('100R', LCSC['100R'], E, 'RXD series (100R: light ESD damping, CH340K RXD already has internal anti-backfeed diode)')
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
PARTS['R16'] = R('100k', LCSC['100k'], F, 'RESET pull-up (module has internal R2/C21; 100k lowers Q5/RTS# diode sink current)')
PARTS['R17'] = R('10k', LCSC['10k'], F, 'ccFLASH (bootloader backdoor) pull-up: 10k, not 100k, so that a few uA through Q6 with the port open '
                 '(RTS# low sits a diode drop above DTR# low) cannot read as low; Q6 still saturates on the CH340K 75k RTS# pull-up')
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
# C22 + C29 (2 x 1 uF, same BOM line) between Q11 gate and source: an 18 ms gate ramp that keeps the inrush
# into the 188 uF modem bank near 1 A.  The 100 nF fitted before gave ~4 A and dipped the 3.9 V rail.
PARTS['C22'] = C('1uF', LCSC['1uF'], G, desc='Q11 gate-source soft-start cap 1 of 2')
PARTS['C29'] = C('1uF', LCSC['1uF'], G, desc='Q11 gate-source soft-start cap 2 of 2')
PARTS['R39'] = R('10k', LCSC['10k'], G, 'Q11 soft-start gate series')
PARTS['R40'] = R('100k', LCSC['100k'], G, 'MODEM_EN pull-down (modem off at boot)')
PARTS['Q13'] = PartSpec('Transistor_FET:2N7002', '2N7002', SOT23, 'C8545',
                        'VBAT_MODEM discharge, driven by DIO7 (MODEM_DISCH) 450 ms after MODEM_EN falls (Q11 open by then)', cluster=G)
PARTS['R43'] = R('100k', LCSC['100k'], G, 'MODEM_DISCH pull-down (Q13 off at boot and in standby)')
PARTS['R27'] = R('100R', LCSC['100R'], G, 'VBAT_MODEM discharge resistor (100R into 140-190 uF effective: below 100 mV in 52-70 ms, 1.4 mJ per event)')
PARTS['C10'] = C('47uF', LCSC['47uF'], G, C1206, 'Modem VBAT bulk 1, at U7 pins 34/35 (10 V 1206 Basic)')
PARTS['C26'] = C('47uF', LCSC['47uF'], G, C1206, 'Modem VBAT bulk 2 (10 V 1206 Basic)')
PARTS['C27'] = C('47uF', LCSC['47uF'], G, C1206, 'Modem VBAT bulk 3 (10 V 1206 Basic)')
PARTS['C28'] = C('47uF', LCSC['47uF'], G, C1206, 'Modem VBAT bulk 4 (10 V 1206 Basic)')
PARTS['C11'] = C('100nF', LCSC['100nF'], G, desc='Modem VBAT HF bypass')
PARTS['C12'] = C('33pF', LCSC['33pF'], G, desc='Modem VBAT RF bypass')
PARTS['Q7'] = PartSpec('Transistor_FET:2N7002', '2N7002', SOT23, 'C8545', 'PWRKEY open-drain driver', cluster=G)
PARTS['R20'] = R('100k', LCSC['100k'], G, 'PWRKEY gate pull-down')
PARTS['C15'] = C('33pF', LCSC['33pF'], G, desc='Antenna series element of the pi pad: DC block / ESD (6.9 ohm at 700 MHz)')
PARTS['C13'] = C('DNP', '', G, desc='Antenna pi match (shunt)', dnp=True)
PARTS['C14'] = C('DNP', '', G, desc='Antenna pi match (shunt)', dnp=True)
PARTS['J5'] = PartSpec('Connector:Conn_Coaxial', 'U.FL', 'oroc_v3:U.FL_KH-IPEX-K501-29', 'C411563', 'LTE antenna', cluster=G)
PARTS['TP7'] = TPT('NETLIGHT', G)
PARTS['TP8'] = TPT('M_RESET', G)
PARTS['TP9'] = TPT('VDD_EXT', G)
PARTS['TP18'] = TPT('M_USB_DP', G)
PARTS['TP19'] = TPT('M_USB_DM', G)
PARTS['TP20'] = TPT('M_USB_VBUS', G)
PARTS['TP21'] = TPT('M_BOOT_CFG', G)
PARTS['TP22'] = TPT('M_DBG_TXD', G)

# -- H: discrete Basic 1.8 V <-> 3.3 V level shifters -------------------------
H = 'H shifter'
PARTS['R30'] = R('4.7k', LCSC['4.7k'], H, 'UART_TX -> M_RXD divider top (3.3 V -> 1.72 V, Rth 2.44k: beats +/-10 uA leakage & any RXD pull-up; 0 uA when TX parked low)')
PARTS['R31'] = R('5.1k', LCSC['5.1k'], H, 'UART_TX -> M_RXD divider bottom')
PARTS['R32'] = R('10k', LCSC['10k'], H, 'MODEM_DTR -> M_DTR divider top (stiff enough to pull DTR low against its ~55k pull-up)')
PARTS['R33'] = R('10k', LCSC['10k'], H, 'MODEM_DTR -> M_DTR divider bottom')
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
# TI erratum I2C_01 (SWRZ134, CC2340R5): the SDA/SCL outputs drive high for 1-2 ns when they release the
# line, against a target that is already pulling low (every ACK).  TI requires a series resistor in each
# line between the MCU pin and the bus (pull-ups and targets on the bus side).  100R = existing BOM line.
PARTS['R44'] = R('100R', LCSC['100R'], Jc, 'I2C SCL series resistor (TI erratum I2C_01)')
PARTS['R45'] = R('100R', LCSC['100R'], Jc, 'I2C SDA series resistor (TI erratum I2C_01)')
PARTS['C17'] = C('100nF', LCSC['100nF'], Jc, desc='Accel VDD bypass')
PARTS['U11'] = PartSpec('oroc_v3:DRV5032FA', 'DRV5032FA', SOT23, 'C140921',
                        'Hall switch, omnipolar, 20 Hz, push-pull, 1.3 uA', cluster=Jc)
PARTS['C18'] = C('100nF', LCSC['100nF'], Jc, desc='Hall VCC bypass')
PARTS['BZ1'] = PartSpec('oroc_v3:MLT-8530', 'MLT-8530', 'oroc_v3:BUZ-SMD_4P-L8.5-W8.5-P8.50-BR', 'C94599', 'Magnetic buzzer', cluster=Jc)
PARTS['Q8'] = PartSpec('Transistor_FET:AO3400A', 'AO3400A', SOT23, 'C20917',
                       'Buzzer low-side driver (logic level: 48 mohm at VGS 2.5 V; the coil draws 0.2-0.3 A)', cluster=Jc)
# C30 couples the PWM into the gate: with R26 (1 s) a GPIO that is stuck high (module factory firmware before
# the first flash, or a firmware fault) gives one pulse of about 1 s instead of 0.24 A DC through the 16 ohm
# coil.  Tones up to 0.3 s keep at least 2.9 V of gate drive; longer ones fade towards +/-1.65 V.
PARTS['C30'] = C('1uF', LCSC['1uF'], Jc, desc='Buzzer gate AC coupling (stuck-high GPIO cannot hold the buzzer on)')
PARTS['R26'] = R('1M', LCSC['1M'], Jc, 'Buzzer gate pull-down (1 s with C30)')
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
