#ifndef OROC_HALL_H
#define OROC_HALL_H

#include <stdint.h>
#include <stdbool.h>

void hall_init(void);
bool hall_active(void);          /* magnet present (DRV5032FA active-low typically) */
void hall_poll(void);            /* debounce; posts SHORT / LONG events */

#endif /* OROC_HALL_H */
