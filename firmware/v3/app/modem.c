#include "modem.h"
#include "board.h"
#include "uart_mux.h"
#include "config.h"
#include "punch_store.h"
#include "battery.h"
#include "buzzer.h"

#include <ti/drivers/GPIO.h>
#include <ti/devices/DeviceFamily.h>
#include DeviceFamily_constructPath(driverlib/pmctl.h)
#include <FreeRTOS.h>
#include <task.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>

static int at_expect(const char *cmd, const char *expect, uint32_t timeout_ms)
{
	char resp[256];
	int n = modem_at(cmd, resp, sizeof(resp), timeout_ms);
	if (n < 0) {
		printf("modem: AT fail '%s'\n", cmd);
		return -1;
	}
	printf("modem> %s\n%s", cmd, resp);
	if (expect && strstr(resp, expect) == NULL) {
		printf("modem: expected '%s'\n", expect);
		return -1;
	}
	return 0;
}

/*
 * VBAT_MODEM switching (SIMCom A7683E HD V1.04: the supply must be below 100 mV for at least
 * 2 s before it is applied again).
 *
 *   off:  inputs of the module low -> MODEM_EN = 0 -> 450 ms for Q11 to open completely (gate:
 *         2 uF / R38 100k; no current through Q11 and Q13 at the same time) -> MODEM_DISCH = 1
 *         (DIO7 -> Q13 / R27 100R; below 100 mV after ~60 ms).  MODEM_DISCH then stays high for
 *         MODEM_OFF_MIN_MS so the capacitor bank cannot creep back up, and is released by
 *         modem_poll() (R43 would otherwise cost 33 uA for good).
 *   on:   wait out MODEM_OFF_MIN_MS, MODEM_DISCH = 0, then MODEM_EN = 1.
 *
 * Only the app task switches these two pins; modem_boot_hold() runs before the scheduler.
 */
#define MODEM_OFF_MIN_MS       2500u
/*
 * Battery gate (2 x CR123A, no USB).  The open-circuit voltage of Li-MnO2 says little about a
 * weak or cold pack, so there are two checks: open circuit before the switch closes and under
 * load once the module has booted.  Starting values, not yet tuned on a board.
 */
#define MODEM_BATT_MIN_MV      5000u   /* open circuit */
#define MODEM_BATT_MIN_LOAD_MV 4600u   /* module running, ~0.3 s average (R18/R19/C21) */
#define MODEM_BATT_SETTLE_MS   1500u   /* divider settling after a cold start (tau 0.32 s) */

static TickType_t s_en_low_tick;
static bool s_en_high;
static bool s_disch_held;

bool modem_en_is_high(void) { return s_en_high; }

/* Nothing may feed the module once its supply is gone (UART_TX -> R30/R31, DTR -> R32/R33). */
static void modem_inputs_low(void)
{
	GPIO_write(CONFIG_GPIO_MODEM_PWRKEY, 0);
	GPIO_write(CONFIG_GPIO_MODEM_DTR, 0);
	uart_mux_modem_tx(false);
}

static void modem_cut_and_discharge(void)
{
	modem_inputs_low();
	s_en_high = false;
	GPIO_write(CONFIG_GPIO_MODEM_EN, 0);
	GPIO_write(CONFIG_GPIO_MODEM_DISCH, 0);
	s_disch_held = false;
	/* Wait for Q11 to open completely before discharging. */
	vTaskDelay(pdMS_TO_TICKS(450));
	GPIO_write(CONFIG_GPIO_MODEM_DISCH, 1);
	s_disch_held = true;
	vTaskDelay(pdMS_TO_TICKS(250));
	s_en_low_tick = xTaskGetTickCount();
}

/* App loop (every 20 ms): let go of the discharge FET once the off time has passed. */
void modem_poll(void)
{
	static bool gone_seen;
	static TickType_t gone_since;

	if (s_disch_held && (xTaskGetTickCount() - s_en_low_tick) >= pdMS_TO_TICKS(MODEM_OFF_MIN_MS)) {
		GPIO_write(CONFIG_GPIO_MODEM_DISCH, 0);
		s_disch_held = false;
	}
	/* Module left on and then gone by itself (AT+CPOF from the console, under-voltage): no reason
	 * to keep the switch closed and UART_TX high (0.34 mA in R30/R31 + 70 uA in R38..R40). */
	if (s_en_high && !modem_status()) {
		TickType_t now = xTaskGetTickCount();
		if (!gone_seen) {
			gone_seen = true;
			gone_since = now;
		} else if ((now - gone_since) >= pdMS_TO_TICKS(500)) {
			gone_seen = false;
			printf("modem: module is off, opening the supply switch\n");
			modem_cut_and_discharge();
		}
	} else {
		gone_seen = false;
	}
}

/*
 * main(), right after Board_init() and before the scheduler.  A reset of the MCU alone releases
 * MODEM_EN, and R40 then opens Q11 within ~100 ms under a module that is still running.
 * After a reset from outside (reset pin: USB auto-reset, Tag-Connect; debugger) with the module
 * up (STATUS low), take MODEM_EN back so that modem_init() can shut the module down with PWRKEY
 * instead of pulling its supply.
 * Not after a power-on or brown-out reset (the battery may be the reason) and not after a reset
 * the firmware caused itself (app_fatal() has opened the switch; a crash loop must not keep the
 * module powered).
 */
void modem_boot_hold(void)
{
	uint32_t why = PMCTLGetResetReason();
	uint32_t src = why & PMCTL_RSTSTA_RESETSRC_M;
	uint32_t sys = why & PMCTL_RSTSTA_SYSSRC_M;
	/* SWCU193A Table 8-1: after a pin reset SYSSRC is "x" (left over from an earlier system reset). */
	bool pin = src == PMCTL_RSTSTA_RESETSRC_PINRESET && (why & PMCTL_RSTSTA_TSDEV_M) == 0;
	bool dbg = src == PMCTL_RSTSTA_RESETSRC_SYSRESET &&
	           (sys == PMCTL_RSTSTA_SYSSRC_SWDRSTEV || sys == PMCTL_RSTSTA_SYSSRC_CPURSTEV);
	if ((pin || dbg) && GPIO_read(CONFIG_GPIO_MODEM_STATUS) == 0) {
		GPIO_write(CONFIG_GPIO_MODEM_DISCH, 0);
		GPIO_write(CONFIG_GPIO_MODEM_EN, 1);
		s_en_high = true;
	}
}

