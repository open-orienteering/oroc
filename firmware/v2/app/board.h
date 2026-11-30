#ifndef OROC_BOARD_H
#define OROC_BOARD_H

/*
 * oroc_v2 pin map (see docs/v2-pinmap.md). SysConfig CONFIG_* symbols mirror
 * these; the numeric DIO values are for runtime remux (UART USB <-> modem).
 */

#include "ti_drivers_config.h"

/* UART pin sets (PINCM / GPIO mux). USB = ROM bootloader serialIoCfgIndex 2. */
#define OROC_UART_USB_TX_DIO     20u
#define OROC_UART_USB_RX_DIO     22u
#define OROC_UART_MODEM_TX_DIO   13u   /* CC UART0 TX → modem RXD via U8 */
#define OROC_UART_MODEM_RX_DIO   12u   /* CC UART0 RX ← modem TXD via U8 */
#define OROC_UART_MODEM_RTS_DIO   8u
#define OROC_UART_MODEM_CTS_DIO  21u

#define OROC_I2C_ADDR_LIS2DE12   0x18u
#define OROC_LIS2DE12_WHO_AM_I   0x33u

/* VBAT divider: R18=10M, R19=4.7M → Vbat = Vadc * (10+4.7)/4.7 (nominal). */
#define OROC_VBAT_R_TOP_OHM      10000000u
#define OROC_VBAT_R_BOT_OHM       4700000u
/*
 * Optional two-point override (meter at TP1 vs 'vbat raw' A2, same moment);
 * both 0 = use the resistor values above.
 * Board #2 (2026-11-06, USB power): TP1 = 4.80 V, A2 node = 1535 mV, which is
 * the nominal 4.7/14.7 ratio to <0.1 mV, so no override. The 0.44 ratio seen
 * on board #1 (TP1 5.88 V vs 2.594 V) was not reproducible and is dropped.
 */
#define OROC_VBAT_CAL_MV          0u
#define OROC_VBAT_CAL_ADC_MV      0u

/* Defaults (overridden by NVS config). */
#define OROC_DEFAULT_RX_HOURS           8u
#define OROC_DEFAULT_SHAKE_THRESHOLD_MG 250u
#define OROC_DEFAULT_SHAKE_COUNT        3u
#define OROC_DEFAULT_SHAKE_WINDOW_S     2u
#define OROC_DEFAULT_CHANNEL            1u   /* 0=red, 1=blue */
#define OROC_DEFAULT_ACK                1u
#define OROC_DEFAULT_BEEP               1u

#endif /* OROC_BOARD_H */
