#ifndef OROC_BUZZER_H
#define OROC_BUZZER_H

#include <stdint.h>
#include <stdbool.h>

typedef enum {
	BUZZ_BOOT = 0,
	BUZZ_PUNCH,
	BUZZ_ACK,
	BUZZ_ERROR,
	BUZZ_LOW_BATT,
	BUZZ_RX_ON,
	BUZZ_RX_OFF,
	BUZZ_STATUS,
} buzz_pattern_t;

void buzzer_init(void);
void buzzer_tone(uint16_t hz, uint16_t ms);
void buzzer_pattern(buzz_pattern_t p);
void buzzer_sweep(uint16_t hz_lo, uint16_t hz_hi, uint16_t step, uint16_t ms_per);
void buzzer_stop(void);

#endif /* OROC_BUZZER_H */