void modem_init(void)
{
	/* R37 (100k external PU to +3.3V) pulls DIO9 high when modem is off;
	 * Q10 pulls DIO9 low when A7683E VDD_EXT (1.8 V) is up. */
	GPIO_setConfig(CONFIG_GPIO_MODEM_STATUS, GPIO_CFG_INPUT | GPIO_CFG_IN_NOPULL);
	if (s_en_high) {
		printf("modem: still running after a reset of the MCU, shutting it down\n");
		modem_power_off();
	} else {
		/*
		 * Always, not only when STATUS is low: after a reset the module may already be off
		 * while its capacitor bank still holds charge.  Costs 0.7 s at boot.
		 */
		modem_cut_and_discharge();
	}
}

bool modem_status(void)
{
	/* Active-low open-collector Q10 driven by A7683E VDD_EXT. */
	return GPIO_read(CONFIG_GPIO_MODEM_STATUS) == 0;
}

int modem_power_on(void)
{
	if (s_en_high && modem_status()) {
		return 0;
	}
	if (s_en_high) {
		/*
		 * Supply on but the module is off (it shut itself down, or AT+CPOF from the
		 * console): start again from a discharged rail rather than pulsing PWRKEY into
		 * a module in an unknown state.
		 */
		modem_cut_and_discharge();
	}
	/* Refuse to enable the modem on a depleted battery pack to avoid brown-out loops. */
	bool on_battery = !battery_vbus_present();
	if (on_battery) {
		TickType_t up = xTaskGetTickCount();
		if (up < pdMS_TO_TICKS(MODEM_BATT_SETTLE_MS)) {
			vTaskDelay(pdMS_TO_TICKS(MODEM_BATT_SETTLE_MS) - up);
		}
		uint16_t mv = battery_mv();
		if (mv < MODEM_BATT_MIN_MV) {
			printf("modem: low battery (%u mV < %u mV), refusing power-on\n", mv, MODEM_BATT_MIN_MV);
			buzzer_pattern(BUZZ_LOW_BATT);
			return -1;
		}
	}
	/* Minimum off-time below 100 mV (+1 tick: vTaskDelay rounds down). */
	TickType_t off_ticks = xTaskGetTickCount() - s_en_low_tick;
	if (off_ticks < pdMS_TO_TICKS(MODEM_OFF_MIN_MS)) {
		vTaskDelay(pdMS_TO_TICKS(MODEM_OFF_MIN_MS) - off_ticks + 1);
	}
	/* Discharge FET off before Q11 closes (~18 ms gate ramp into 188 uF). */
	GPIO_write(CONFIG_GPIO_MODEM_DISCH, 0);
	s_disch_held = false;
	s_en_high = true;
	GPIO_write(CONFIG_GPIO_MODEM_EN, 1);
	vTaskDelay(pdMS_TO_TICKS(150));

	printf("modem: PWRKEY pulse\n");
	GPIO_write(CONFIG_GPIO_MODEM_PWRKEY, 1);
	vTaskDelay(pdMS_TO_TICKS(1200));  /* A7683E: >= 50 ms, well below the 2.5 s power-off press */
	GPIO_write(CONFIG_GPIO_MODEM_PWRKEY, 0);

	for (int i = 0; i < 50; i++) {
		vTaskDelay(pdMS_TO_TICKS(200));
		if (modem_status()) {
			printf("modem: STATUS low %d ms after the PWRKEY pulse\n", (i + 1) * 200);
			/* Only now may UART_TX go high: the module's I/O supply is up. */
			uart_mux_modem_tx(true);
			vTaskDelay(pdMS_TO_TICKS(2500)); /* A7683E boot settle */
			if (on_battery && !battery_vbus_present()) {
				uint16_t mv = battery_mv();
				if (mv < MODEM_BATT_MIN_LOAD_MV) {
					printf("modem: battery sags to %u mV under load (< %u mV), powering off\n",
					       mv, MODEM_BATT_MIN_LOAD_MV);
					/* Shut down immediately — do not wait up to 15 s in modem_sync() while
					 * the module starts LTE cell search / TX bursts on a sagging pack. */
					modem_power_off();
					buzzer_pattern(BUZZ_LOW_BATT);
					return -1;
				}
			}
			return 0;
		}
	}
	printf("modem: VDD_EXT timeout (cutting VBAT_MODEM)\n");
	modem_cut_and_discharge();
	return -1;
}

/* Wait until STATUS shows the module off; true if it did within the time. */
static bool modem_wait_off(uint32_t ms)
{
	for (uint32_t t = 0; t < ms; t += 20) {
		if (!modem_status()) {
			return true;
		}
		vTaskDelay(pdMS_TO_TICKS(20));
	}
	return !modem_status();
}

int modem_power_off(void)
{
	if (modem_status()) {
		bool told = false;
		if (uart_mux_get() == UART_MUX_MODEM) {
			char r[64];
			/* A76XX AT Command Manual V1.12 §3.2.5: max response time 9000 ms. */
			told = modem_at("AT+CPOF", r, sizeof(r), 9000) > 0 && strstr(r, "OK") != NULL;
		}
		uart_mux_modem_tx(false);
		if (told) {
			(void)modem_wait_off(10000);
		} else {
			GPIO_write(CONFIG_GPIO_MODEM_PWRKEY, 1);
			(void)modem_wait_off(3000);
			GPIO_write(CONFIG_GPIO_MODEM_PWRKEY, 0);
			(void)modem_wait_off(6000);
		}
	}
	modem_cut_and_discharge();
	return modem_status() ? -1 : 0;
}

int modem_at(const char *cmd, char *resp, size_t resp_cap, uint32_t timeout_ms)
{
	if (uart_mux_get() != UART_MUX_MODEM) {
		return -1;
	}
	char line[96];
	snprintf(line, sizeof(line), "%s\r\n", cmd);
	modem_uart_write(line, strlen(line));

	if (resp == NULL || resp_cap == 0) {
		vTaskDelay(pdMS_TO_TICKS(timeout_ms));
		return 0;
	}
	memset(resp, 0, resp_cap);
	size_t got = 0;
	uint32_t t0 = xTaskGetTickCount();
	/*
	 * Read in chunks (PARTIAL mode returns on RX idle): a one-byte read per
	 * UART2_readTimeout() stops/restarts the RX DMA each time and the ring
	 * buffer overflowed on long replies (AT+CBANDCFG? lost bytes).
	 */
	while ((xTaskGetTickCount() - t0) < pdMS_TO_TICKS(timeout_ms)) {
		size_t room = resp_cap - 1 - got;
		if (room == 0) {
			break;
		}
		int n = modem_uart_read((uint8_t *)&resp[got], room, 50);
		if (n > 0) {
			got += (size_t)n;
			resp[got] = 0;
			if (strstr(resp, "OK") || strstr(resp, "ERROR") ||
			    strstr(resp, "DOWNLOAD") || strstr(resp, "+CIPOPEN:") ||
			    strstr(resp, "+NETOPEN:")) {
				/* small settle for trailing lines */
				vTaskDelay(pdMS_TO_TICKS(50));
				while (got + 1 < resp_cap &&
				       (n = modem_uart_read((uint8_t *)&resp[got], resp_cap - 1 - got, 20)) > 0) {
					got += (size_t)n;
					resp[got] = 0;
				}
				return (int)got;
			}
		}
	}
	return (got > 0) ? (int)got : -1;
}

