#include "buzzer.h"
#include "board.h"

#include <ti/drivers/PWM.h>
#include <ti/drivers/GPIO.h>
#include <FreeRTOS.h>
#include <semphr.h>
#include <task.h>
#include <stdio.h>

static PWM_Handle s_pwm;
static SemaphoreHandle_t s_lock;
static bool s_ok;

static void lock(void)
{
	if (s_lock != NULL && xTaskGetSchedulerState() == taskSCHEDULER_RUNNING) {
		xSemaphoreTake(s_lock, portMAX_DELAY);
	}
}

static void unlock(void)
{
	if (s_lock != NULL && xTaskGetSchedulerState() == taskSCHEDULER_RUNNING) {
		xSemaphoreGive(s_lock);
	}
}

/*
 * DIO14 drives the gate of Q8 through C30 (1 uF) with R26 (1M) to ground: only edges reach
 * the gate, so a pin stuck high cannot hold the buzzer on (0.24 A DC, rated 95 mA).
 * Two consequences for this driver:
 *  - the pin must rest LOW between tones, otherwise the next tone starts with a falling
 *    edge and the gate only ever goes negative (no sound).  Between tones the pin is a plain
 *    GPIO driven low, independent of the timer;
 *  - the gate level sags with tau = 1 s during a tone (3.3 V at the start, 2.65 V after 0.5 s, 1.65 V
 *    for an endless tone; Q8 needs 1.45 V at most): single tones are limited to BUZZ_MAX_MS, and a
 *    series of tones needs pauses (on for at most half of the time keeps the gate above 2.4 V).
 */
#define BUZZ_MAX_MS   500u
#define BUZZ_DIO      CONFIG_GPIO_LGPTIMER_0_CH2
#define BUZZ_PWM_MUX  GPIO_MUX_PORTCFG_PFUNC1      /* LGPT3 C2 on DIO14, as in ti_drivers_config.c */

static void pin_rest_low(void)
{
	GPIO_setConfig(BUZZ_DIO, GPIO_CFG_OUT_STD | GPIO_CFG_OUT_LOW);
}

static void pin_to_timer(void)
{
	GPIO_setConfigAndMux(BUZZ_DIO, GPIO_CFG_NO_DIR, BUZZ_PWM_MUX);
}

void buzzer_init(void)
{
	if (s_lock == NULL) {
		s_lock = xSemaphoreCreateMutex();
	}
	PWM_Params params;
	PWM_Params_init(&params);
	params.dutyUnits = PWM_DUTY_FRACTION;
	params.dutyValue = PWM_DUTY_FRACTION_MAX / 2;
	params.periodUnits = PWM_PERIOD_HZ;
	params.periodValue = 2700;  /* MLT-8530 typical resonance ~2.7 kHz */
	params.idleLevel = PWM_IDLE_LOW;
	s_pwm = PWM_open(CONFIG_PWM_BUZZER, &params);
	s_ok = (s_pwm != NULL);
	if (!s_ok) {
		printf("buzzer: PWM open failed\n");
	}
	pin_rest_low();
}

static void tone_locked(uint16_t hz, uint16_t ms)
{
	if (!s_ok) {
		return;
	}
	if (hz < 100) {
		hz = 100;
	}
	if (ms > BUZZ_MAX_MS) {
		ms = BUZZ_MAX_MS;
	}
	PWM_setPeriod(s_pwm, hz);
	PWM_setDuty(s_pwm, PWM_DUTY_FRACTION_MAX / 2);
	pin_to_timer();          /* timer output is at its idle level (low) here */
	PWM_start(s_pwm);
	vTaskDelay(pdMS_TO_TICKS(ms));
	PWM_stop(s_pwm);
	pin_rest_low();
}

void buzzer_tone(uint16_t hz, uint16_t ms)
{
	lock();
	tone_locked(hz, ms);
	unlock();
}

void buzzer_pattern(buzz_pattern_t p)
{
	lock();
	switch (p) {
	case BUZZ_BOOT:
		tone_locked(2000, 60);
		vTaskDelay(pdMS_TO_TICKS(40));
		tone_locked(2700, 80);
		break;
	case BUZZ_PUNCH:
		tone_locked(2700, 40);
		vTaskDelay(pdMS_TO_TICKS(30));
		tone_locked(3200, 60);
		break;
	case BUZZ_ACK:
		tone_locked(3000, 30);
		break;
	case BUZZ_ERROR:
		tone_locked(800, 120);
		vTaskDelay(pdMS_TO_TICKS(60));
		tone_locked(800, 120);
		break;
	case BUZZ_LOW_BATT:
		tone_locked(600, 200);
		break;
	case BUZZ_RX_ON:
		tone_locked(1800, 50);
		vTaskDelay(pdMS_TO_TICKS(30));
		tone_locked(2400, 50);
		vTaskDelay(pdMS_TO_TICKS(30));
		tone_locked(3000, 80);
		break;
	case BUZZ_RX_OFF:
		tone_locked(3000, 50);
		vTaskDelay(pdMS_TO_TICKS(30));
		tone_locked(1800, 80);
		break;
	case BUZZ_STATUS:
		tone_locked(2200, 40);
		break;
	default:
		break;
	}
	unlock();
}

void buzzer_sweep(uint16_t hz_lo, uint16_t hz_hi, uint16_t step, uint16_t ms_per)
{
	if (step == 0) {
		step = 100;
	}
	for (uint16_t f = hz_lo; f <= hz_hi; f = (uint16_t)(f + step)) {
		printf("beep %u Hz\n", f);
		buzzer_tone(f, ms_per);
		vTaskDelay(pdMS_TO_TICKS(ms_per + ms_per / 2));   /* pause > tone: see C30 above */
	}
}
