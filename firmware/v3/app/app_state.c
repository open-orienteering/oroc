#include "app_state.h"
#include "config.h"
#include "power.h"
#include "radio_srr.h"
#include "buzzer.h"
#include "battery.h"
#include "accel.h"
#include "hall.h"
#include "modem.h"
#include "ext_flash.h"
#include "board.h"
#if OROC_BLE
#include "ble_term.h"
#endif

#include <FreeRTOS.h>
#include <task.h>
#include <stdio.h>

void app_state_init(void)
{
	const oroc_cfg_t *c = config_get();
	power_set_mode(POWER_IDLE);
#if defined(OROC_FORCE_RX) && (OROC_FORCE_RX)
	app_enter_rx(c->rx_hours);
#else
	if (c->boot_rx) {
		app_enter_rx(c->rx_hours);
	}
#endif
}

void app_enter_rx(uint32_t hours)
{
	if (hours == 0) {
		hours = config_get()->rx_hours;
	}
	power_set_mode(POWER_RX);
	power_rx_arm_hours(hours);
#if OROC_BLE
	/*
	 * One RCL, no DMM: the BLE controller must be off the air before the
	 * SRR receiver takes the radio. Stop advertising / drop the link and
	 * wait (bounded) for the stack to report the radio free.
	 */
	ble_term_set_enabled(false);
	for (int i = 0; i < 200 && ble_term_radio_busy(); i++) {
		vTaskDelay(pdMS_TO_TICKS(10));
	}
	if (ble_term_radio_busy()) {
		printf("app: warning, BLE still busy when starting SRR RX\n");
	}
#endif
	radio_srr_set_channel(config_get()->channel);
	radio_srr_set_ack(config_get()->ack_enable != 0);
	radio_srr_start();
	if (config_get()->beep_enable) {
		buzzer_pattern(BUZZ_RX_ON);
	}
	printf("app: RX on for %lu h (ch=%s ack=%d)\n",
	       (unsigned long)hours,
	       radio_srr_channel() ? "BLUE" : "RED",
	       (int)radio_srr_ack());
}

void app_leave_rx(void)
{
	radio_srr_stop();
	power_rx_cancel();
	power_set_mode(POWER_IDLE);
#if OROC_BLE
	int waited = 0;
	for (; waited < 100 && radio_srr_busy(); waited++) {
		vTaskDelay(pdMS_TO_TICKS(10));
	}
	if (radio_srr_busy()) {
		printf("app: warning, SRR radio still busy %d ms after stop\n", waited * 10);
		radio_srr_print_stats();
	}
	ble_term_set_enabled(true);
#endif
	if (config_get()->beep_enable) {
		buzzer_pattern(BUZZ_RX_OFF);
	}
	printf("app: RX off → IDLE\n");
}

void app_run_selftest(void)
{
	int fail = 0;
	printf("=== selftest ===\n");

	/* Accel WHO_AM_I */
	printf("  accel: %s\n", accel_ok() ? "PASS" : "FAIL");
	if (!accel_ok()) fail++;

	/* External 2 MB SPI NOR flash (P25Q16H) */
	{
		uint8_t fid[3];
		ext_flash_jedec(fid);
		printf("  flash: %02X %02X %02X %s\n", fid[0], fid[1], fid[2],
		       ext_flash_ok() ? "PASS" : "FAIL");
		if (!ext_flash_ok()) fail++;
	}

	/* Hall readable */
	printf("  hall:  level=%s (informational)\n", hall_active() ? "MAGNET" : "open");

	/* Battery */
	uint16_t mv = battery_mv();
	bool batt_ok = (mv >= 4000 && mv <= 7000) || battery_vbus_present();
	printf("  vbat:  %u mV %s\n", mv, batt_ok ? "PASS" : "FAIL");
	if (!batt_ok) fail++;

	/* Buzzer */
	printf("  buzzer: chirp\n");
	buzzer_pattern(BUZZ_STATUS);

	/* Radio (SRR RX for half a second; BLE must be off the air meanwhile) */
#if OROC_BLE
	bool ble_was = ble_term_enabled();
	ble_term_set_enabled(false);
	for (int i = 0; i < 200 && ble_term_radio_busy(); i++) {
		vTaskDelay(pdMS_TO_TICKS(10));
	}
#endif
	radio_srr_start();
	vTaskDelay(pdMS_TO_TICKS(500));
	radio_srr_print_stats();
	printf("  radio: PASS (started)\n");
	if (power_mode() != POWER_RX) {
		radio_srr_stop();
#if OROC_BLE
		for (int i = 0; i < 100 && radio_srr_busy(); i++) {
			vTaskDelay(pdMS_TO_TICKS(10));
		}
		ble_term_set_enabled(ble_was);
#endif
	}

	/* Modem optional — only when VBUS or user asks; keep selftest short */
	printf("  modem: STATUS=%d (use 'modem test' for full check)\n",
	       (int)modem_status());

	printf("=== selftest %s (%d fail) ===\n", fail ? "FAIL" : "PASS", fail);
	if (fail) {
		buzzer_pattern(BUZZ_ERROR);
	} else {
		buzzer_pattern(BUZZ_BOOT);
	}
}