/*
 * The first "AT" after (re)taking the UART is regularly unanswered (seen on
 * the SIM7080G of v2), and the A7683E UART is ready about 8 s after power-on:
 * poke it quietly until it talks.
 */
static int modem_sync(int tries)
{
	for (int i = 0; i < tries; i++) {
		if (!modem_status()) {
			/* Module dropped VDD_EXT (e.g. UVLO): stop driving UART_TX immediately. */
			uart_mux_modem_tx(false);
			return -1;
		}
		char resp[32];
		if (modem_at("AT", resp, sizeof(resp), 500) > 0 && strstr(resp, "OK")) {
			return 0;
		}
		vTaskDelay(pdMS_TO_TICKS(100));
	}
	return -1;
}

/* ---- console helpers (run in the app task) ---- */

static char s_console_at[96];
static volatile bool s_console_at_pending;

void modem_console_on(void)
{
	uart_mux_set(UART_MUX_MODEM);
	int rc = modem_power_on();
	uart_mux_set(UART_MUX_USB);
	printf("modem on: %s\n", rc == 0 ? "ok" : "failed (see above)");
}

void modem_console_off(void)
{
	uart_mux_set(UART_MUX_MODEM);
	int rc = modem_power_off();
	uart_mux_set(UART_MUX_USB);
	printf("modem off: %s\n", rc == 0 ? "ok" : "modem still on (STATUS low)");
}

int modem_console_at_set(const char *cmd)
{
	if (s_console_at_pending) {
		return -1;
	}
	strncpy(s_console_at, cmd, sizeof(s_console_at) - 1);
	s_console_at[sizeof(s_console_at) - 1] = 0;
	s_console_at_pending = true;
	return 0;
}

void modem_console_at_exec(void)
{
	if (!s_console_at_pending) {
		return;
	}
	if (!modem_status()) {
		printf("modem at: modem is off (modem on)\n");
		s_console_at_pending = false;
		return;
	}
	uart_mux_set(UART_MUX_MODEM);
	char resp[512];   /* AT+CBANDCFG? etc. exceed 256 */
	int synced = modem_sync(3);
	int n = (synced == 0) ? modem_at(s_console_at, resp, sizeof(resp), 5000) : -1;
	uart_mux_set(UART_MUX_USB);
	if (synced != 0) {
		printf("modem at: modem does not answer AT (powered? baud?)\n");
	} else if (n <= 0) {
		printf("modem at: no response to '%s'\n", s_console_at);
	} else {
		printf("%s", resp);
		if (resp[n - 1] != '\n') printf("\n");
	}
	s_console_at_pending = false;
}

static int modem_session_begin(void)
{
	if (uart_mux_set(UART_MUX_MODEM) != 0) {
		printf("modem: UART mux failed\n");
		return -1;
	}
	if (modem_power_on() != 0) {
		uart_mux_set(UART_MUX_USB);
		return -1;
	}
	if (modem_sync(25) == 0) {
		return 0;
	}
	printf("modem: no AT response\n");
	modem_power_off();
	uart_mux_set(UART_MUX_USB);
	return -1;
}

static void modem_session_end(void)
{
	modem_power_off();
	uart_mux_set(UART_MUX_USB);
}

int modem_selftest(void)
{
	if (modem_session_begin() != 0) {
		return -1;
	}
	int rc = at_expect("ATI", "OK", 2000);
	modem_session_end();
	return rc;
}

/* The SIM is read a few seconds after the UART answers: ask until it is ready. */
static int modem_wait_sim(void)
{
	for (int i = 0; i < 10; i++) {
		char resp[96];
		if (modem_at("AT+CPIN?", resp, sizeof(resp), 3000) > 0) {
			if (strstr(resp, "READY") != NULL) {
				return 0;
			}
			if (strstr(resp, "SIM PIN") != NULL || strstr(resp, "SIM PUK") != NULL) {
				printf("modem: SIM is locked (PIN/PUK)\n");
				return -1;
			}
		}
		vTaskDelay(pdMS_TO_TICKS(1000));
	}
	printf("modem: SIM not ready (inserted? contacts?)\n");
	return -1;
}

static int modem_attach_script(void)
{
	const oroc_cfg_t *c = config_get();
	char cmd[96];

	if (at_expect("ATE0", "OK", 1000) != 0) return -1;
	if (modem_wait_sim() != 0) return -1;
	/* LTE only.  The A7683E has no other mode and may answer ERROR: not a reason to give up. */
	(void)at_expect("AT+CNMP=38", "OK", 2000);
	snprintf(cmd, sizeof(cmd), "AT+CGDCONT=1,\"IP\",\"%s\"", c->apn);
	if (at_expect(cmd, "OK", 2000) != 0) return -1;
	if (at_expect("AT+CSQ", "OK", 2000) != 0) return -1;
	if (at_expect("AT+CEREG?", "OK", 2000) != 0) return -1;
	if (at_expect("AT+COPS?", "OK", 5000) != 0) return -1;

	/* Wait for registration (CEREG 1 or 5). */
	bool registered = false;
	for (int i = 0; i < 30 && !registered; i++) {
		char resp[128];
		if (modem_at("AT+CEREG?", resp, sizeof(resp), 2000) > 0) {
			printf("%s", resp);
			if (strstr(resp, "+CEREG: 0,1") || strstr(resp, "+CEREG: 0,5")) {
				registered = true;
				break;
			}
		}
		vTaskDelay(pdMS_TO_TICKS(2000));
	}
	if (!registered) {
		printf("modem: not registered (no network/antenna?)\n");
		return -1;
	}
	/* A7683E socket stack: AT+CIPRXGET=1 (manual read) + AT+NETOPEN */
	at_expect("AT+CIPRXGET=1", "OK", 2000);
	at_expect("AT+NETOPEN", "OK", 15000);
	for (int i = 0; i < 15; i++) {
		char resp[160];
		if (modem_at("AT+IPADDR", resp, sizeof(resp), 2000) > 0 &&
		    strstr(resp, "+IPADDR:") != NULL &&
		    strstr(resp, "0.0.0.0") == NULL) {
			printf("%s", resp);
			return 0;
		}
		vTaskDelay(pdMS_TO_TICKS(1000));
	}
	printf("modem: NETOPEN / IPADDR failed\n");
	return -1;
}

