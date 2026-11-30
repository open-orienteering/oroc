"""Root sheet: two hierarchical sheet symbols plus board-level notes."""
from sheet import Sheet, GRID
import power_usb
import mcu_modem


def U(x, y):
    return (x * GRID, y * GRID)


def build():
    sh = Sheet('oroc_v2.kicad_sch', 'oroc_v2 - OpenROC tracker dev board', 1, root=True)
    sh.add_sheet('Power and USB', 'power_usb.kicad_sch', *U(20, 20), *U(50, 30), 2, power_usb.SHEET_UUID)
    sh.add_sheet('MCU, modem, sensors', 'mcu_modem.kicad_sch', *U(90, 20), *U(50, 30), 3, mcu_modem.SHEET_UUID)
    sh.text('oroc_v2 overview', U(20, 12), size=3.0, bold=True)
    sh.text('Sheet 2 - Power and USB\n'
            '  A  2x CR123A / external battery, VBUS-controlled battery disconnect, VBAT\n'
            '  B  TPS62902 buck 3.8 V (+3V8) for the modem, series current measurement point (J2)\n'
            '  C  XC6206 LDO 3.3 V (+3.3V)\n'
            '  D  USB-C, ESD, FSUSB42 mux, DPDT mode switch (modem USB / MCU bridge)\n'
            '  E  CP2102N USB-UART bridge with ROM-bootloader auto-reset\n'
            '\n'
            'Sheet 3 - MCU, modem, sensors\n'
            '  F  CC2340R5 module, MCU power switch, SWD, VOLTMETER divider\n'
            '  G  SIM7080G modem, PWRKEY driver, antenna\n'
            '  H  TXB0106 1.8 V <-> 3.3 V level shifter\n'
            '  I  Nano SIM with EMIF03 filter\n'
            '  J  LIS2DE12 accelerometer, DRV5032 Hall switch, buzzer driver',
            U(20, 75), size=1.5)
    sh.text('Rails:  VBAT (battery or VBUS via D1)  ->  +3V8 (buck)  ->  +3.3V (LDO)\n'
            '        VBUS (USB only, no battery load)  ->  +3V3_USB (CP2102N internal regulator, also feeds the mux)\n'
            'Sources of truth: tools/schgen/*.py. Regenerate with  python3 tools/schgen/generate.py',
            U(90, 75), size=1.5)
    sh.finalize()
    return sh
