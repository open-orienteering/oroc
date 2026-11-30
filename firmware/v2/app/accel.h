#ifndef OROC_ACCEL_H
#define OROC_ACCEL_H

#include <stdint.h>
#include <stdbool.h>

void accel_init(void);
bool accel_ok(void);
int  accel_read_xyz(int16_t *x_mg, int16_t *y_mg, int16_t *z_mg);
uint32_t accel_int_count(void);
void accel_set_shake(uint16_t threshold_mg, uint8_t count, uint8_t window_s);
void accel_poll(void);   /* call from app task; posts APP_EVT_SHAKE */

#endif /* OROC_ACCEL_H */