int modem_test_attach(void)
{
	if (modem_session_begin() != 0) {
		return -1;
	}
	int rc = modem_attach_script();
	modem_session_end();
	printf("modem: attach %s\n", rc == 0 ? "PASS" : "FAIL");
	return rc;
}

static const uint8_t *find_bytes(const uint8_t *h, size_t hn, const char *needle);
static size_t modem_read_idle(uint8_t *buf, size_t cap, uint32_t first_ms, uint32_t idle_ms);

int modem_send_punch(void)
{
	const oroc_cfg_t *c = config_get();
	const punch_rec_t *p = punch_store_latest();
	char cmd[128];
	char payload[192];

	if (modem_session_begin() != 0) {
		return -1;
	}
	if (modem_attach_script() != 0) {
		modem_session_end();
		return -1;
	}

	if (p) {
		snprintf(payload, sizeof(payload),
		         "{\"kind\":%u,\"link\":%lu,\"cn\":%u,\"card\":%lu,\"t\":%lu,\"rssi\":%d}",
		         (unsigned)p->frame.kind,
		         (unsigned long)p->frame.link_id,
		         (unsigned)p->frame.cn,
		         (unsigned long)p->frame.card,
		         (unsigned long)p->frame.time_s,
		         (int)p->rssi);
	} else {
		snprintf(payload, sizeof(payload),
		         "{\"kind\":0,\"link\":0,\"card\":0,\"t\":0,\"rssi\":0,\"note\":\"no-punch\"}");
	}

	/* A7683E UDP socket open + send (AT+CIPOPEN / AT+CIPSEND) */
	at_expect("AT+CIPCLOSE=0", NULL, 2000);
	if (at_expect("AT+CIPOPEN=0,\"UDP\",,,5000", "+CIPOPEN: 0,0", 10000) != 0) {
		modem_session_end();
		return -1;
	}
	snprintf(cmd, sizeof(cmd), "AT+CIPSEND=0,%u,\"%s\",%u\r\n", (unsigned)strlen(payload), c->host, c->port);
	int send_rc = -1;
	{
		char resp[128];
		modem_uart_write(cmd, strlen(cmd));
		size_t n = modem_read_idle((uint8_t *)resp, sizeof(resp) - 1, 2000, 50);
		resp[n] = 0;
		if (find_bytes((uint8_t *)resp, n, ">") != NULL) {
			modem_uart_write(payload, strlen(payload));
			n = modem_read_idle((uint8_t *)resp, sizeof(resp) - 1, 5000, 150);
			resp[n] = 0;
			if (strstr(resp, "OK") != NULL || strstr(resp, "+CIPSEND:") != NULL) {
				send_rc = 0;
			}
		} else {
			printf("modem: CIPSEND no '>' prompt (%s)\n", resp);
		}
	}
	at_expect("AT+CIPCLOSE=0", "OK", 3000);
	at_expect("AT+NETCLOSE", "OK", 5000);
	modem_session_end();
	printf("modem: send %s (%s)\n", send_rc == 0 ? "done" : "FAILED", payload);
	return send_rc;
}

/* ---- 'modem dns': round-trip UDP test against a public DNS server ---- */

static char s_dns_name[64];
static char s_dns_server[40];
static volatile bool s_dns_pending;

int modem_console_dns_set(const char *name, const char *server)
{
	if (s_dns_pending) {
		return -1;
	}
	strncpy(s_dns_name, (name && *name) ? name : "example.com", sizeof(s_dns_name) - 1);
	strncpy(s_dns_server, (server && *server) ? server : "8.8.8.8", sizeof(s_dns_server) - 1);
	s_dns_name[sizeof(s_dns_name) - 1] = 0;
	s_dns_server[sizeof(s_dns_server) - 1] = 0;
	s_dns_pending = true;
	return 0;
}

static const uint8_t *find_bytes(const uint8_t *h, size_t hn, const char *needle)
{
	size_t nn = strlen(needle);
	for (size_t i = 0; i + nn <= hn; i++) {
		if (memcmp(h + i, needle, nn) == 0) {
			return h + i;
		}
	}
	return NULL;
}

/* Binary-safe: read until the line goes idle for idle_ms (or buffer full). */
static size_t modem_read_idle(uint8_t *buf, size_t cap, uint32_t first_ms, uint32_t idle_ms)
{
	size_t got = 0;
	uint32_t to = first_ms;
	while (got < cap) {
		int n = modem_uart_read(buf + got, cap - got, to);
		if (n <= 0) {
			break;
		}
		got += (size_t)n;
		to = idle_ms;
	}
	return got;
}

/* Build a standard recursive A query; returns length. */
static size_t dns_build_query(uint8_t *q, size_t cap, const char *name, uint16_t id)
{
	size_t n = 0;
	if (cap < 12 + strlen(name) + 2 + 4) {
		return 0;
	}
	q[n++] = (uint8_t)(id >> 8); q[n++] = (uint8_t)id;
	q[n++] = 0x01; q[n++] = 0x00;          /* RD */
	q[n++] = 0x00; q[n++] = 0x01;          /* QDCOUNT */
	q[n++] = 0; q[n++] = 0; q[n++] = 0; q[n++] = 0; q[n++] = 0; q[n++] = 0;
	const char *p = name;
	while (*p) {
		const char *dot = strchr(p, '.');
		size_t len = dot ? (size_t)(dot - p) : strlen(p);
		if (len == 0 || len > 63) {
			return 0;
		}
		q[n++] = (uint8_t)len;
		memcpy(&q[n], p, len);
		n += len;
		p = dot ? dot + 1 : p + len;
	}
	q[n++] = 0;
	q[n++] = 0x00; q[n++] = 0x01;          /* QTYPE A */
	q[n++] = 0x00; q[n++] = 0x01;          /* QCLASS IN */
	return n;
}

