#include "hall.h"
#include "board.h"
#include "app_events.h"

#include <ti/drivers/GPIO.h>
#include <FreeRTOS.h>
#include <task.h>

#define DEBOUNCE_MS   30u
#define LONG_HOLD_MS  1500u

/* DRV5032FA: push-pull, OUT low when magnetic field present (omnipolar). */
static bool s_level;          /* true = magnet present */
static bool s_stable;
static uint32_t s_change_ms;
static uint32_t s_press_ms;
static bool s_held;

void hall_init(void)
{
	GPIO_setConfig(CONFIG_GPIO_HALL, GPIO_CFG_IN_NOPULL);
	s_level = (GPIO_read(CONFIG_GPIO_HALL) == 0);
	s_stable = s_level;
	s_change_ms = xTaskGetTickCount() * portTICK_PERIOD_MS;
	s_held = false;
}

bool hall_active(void)
{
	return s_stable;
}

void hall_poll(void)
{
	bool raw = (GPIO_read(CONFIG_GPIO_HALL) == 0);
	uint32_t now = xTaskGetTickCount() * portTICK_PERIOD_MS;

	if (raw != s_level) {
		s_level = raw;
		s_change_ms = now;
	}
	if ((now - s_change_ms) < DEBOUNCE_MS) {
		return;
	}
	if (s_level == s_stable) {
		if (s_stable && s_held && (now - s_press_ms) >= LONG_HOLD_MS) {
			s_held = false;  /* fire once */
			app_event_t ev = { .type = APP_EVT_HALL_LONG };
			app_post_event(&ev);
		}
		return;
	}

	/* Stable transition. */
	bool was = s_stable;
	s_stable = s_level;
	if (s_stable && !was) {
		s_press_ms = now;
		s_held = true;
	} else if (!s_stable && was) {
		uint32_t held = now - s_press_ms;
		if (s_held && held < LONG_HOLD_MS) {
			app_event_t ev = { .type = APP_EVT_HALL_SHORT };
			app_post_event(&ev);
		}
		s_held = false;
	}
}
