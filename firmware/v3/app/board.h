#ifndef OROC_BOARD_H
#define OROC_BOARD_H

/*
 * oroc_v3 pin map (see docs/v3-pinmap.md). SysConfig CONFIG_* symbols mirror
 * these; the numeric DIO values are for runtime remux (UART USB <-> modem).
 */

#include "ti_drivers_config.h"

/* UART pin sets (PINCM / GPIO mux). USB = ROM bootloader serialIoCfgIndex 2. */
#define OROC_UART_USB_TX_DIO     20u
#define OROC_UART_USB_RX_DIO     22u
#define OROC_UART_MODEM_TX_DIO   13u   /* CC UART0 TX -> 4.7k/5.1k divider -> A7683E RXD */
#define OROC_UART_MODEM_RX_DIO   12u   /* CC UART0 RX <- Q9 MMBT3904 <- A7683E TXD */

/* LIS2DH12TR (pin/register compatible with LIS2DE12, SA0=+3.3V -> 0x19). */
#define OROC_I2C_ADDR_LIS2DE12   0x19u
#define OROC_LIS2DE12_WHO_AM_I   0x33u

/* P25Q16H 2 MB SPI NOR flash (JEDEC ID: 0x85 0x60 0x15). */
#define OROC_FLASH_JEDEC_MFR     0x85u
#define OROC_FLASH_JEDEC_TYPE    0x60u
#define OROC_FLASH_JEDEC_CAP     0x15u

/* VBAT divider: R18=10M (Preferred 0402), R19=4.7M (Preferred 0603). */
#define OROC_VBAT_R_TOP_OHM      10000000u
#define OROC_VBAT_R_BOT_OHM       4700000u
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