/* Skip a (possibly compressed) name; returns new offset or 0 on error. */
static size_t dns_skip_name(const uint8_t *m, size_t len, size_t off)
{
	while (off < len) {
		uint8_t l = m[off];
		if (l == 0) {
			return off + 1;
		}
		if ((l & 0xC0) == 0xC0) {
			return (off + 2 <= len) ? off + 2 : 0;
		}
		off += 1 + l;
	}
	return 0;
}

static void dns_print_answer(const uint8_t *m, size_t len, uint16_t id)
{
	if (len < 12) {
		printf("dns: short reply (%u B)\n", (unsigned)len);
		return;
	}
	uint16_t rid = (uint16_t)(m[0] << 8 | m[1]);
	uint8_t rcode = m[3] & 0x0F;
	uint16_t qd = (uint16_t)(m[4] << 8 | m[5]);
	uint16_t an = (uint16_t)(m[6] << 8 | m[7]);
	printf("dns: reply id=0x%04x%s qr=%u rcode=%u answers=%u\n",
	       rid, rid == id ? "" : " (MISMATCH)", (m[2] >> 7) & 1, rcode, an);
	size_t off = 12;
	for (uint16_t i = 0; i < qd && off; i++) {
		off = dns_skip_name(m, len, off);
		if (off) off += 4;
	}
	for (uint16_t i = 0; i < an && off && off + 10 <= len; i++) {
		off = dns_skip_name(m, len, off);
		if (!off || off + 10 > len) break;
		uint16_t type = (uint16_t)(m[off] << 8 | m[off + 1]);
		uint32_t ttl = (uint32_t)m[off + 4] << 24 | (uint32_t)m[off + 5] << 16 |
		               (uint32_t)m[off + 6] << 8 | m[off + 7];
		uint16_t rdlen = (uint16_t)(m[off + 8] << 8 | m[off + 9]);
		off += 10;
		if (off + rdlen > len) break;
		if (type == 1 && rdlen == 4) {
			printf("dns:   A %u.%u.%u.%u  ttl=%lu\n",
			       m[off], m[off + 1], m[off + 2], m[off + 3], (unsigned long)ttl);
		} else {
			printf("dns:   type=%u rdlen=%u ttl=%lu\n", type, rdlen, (unsigned long)ttl);
		}
		off += rdlen;
	}
}

#define DNS_RESP_CAP 256u
#define DNS_PKT_CAP  512u

/* resp / pkt come from the heap: 768 B more on the app task stack left 40 B of headroom. */
static int modem_dns_query(char *resp, uint8_t *pkt)
{
	char cmd[128];

	if (modem_power_on() != 0) {
		return -1;
	}
	if (modem_sync(25) != 0) {
		printf("modem: no AT response, powering off\n");
		modem_power_off();
		return -1;
	}
	/* Reuse an already-active network context (A7683E AT+IPADDR). */
	if (modem_at("AT+IPADDR", resp, DNS_RESP_CAP, 2000) <= 0 ||
	    strstr(resp, "+IPADDR:") == NULL || strstr(resp, "0.0.0.0") != NULL) {
		printf("modem: attaching...\n");
		if (modem_attach_script() != 0) {
			return -1;
		}
	} else {
		printf("modem: IP already active\n");
	}

	at_expect("AT+CIPRXGET=1", "OK", 2000);
	at_expect("AT+CIPCLOSE=0", NULL, 2000);
	if (at_expect("AT+CIPOPEN=0,\"UDP\",,,5300", "+CIPOPEN: 0,0", 15000) != 0) {
		return -1;
	}

	uint16_t id = (uint16_t)(xTaskGetTickCount() ^ 0x5A5A);
	size_t qlen = dns_build_query(pkt, DNS_PKT_CAP, s_dns_name, id);
	if (qlen == 0) {
		printf("dns: bad name '%s'\n", s_dns_name);
		at_expect("AT+CIPCLOSE=0", "OK", 3000);
		return -1;
	}
	snprintf(cmd, sizeof(cmd), "AT+CIPSEND=0,%u,\"%s\",53\r\n", (unsigned)qlen, s_dns_server);
	modem_uart_write(cmd, strlen(cmd));
	size_t n = modem_read_idle((uint8_t *)resp, DNS_RESP_CAP - 1, 2000, 50);
	resp[n] = 0;
	if (find_bytes((uint8_t *)resp, n, ">") == NULL) {
		printf("dns: no '>' prompt (%s)\n", resp);
		at_expect("AT+CIPCLOSE=0", "OK", 3000);
		return -1;
	}
	uint32_t t0 = xTaskGetTickCount();
	modem_uart_write(pkt, qlen);
	n = modem_read_idle((uint8_t *)resp, DNS_RESP_CAP - 1, 3000, 50);
	resp[n] = 0;
	printf("dns: sent %u B query for %s to %s:53 -> %s\n", (unsigned)qlen,
	       s_dns_name, s_dns_server, find_bytes((uint8_t *)resp, n, "OK") ? "OK" : resp);

	/* Poll the A7683E manual RX buffer.  400 B per read: header and "OK" must fit in pkt as well. */
	int rc = -1;
	for (int tries = 0; tries < 40; tries++) {
		modem_uart_write("AT+CIPRXGET=2,0,400\r\n", 21);
		n = modem_read_idle(pkt, DNS_PKT_CAP - 1, 1500, 60);
		pkt[n] = 0;                     /* atoi() below must stop inside the buffer */
		const uint8_t *h = find_bytes(pkt, n, "+CIPRXGET: 2,0,");
		if (h == NULL) {
			vTaskDelay(pdMS_TO_TICKS(250));
			continue;
		}
		h += 15;
		unsigned len = (unsigned)atoi((const char *)h);
		if (len == 0) {
			vTaskDelay(pdMS_TO_TICKS(250));
			continue;
		}
		const uint8_t *nl = find_bytes(h, (size_t)(pkt + n - h), "\n");
		if (nl == NULL) {
			break;
		}
		const uint8_t *data = nl + 1;
		size_t have = (size_t)(pkt + n - data);
		uint32_t rtt = (xTaskGetTickCount() - t0) * portTICK_PERIOD_MS;
		printf("dns: received %u B after %lu ms\n", len, (unsigned long)rtt);
		dns_print_answer(data, have < len ? have : len, id);
		rc = 0;
		break;
	}
	if (rc != 0) {
		printf("dns: no reply within 10 s\n");
	}
	at_expect("AT+CIPCLOSE=0", "OK", 3000);
	return rc;
}

