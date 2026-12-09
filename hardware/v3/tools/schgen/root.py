"""Root sheet: two hierarchical sheet symbols plus board-level notes."""
from sheet import Sheet, GRID
import power_usb
import mcu_modem


def U(x, y):
    return (x * GRID, y * GRID)


def build():
    sh = Sheet('oroc_v3.kicad_sch', 'oroc_v3 - OpenROC tracker (cost & low-power spin)', 1, root=True)
    sh.add_sheet('Power and USB', 'power_usb.kicad_sch', *U(20, 20), *U(50, 30), 2, power_usb.SHEET_UUID)
    sh.add_sheet('MCU, modem, sensors', 'mcu_modem.kicad_sch', *U(90, 20), *U(50, 30), 3, mcu_modem.SHEET_UUID)
    sh.text('oroc_v3 overview', U(20, 12), size=3.0, bold=True)
    sh.text('Sheet 2 - Power and USB\n'
            '  A  2x CR123A holder / J1, VBUS disconnect (R1=1M: 6 uA, RB168MM-40 D1)\n'
            '  B  TPS62902 buck 3.90 V (+3V8, Basic ext-FB 3.0 uA), JP1 solder bridge || J2\n'
            '  C  XC6206 3.3 V main LDO (+3.3V) + MCP1703 18 V USB-only LDO (+3V3_USB)\n'
            '  D  USB-C (MCU-only) + SRV05-4 Preferred ESD + VBUS_DET\n'
            '  E  CH340K 3.3 V USB-UART bridge + auto-reset (R12/R13=100R, R16=100k, R17=10k)\n'
            '\n'
            'Sheet 3 - MCU, modem, sensors\n'
            '  F  CC2340R5 module (direct +3.3V), SWD, VOLTMETER, P25Q16H 2 MB OTA flash\n'
            '  G  A7683E LTE Cat-1 bis modem + AO3401A soft-start load switch + 4x 47uF\n'
            '  H  Discrete Basic 1.8 V <-> 3.3 V level shifters (zero static off-leakage)\n'
            '  I  Nano SIM with SRV05-4 Preferred ESD\n'
            '  J  LIS2DH12TR accelerometer, DRV5032FA Hall switch, MLT-8530 buzzer',
            U(20, 75), size=1.5)
    sh.text('Rails:  VBAT -> +3V8 (3.90 V buck) -> +3.3V (MCU, flash, sensors) & VBAT_MODEM (load switch)\n'
            '        VBUS (USB only, 0 uA battery drain) -> U12 -> +3V3_USB (CH340K @ 3.3 V IO)\n'
            'Sources of truth: tools/schgen/*.py. Regenerate with  python3 tools/schgen/generate.py',
            U(90, 75), size=1.5)
    sh.finalize()
    return sh
