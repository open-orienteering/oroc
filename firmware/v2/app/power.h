#ifndef OROC_POWER_H
#define OROC_POWER_H

#include <stdint.h>
#include <stdbool.h>

typedef enum {
	POWER_IDLE = 0,   /* standby allowed, radio off */
	POWER_RX,         /* radio listening, standby blocked */
	POWER_MODEM,      /* modem session in progress */
} power_mode_t;

void power_init(void);
power_mode_t power_mode(void);
void power_set_mode(power_mode_t m);

/* RX-mode deadline management (hours from now; 0 = forever until off). */
void power_rx_arm_hours(uint32_t hours);
void power_rx_cancel(void);
bool power_rx_expired(void);
uint32_t power_rx_remaining_s(void);

/* Allow / deny TI Power policy (standby). */
void power_allow_standby(bool allow);
bool power_standby_allowed(void);

#endif /* OROC_POWER_H */