static int modem_dns_run(void)
{
	char *resp = pvPortMalloc(DNS_RESP_CAP);
	uint8_t *pkt = pvPortMalloc(DNS_PKT_CAP);
	int rc = -1;
	if (resp != NULL && pkt != NULL) {
		rc = modem_dns_query(resp, pkt);
	} else {
		printf("dns: out of heap\n");
	}
	if (pkt != NULL) vPortFree(pkt);
	if (resp != NULL) vPortFree(resp);
	return rc;
}

void modem_console_dns_exec(void)
{
	if (!s_dns_pending) {
		return;
	}
	uart_mux_set(UART_MUX_MODEM);
	int rc = modem_dns_run();
	uart_mux_set(UART_MUX_USB);
	printf("modem dns: %s (%s)\n", rc == 0 ? "PASS" : "FAIL",
	       modem_status() ? "modem left on; 'modem off' to power down" : "modem is off");
	s_dns_pending = false;
}

/* ---- 'modem scan': discover operators and measure RSRP/RSRQ/RSSI ---- */

#define SCAN_MAX_OPS 12

typedef enum {
	SCAN_RES_NONE = 0,
	SCAN_RES_OK,
	SCAN_RES_FORBIDDEN,
	SCAN_RES_DENIED,
	SCAN_RES_NOREG,
} scan_res_t;

typedef struct {
	uint8_t stat;
	uint8_t act;
	uint8_t res;        /* scan_res_t */
	uint8_t cereg;
	uint8_t ever_ok;
	int16_t rsrp;
	int16_t rsrq;
	int16_t rssi;
	char    name[20];
	char    plmn[8];
	char    band[8];
} scan_op_t;

static volatile bool     s_scan_pending;
static volatile bool     s_scan_stop;
static bool              s_scan_eu;
static bool              s_scan_watch;
static uint32_t          s_scan_interval_s;

int modem_console_scan_set(bool eu_bands, bool watch, uint32_t interval_s)
{
	if (s_scan_pending) {
		return -1;
	}
	s_scan_eu = eu_bands;
	s_scan_watch = watch;
	s_scan_interval_s = interval_s ? interval_s : 5;
	s_scan_stop = false;
	s_scan_pending = true;
	return 0;
}

void modem_console_scan_stop(void)
{
	s_scan_stop = true;
}

/* Like modem_at(), but only matches line-anchored OK / ERROR / +CME ERROR so
 * operator names in AT+COPS=? cannot false-trigger early completion. */
static int modem_at_strict(const char *cmd, char *resp, size_t resp_cap, uint32_t timeout_ms)
{
	if (uart_mux_get() != UART_MUX_MODEM || resp == NULL || resp_cap == 0) {
		return -1;
	}
	char line[96];
	snprintf(line, sizeof(line), "%s\r\n", cmd);
	modem_uart_write(line, strlen(line));

	memset(resp, 0, resp_cap);
	size_t got = 0;
	uint32_t t0 = xTaskGetTickCount();
	while ((xTaskGetTickCount() - t0) < pdMS_TO_TICKS(timeout_ms)) {
		size_t room = resp_cap - 1 - got;
		if (room == 0) {
			break;
		}
		int n = modem_uart_read((uint8_t *)&resp[got], room, 100);
		if (n > 0) {
			got += (size_t)n;
			resp[got] = 0;
			if (strstr(resp, "\nOK") || strstr(resp, "\rOK") ||
			    strstr(resp, "\nERROR") || strstr(resp, "\rERROR") ||
			    strstr(resp, "+CME ERROR")) {
				vTaskDelay(pdMS_TO_TICKS(50));
				while (got + 1 < resp_cap &&
				       (n = modem_uart_read((uint8_t *)&resp[got], resp_cap - 1 - got, 20)) > 0) {
					got += (size_t)n;
					resp[got] = 0;
				}
				return (int)got;
			}
		}
	}
	return (got > 0) ? (int)got : -1;
}

static const char *parse_quoted(const char *p, char *dst, size_t cap)
{
	while (*p && *p != '"' && *p != ')') p++;
	if (*p != '"') {
		if (cap) dst[0] = 0;
		return NULL;
	}
	p++;
	size_t n = 0;
	while (*p && *p != '"') {
		if (n + 1 < cap) {
			dst[n++] = *p;
		}
		p++;
	}
	if (cap) dst[n] = 0;
	return (*p == '"') ? p + 1 : NULL;
}

/* Parse "+COPS: (stat,"long","short","numeric",act),...,,(modes),(fmts)" */
static int parse_cops_list(const char *resp, scan_op_t *ops, int max_ops)
{
	const char *p = strstr(resp, "+COPS:");
	if (!p) {
		return 0;
	}
	p += 6;
	int count = 0;
	while (*p && *p != '\r' && *p != '\n' && count < max_ops) {
		if (p[0] == ',' && p[1] == ',') {
			break;                  /* end of operator list */
		}
		if (*p != '(') {
			p++;
			continue;
		}
		p++;
		uint8_t stat = (uint8_t)atoi(p);
		while (*p && *p != ',' && *p != ')') p++;
		if (*p != ',') continue;
		p++;

		char lname[20], sname[20], plmn[8];
		p = parse_quoted(p, lname, sizeof(lname));
		if (!p) break;
		while (*p && *p != ',' && *p != ')') p++;
		if (*p != ',') continue;
		p++;

		p = parse_quoted(p, sname, sizeof(sname));
		if (!p) break;
		while (*p && *p != ',' && *p != ')') p++;
		if (*p != ',') continue;
		p++;

		p = parse_quoted(p, plmn, sizeof(plmn));
		if (!p) break;
		while (*p && *p != ',' && *p != ')') p++;
		uint8_t act = 7;
		if (*p == ',') {
			p++;
			act = (uint8_t)atoi(p);
		}
		while (*p && *p != ')') p++;
		if (*p == ')') p++;

		if (plmn[0] < '0' || plmn[0] > '9') {
			continue;
		}

		/* Deduplicate by (plmn, act). */
		int dup = -1;
		for (int i = 0; i < count; i++) {
			if (strcmp(ops[i].plmn, plmn) == 0 && ops[i].act == act) {
				dup = i;
				break;
			}
		}
		if (dup >= 0) {
			if (stat == 2) ops[dup].stat = 2;
			continue;
		}

		scan_op_t *o = &ops[count++];
		memset(o, 0, sizeof(*o));
		o->stat = stat;
		o->act = act;
		strncpy(o->plmn, plmn, sizeof(o->plmn) - 1);
		const char *disp = lname[0] ? lname : (sname[0] ? sname : plmn);
		strncpy(o->name, disp, sizeof(o->name) - 1);
	}

	/* Put the currently registered operator (stat==2) first so it reports quickly. */
	for (int i = 1; i < count; i++) {
		if (ops[i].stat == 2) {
			scan_op_t tmp = ops[0];
			ops[0] = ops[i];
			ops[i] = tmp;
			break;
		}
	}
	return count;
}

