#include "buzzer.h"
#include "board.h"

#include <ti/drivers/PWM.h>
#include <FreeRTOS.h>
#include <task.h>
#include <stdio.h>

static PWM_Handle s_pwm;
static bool s_ok;

void buzzer_init(void)
{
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
}

void buzzer_stop(void)
{
	if (s_ok) {
		PWM_stop(s_pwm);
	}
}

void buzzer_tone(uint16_t hz, uint16_t ms)
{
	if (!s_ok) {
		return;
	}
	if (hz < 100) {
		hz = 100;
	}
	PWM_setPeriod(s_pwm, hz);
	PWM_setDuty(s_pwm, PWM_DUTY_FRACTION_MAX / 2);
	PWM_start(s_pwm);
	vTaskDelay(pdMS_TO_TICKS(ms));
	PWM_stop(s_pwm);
}

void buzzer_pattern(buzz_pattern_t p)
{
	switch (p) {
	case BUZZ_BOOT:
		buzzer_tone(2000, 60);
		vTaskDelay(pdMS_TO_TICKS(40));
		buzzer_tone(2700, 80);
		break;
	case BUZZ_PUNCH:
		buzzer_tone(2700, 40);
		vTaskDelay(pdMS_TO_TICKS(30));
		buzzer_tone(3200, 60);
		break;
	case BUZZ_ACK:
		buzzer_tone(3000, 30);
		break;
	case BUZZ_ERROR:
		buzzer_tone(800, 120);
		vTaskDelay(pdMS_TO_TICKS(60));
		buzzer_tone(800, 120);
		break;
	case BUZZ_LOW_BATT:
		buzzer_tone(600, 200);
		break;
	case BUZZ_RX_ON:
		buzzer_tone(1800, 50);
		vTaskDelay(pdMS_TO_TICKS(30));
		buzzer_tone(2400, 50);
		vTaskDelay(pdMS_TO_TICKS(30));
		buzzer_tone(3000, 80);
		break;
	case BUZZ_RX_OFF:
		buzzer_tone(3000, 50);
		vTaskDelay(pdMS_TO_TICKS(30));
		buzzer_tone(1800, 80);
		break;
	case BUZZ_STATUS:
		buzzer_tone(2200, 40);
		break;
	default:
		break;
	}
}

void buzzer_sweep(uint16_t hz_lo, uint16_t hz_hi, uint16_t step, uint16_t ms_per)
{
	if (step == 0) {
		step = 100;
	}
	for (uint16_t f = hz_lo; f <= hz_hi; f = (uint16_t)(f + step)) {
		printf("beep %u Hz\n", f);
		buzzer_tone(f, ms_per);
		vTaskDelay(pdMS_TO_TICKS(20));
	}
}
