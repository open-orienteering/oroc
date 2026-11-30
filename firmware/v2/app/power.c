#include "power.h"
#include "app_events.h"

#include <ti/drivers/Power.h>
#include <FreeRTOS.h>
#include <task.h>
#include <stdio.h>

static power_mode_t s_mode = POWER_IDLE;
static uint32_t s_rx_deadline_ms;   /* 0 = no deadline */
static bool s_standby_ok = true;

void power_init(void)
{
	s_mode = POWER_IDLE;
	s_rx_deadline_ms = 0;
	/* Start with standby allowed; radio_srr disables it while RX is up. */
	Power_enablePolicy();
	s_standby_ok = true;
}

power_mode_t power_mode(void) { return s_mode; }
bool power_standby_allowed(void) { return s_standby_ok; }

void power_allow_standby(bool allow)
{
	if (allow && !s_standby_ok) {
		Power_enablePolicy();
		s_standby_ok = true;
	} else if (!allow && s_standby_ok) {
		Power_disablePolicy();
		s_standby_ok = false;
	}
}

void power_set_mode(power_mode_t m)
{
	s_mode = m;
	switch (m) {
	case POWER_IDLE:
		power_allow_standby(true);
		break;
	case POWER_RX:
	case POWER_MODEM:
		power_allow_standby(false);
		break;
	}
	printf("power: mode=%s standby=%s\n",
	       m == POWER_IDLE ? "IDLE" : (m == POWER_RX ? "RX" : "MODEM"),
	       s_standby_ok ? "on" : "off");
}

void power_rx_arm_hours(uint32_t hours)
{
	uint32_t now = xTaskGetTickCount() * portTICK_PERIOD_MS;
	if (hours == 0) {
		s_rx_deadline_ms = 0;
	} else {
		s_rx_deadline_ms = now + hours * 3600u * 1000u;
	}
	printf("power: RX armed for %lu h (deadline_ms=%lu)\n",
	       (unsigned long)hours, (unsigned long)s_rx_deadline_ms);
}

void power_rx_cancel(void)
{
	s_rx_deadline_ms = 0;
}

bool power_rx_expired(void)
{
	if (s_rx_deadline_ms == 0) {
		return false;
	}
	uint32_t now = xTaskGetTickCount() * portTICK_PERIOD_MS;
	if ((int32_t)(now - s_rx_deadline_ms) >= 0) {
		app_event_t ev = { .type = APP_EVT_RX_TIMEOUT };
		app_post_event(&ev);
		s_rx_deadline_ms = 0;
		return true;
	}
	return false;
}

uint32_t power_rx_remaining_s(void)
{
	if (s_rx_deadline_ms == 0) {
		return 0xFFFFFFFFu;
	}
	uint32_t now = xTaskGetTickCount() * portTICK_PERIOD_MS;
	if ((int32_t)(s_rx_deadline_ms - now) <= 0) {
		return 0;
	}
	return (s_rx_deadline_ms - now) / 1000u;
}