static int parse_cereg_stat(const char *resp)
{
	const char *p = strstr(resp, "+CEREG:");
	if (!p) return -1;
	const char *c = strchr(p, ',');
	if (!c) return -1;
	return atoi(c + 1);
}

/* Parse "+CPSI: LTE CAT-M1,Online,240-07,TAC,CID,PCI,EUTRAN-BAND20,EARFCN,DL,UL,RSRQ,RSRP,RSSI,RSSNR"
 * Note SIM7080G field order verified against AT+CENG?: RSRQ is field 10, RSRP is 11, RSSI is 12. */
static bool parse_cpsi(const char *resp, const char *expect_plmn, scan_op_t *op)
{
	const char *p = strstr(resp, "+CPSI:");
	if (!p) return false;
	p += 6;
	while (*p == ' ') p++;

	char line[160];
	size_t len = 0;
	while (p[len] && p[len] != '\r' && p[len] != '\n' && len + 1 < sizeof(line)) {
		line[len] = p[len];
		len++;
	}
	line[len] = 0;

	char *f[16];
	int nf = 0;
	char *s = line;
	while (nf < 16) {
		f[nf++] = s;
		char *comma = strchr(s, ',');
		if (!comma) break;
		*comma = 0;
		s = comma + 1;
	}
	if (nf < 13) return false;
	if (strstr(f[0], "NO SERVICE") != NULL) return false;
	if (strstr(f[1], "Online") == NULL) return false;

	if (expect_plmn && expect_plmn[0]) {
		char got_plmn[8];
		size_t k = 0;
		for (const char *q = f[2]; *q && k + 1 < sizeof(got_plmn); q++) {
			if (*q != '-') got_plmn[k++] = *q;
		}
		got_plmn[k] = 0;
		if (strcmp(got_plmn, expect_plmn) != 0) {
			return false;
		}
	}

	if (strncmp(f[6], "EUTRAN-BAND", 11) == 0) {
		snprintf(op->band, sizeof(op->band), "B%s", f[6] + 11);
	} else {
		strncpy(op->band, f[6], sizeof(op->band) - 1);
		op->band[sizeof(op->band) - 1] = 0;
	}
	int rsrq = atoi(f[10]);
	int rsrp = atoi(f[11]);
	int rssi = atoi(f[12]);
	/* A76XX V1.12 reports positive raw LTE indices (RSRP=val-140, RSRQ=(val-40)/2,
	 * RSSI=val-110; 255 = unknown), whereas some builds report negative dBm directly. */
	if (rsrp > 0) {
		if (rsrp >= 255) return false;
		rsrp -= 140;
		rsrq = (rsrq < 255) ? ((rsrq - 40) / 2) : -20;
		rssi = (rssi < 255) ? (rssi - 110) : -110;
	} else if (rsrp < -140) {
		/* tenths-of-dBm build */
		rsrp /= 10; rsrq /= 10; rssi /= 10;
	}
	op->rsrq = (int16_t)rsrq;
	op->rsrp = (int16_t)rsrp;
	op->rssi = (int16_t)rssi;
	if (op->rsrp <= -140 || op->rsrp >= 0) {
		return false;
	}
	return true;
}

static const char *act_str(uint8_t act)
{
	if (act == 9) return "NB-IoT";
	return "LTE";
}

/* Acquire UART0 for the modem, probe one operator, release UART0 back to USB. */
static void scan_probe_one(scan_op_t *op)
{
	op->res = SCAN_RES_NOREG;
	op->cereg = 0;
	op->band[0] = 0;

	if (op->stat == 3) {
		op->res = SCAN_RES_FORBIDDEN;
		return;
	}

	if (uart_mux_set(UART_MUX_MODEM) != 0) {
		return;
	}
	if (modem_sync(3) != 0) {
		uart_mux_set(UART_MUX_USB);
		return;
	}

	char cmd[48];
	char resp[256];

	/* Fast path: if already registered and camped on this PLMN, just read CPSI. */
	if (modem_at("AT+CEREG?", resp, sizeof(resp), 2000) > 0) {
		int st = parse_cereg_stat(resp);
		if ((st == 1 || st == 5) &&
		    modem_at("AT+CPSI?", resp, sizeof(resp), 2000) > 0 &&
		    parse_cpsi(resp, op->plmn, op)) {
			op->cereg = (uint8_t)st;
			op->res = SCAN_RES_OK;
			uart_mux_set(UART_MUX_USB);
			return;
		}
	}

	snprintf(cmd, sizeof(cmd), "AT+COPS=1,2,\"%s\",%u", op->plmn, (unsigned)op->act);
	int n = modem_at_strict(cmd, resp, sizeof(resp), 25000);
	bool cops_ok = (n > 0) && (strstr(resp, "\nOK") || strstr(resp, "\rOK")) &&
	               !strstr(resp, "ERROR");

	if (cops_ok) {
		for (int i = 0; i < 8 && !s_scan_stop; i++) {
			int st = -1;
			if (modem_at("AT+CEREG?", resp, sizeof(resp), 2000) > 0) {
				st = parse_cereg_stat(resp);
				if (st >= 0) op->cereg = (uint8_t)st;
			}
			if (st == 3) {
				op->res = SCAN_RES_DENIED;
				break;
			}
			if ((st == 1 || st == 5) &&
			    modem_at("AT+CPSI?", resp, sizeof(resp), 2000) > 0 &&
			    parse_cpsi(resp, op->plmn, op)) {
				op->res = SCAN_RES_OK;
				break;
			}
			vTaskDelay(pdMS_TO_TICKS(1000));
		}
	} else {
		if (modem_at("AT+CEREG?", resp, sizeof(resp), 2000) > 0) {
			int st = parse_cereg_stat(resp);
			if (st >= 0) op->cereg = (uint8_t)st;
			if (st == 3) op->res = SCAN_RES_DENIED;
		}
	}

	uart_mux_set(UART_MUX_USB);
}