static void run_modem_op(void (*fn)(void))
{
	bool was_rx = (power_mode() == POWER_RX);
	if (was_rx) {
		radio_srr_stop();
		power_rx_cancel();
		for (int i = 0; i < 100 && radio_srr_busy(); i++) {
			vTaskDelay(pdMS_TO_TICKS(10));
		}
	}
	power_set_mode(POWER_MODEM);
	fn();
	power_set_mode(POWER_IDLE);
#if OROC_BLE
	if (was_rx) {
		ble_term_set_enabled(true);
	}
#endif
}

static void op_modem_test(void) { (void)modem_test_attach(); }
static void op_modem_send(void) { (void)modem_send_punch(); }

void app_state_handle(const app_event_t *ev)
{
	switch (ev->type) {
	case APP_EVT_SHAKE:
		printf("app: shake → RX\n");
		app_enter_rx(config_get()->rx_hours);
		break;
	case APP_EVT_HALL_SHORT:
		printf("app: hall short — status\n");
		battery_print();
		printf("mode=%s rx_rem=%lu s\n",
		       power_mode() == POWER_RX ? "RX" : "IDLE",
		       (unsigned long)power_rx_remaining_s());
		buzzer_pattern(BUZZ_STATUS);
		break;
	case APP_EVT_HALL_LONG:
		printf("app: hall long — toggle RX\n");
		if (power_mode() == POWER_RX) {
			app_leave_rx();
		} else {
			app_enter_rx(config_get()->rx_hours);
		}
		break;
	case APP_EVT_RX_TIMEOUT:
		printf("app: RX hours elapsed\n");
		app_leave_rx();
		break;
	case APP_EVT_PUNCH:
		/* Already logged/stored/beeped in radio_srr. */
		break;
	case APP_EVT_VBUS:
		printf("app: VBUS %s\n", ev->u.vbus.connected ? "on" : "off");
		break;
	case APP_EVT_CONSOLE_CMD:
		switch (ev->u.console.cmd) {
		case APP_CMD_RX_ON:
			app_enter_rx(ev->u.console.arg);
			break;
		case APP_CMD_RX_OFF:
			app_leave_rx();
			break;
		case APP_CMD_POWER_IDLE:
			app_leave_rx();
			break;
		case APP_CMD_POWER_RX:
			app_enter_rx(ev->u.console.arg ? ev->u.console.arg : config_get()->rx_hours);
			break;
		case APP_CMD_MODEM_TEST:
			run_modem_op(op_modem_test);
			break;
		case APP_CMD_MODEM_SEND:
			run_modem_op(op_modem_send);
			break;
		case APP_CMD_MODEM_ON:
			modem_console_on();
			break;
		case APP_CMD_MODEM_OFF:
			modem_console_off();
			break;
		case APP_CMD_MODEM_AT:
			modem_console_at_exec();
			break;
		case APP_CMD_MODEM_DNS:
			run_modem_op(modem_console_dns_exec);
			break;
		case APP_CMD_MODEM_SCAN:
			run_modem_op(modem_console_scan_exec);
			break;
		case APP_CMD_SELFTEST:
			app_run_selftest();
			break;
		default:
			break;
		}
		break;
	default:
		break;
	}
}
