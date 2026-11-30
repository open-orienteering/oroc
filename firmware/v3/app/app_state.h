#ifndef OROC_APP_STATE_H
#define OROC_APP_STATE_H

#include "app_events.h"

void app_state_init(void);
void app_state_handle(const app_event_t *ev);
void app_enter_rx(uint32_t hours);
void app_leave_rx(void);
void app_run_selftest(void);

#endif /* OROC_APP_STATE_H */