static void scan_print_op(int idx, int total, const scan_op_t *op)
{
	if (op->res == SCAN_RES_OK) {
		printf("scan: [%d/%d] %s (%s, %s): RSRP %d dBm, RSRQ %d dB, RSSI %d dBm (%s)\n",
		       idx + 1, total, op->name, op->plmn, act_str(op->act),
		       (int)op->rsrp, (int)op->rsrq, (int)op->rssi, op->band);
	} else if (op->res == SCAN_RES_FORBIDDEN) {
		printf("scan: [%d/%d] %s (%s, %s): forbidden\n",
		       idx + 1, total, op->name, op->plmn, act_str(op->act));
	} else if (op->res == SCAN_RES_DENIED) {
		printf("scan: [%d/%d] %s (%s, %s): denied\n",
		       idx + 1, total, op->name, op->plmn, act_str(op->act));
	} else {
		printf("scan: [%d/%d] %s (%s, %s): no-reg (cereg=%u)\n",
		       idx + 1, total, op->name, op->plmn, act_str(op->act),
		       (unsigned)op->cereg);
	}
}

/* Print compact summary in small chunks to stay under vprintf's 160 B line buffer. */
static void scan_print_summary(const scan_op_t *ops, int n_ops, int round)
{
	if (round > 0) {
		printf("scan #%d: ", round);
	} else {
		printf("scan summary: ");
	}
	for (int i = 0; i < n_ops; i++) {
		const scan_op_t *o = &ops[i];
		const char *sep = (i == 0) ? "" : "; ";
		if (o->res == SCAN_RES_OK) {
			printf("%s%s %d dBm (%s)", sep, o->name, (int)o->rsrp, o->band);
		} else if (o->res == SCAN_RES_FORBIDDEN) {
			printf("%s%s forbidden", sep, o->name);
		} else if (o->res == SCAN_RES_DENIED) {
			printf("%s%s denied", sep, o->name);
		} else {
			printf("%s%s no-reg", sep, o->name);
		}
	}
	printf("\n");
}

static void modem_scan_run(void)
{
	scan_op_t *ops = pvPortMalloc(SCAN_MAX_OPS * sizeof(scan_op_t));
	char *cops_buf = pvPortMalloc(1024);
	if (!ops || !cops_buf) {
		if (ops) vPortFree(ops);
		if (cops_buf) vPortFree(cops_buf);
		printf("scan: out of heap\n");
		return;
	}

	(void)s_scan_eu;   /* A7683E scans its EMEA bands natively; flag kept for CLI compatibility */
	printf("scan: starting (all EMEA bands%s)...\n",
	       s_scan_watch ? ", watch" : "");

	if (uart_mux_set(UART_MUX_MODEM) != 0) {
		printf("scan: UART mux failed\n");
		goto out_free;
	}
	if (modem_power_on() != 0) {
		uart_mux_set(UART_MUX_USB);
		printf("scan: modem did not power up\n");
		goto out_free;
	}
	if (modem_sync(25) != 0) {
		modem_power_off();
		uart_mux_set(UART_MUX_USB);
		printf("scan: modem did not respond (powered off)\n");
		goto out_free;
	}

	char resp[256];
	modem_at("ATE0", resp, sizeof(resp), 1000);
	if (modem_wait_sim() != 0) {
		uart_mux_set(UART_MUX_USB);
		printf("scan: SIM not ready (modem left on; 'modem off' to power down)\n");
		goto out_free;
	}
	modem_at("AT+CNMP=38", resp, sizeof(resp), 2000);   /* LTE Cat-1 only */

	/* Discover visible operators (can take ~20–45 s). */
	int got = modem_at_strict("AT+COPS=?", cops_buf, 1024, 90000);
	uart_mux_set(UART_MUX_USB);

	if (got <= 0 || !strstr(cops_buf, "+COPS:")) {
		printf("scan: AT+COPS=? failed or timed out\n");
		goto out_restore;
	}

	int n_ops = parse_cops_list(cops_buf, ops, SCAN_MAX_OPS);
	vPortFree(cops_buf);
	cops_buf = NULL;

	if (n_ops == 0) {
		printf("scan: no operators found\n");
		goto out_restore;
	}

	printf("scan: found %d operator%s, measuring...\n", n_ops, n_ops == 1 ? "" : "s");
	int ok_count = 0;
	for (int i = 0; i < n_ops && !s_scan_stop; i++) {
		scan_probe_one(&ops[i]);
		scan_print_op(i, n_ops, &ops[i]);
		if (ops[i].res == SCAN_RES_OK) {
			ops[i].ever_ok = 1;
			ok_count++;
		}
	}
	if (!s_scan_stop) {
		scan_print_summary(ops, n_ops, s_scan_watch ? 1 : 0);
	}

	/* Watch mode: re-measure operators that connected on round 1 (or all
	 * non-forbidden if none registered) every interval_s until 'modem scan stop'. */
	int round = 1;
	while (s_scan_watch && !s_scan_stop) {
		if (round == 1) {
			printf("scan: watch active (every %lu s) — type 'modem scan stop' to end\n",
			       (unsigned long)s_scan_interval_s);
		}
		for (uint32_t ms = 0; ms < s_scan_interval_s * 1000u && !s_scan_stop; ms += 200) {
			vTaskDelay(pdMS_TO_TICKS(200));
		}
		if (s_scan_stop) break;

		round++;
		int probed = 0;
		for (int i = 0; i < n_ops && !s_scan_stop; i++) {
			if (ok_count > 0 && !ops[i].ever_ok) {
				continue;       /* skip denied/forbidden on fast watch rounds */
			}
			if (ops[i].stat == 3) {
				continue;
			}
			scan_probe_one(&ops[i]);
			if (ops[i].res == SCAN_RES_OK) {
				ops[i].ever_ok = 1;
			}
			probed++;
		}
		if (s_scan_stop) break;
		if (probed == 0) {
			ok_count = 0;
			continue;
		}
		scan_print_summary(ops, n_ops, round);
	}

out_restore:
	if (uart_mux_set(UART_MUX_MODEM) == 0 && modem_sync(3) == 0) {
		/* Return to automatic operator selection so normal attach works. */
		modem_at_strict("AT+COPS=0", resp, sizeof(resp), 15000);
	}
	uart_mux_set(UART_MUX_USB);
	printf("scan: %s (auto selection restored; modem left on, 'modem off' to power down)\n",
	       s_scan_stop ? "stopped" : "done");

out_free:
	if (cops_buf) vPortFree(cops_buf);
	if (ops) vPortFree(ops);
}

void modem_console_scan_exec(void)
{
	if (!s_scan_pending) {
		return;
	}
	modem_scan_run();
	s_scan_pending = false;
	s_scan_stop = false;
}
