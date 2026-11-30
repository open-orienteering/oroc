#ifndef OROC_BATTERY_H
#define OROC_BATTERY_H

#include <stdint.h>
#include <stdbool.h>

void battery_init(void);
/* Millivolts at the pack (after the back-to-back FETs / VBAT net). */
uint16_t battery_mv(void);
bool battery_vbus_present(void);
bool battery_usb_sel_mcu(void);   /* SW2 in MCU/bridge position */
void battery_print(void);
void battery_adc_sweep(void);   /* 'vbat raw': raw counts for all ADC channels */

#endif /* OROC_BATTERY_H */
