#include "console.h"
#include "uart_mux.h"
#include "app_events.h"
#include "app_state.h"
#include "config.h"
#include "radio_srr.h"
#include "buzzer.h"
#include "accel.h"
#include "hall.h"
#include "battery.h"
#include "modem.h"
#include "power.h"
#include "punch_store.h"
#if OROC_BLE
#include "ble_term.h"
#endif

#include <FreeRTOS.h>
#include <task.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>

static void post_cmd(app_cmd_t cmd, uint32_t arg)
{
	app_event_t ev = { .type = APP_EVT_CONSOLE_CMD };
	ev.u.console.cmd = cmd;
	ev.u.console.arg = arg;
	app_post_event(&ev);
}

/*
 * Help table: one row per command. `help` lists name + summary, `help <cmd>`
 * (or `<cmd> -h`) prints the full usage text.
 */
typedef struct {
	const char *name;
	const char *summary;
	const char *detail;
} help_entry_t;

static const help_entry_t s_help[] = {
	{ "help", "this list; help <cmd> or <cmd> -h for details",
	  "help            list all commands\n"
	  "help <cmd>      usage + explanation of one command\n"
	  "<cmd> -h        same thing\n" },
	{ "info", "firmware mode, channel, config and battery in one go",
	  "info            mode (IDLE/RX/MODEM), SRR channel, ACK flag,\n"
	  "                then the saved config and the battery readout\n" },
	{ "selftest", "exercise every peripheral once (I2C acc, hall, ADC, buzzer, radio)",
	  "selftest        runs in the app task; prints PASS/FAIL per item and\n"
	  "                chirps the buzzer. Ends with the boot or error pattern.\n" },
	{ "vbat", "battery voltage from the ADC divider",
	  "vbat            VBAT (TP1) in mV, VBUS present?\n"
	  "vbat raw        ADC sweep: raw counts for all 16 ADC channels (calibration)\n" },
	{ "pins", "live level of the digital inputs",
	  "pins            hall (1 = magnet), modem STATUS, VBUS detect\n" },
	{ "beep", "drive the buzzer",
	  "beep            2700 Hz for 100 ms\n"
	  "beep <hz> [ms]  single tone (e.g. beep 3200 200), 500 ms at most\n"
	  "beep sweep      1.5-4 kHz sweep in 100 Hz steps to find the resonance\n" },
	{ "acc", "LIS2DH12 accelerometer: read, watch, set shake threshold",
	  "acc             one XYZ sample in mg + INT1 count + chip-ok flag\n"
	  "                (flat on the table: z ~ +-1000, x,y ~ 0)\n"
	  "acc watch [s]   stream XYZ at 5 Hz for s seconds (default 10);\n"
	  "                any key stops it. Tilt/shake the board and watch\n"
	  "                the axes and the INT1 counter.\n"
	  "acc thr <mg> <n> <s>\n"
	  "                shake detector: wake-up threshold in mg (default 250),\n"
	  "                n = INT1 events (3) within s seconds (2) -> 'shake'\n"
	  "                event -> RX on. Stored with cfg save.\n" },
	{ "hall", "DRV5032 magnet switch: read or watch",
	  "hall            current level (MAGNET/open)\n"
	  "hall watch [s]  print every transition with a ms timestamp for s\n"
	  "                seconds (default 20); any key stops it.\n"
	  "Gestures (handled by the app task, see also 'help gestures'):\n"
	  "  short (< 1.5 s)  status: battery line + one 2200 Hz chirp\n"
	  "  hold  (>= 1.5 s) toggle RX: rising 3-tone = RX on, falling = off\n" },
	{ "gestures", "what magnet / shake do",
	  "magnet short (<1.5 s)   print status, 1 chirp (2200 Hz)\n"
	  "magnet hold  (>=1.5 s)  toggle RX mode; RX on = 1800/2400/3000 Hz\n"
	  "                        rising, RX off = 3000/1800 Hz falling\n"
	  "shake (acc thr)         enter RX mode for cfg rx_hours\n"
	  "punch received          2700+3200 Hz; ACK sent = 3000 Hz blip\n"
	  "boot                    2000+2700 Hz; error = 2x 800 Hz\n" },
	{ "rx", "SRR receiver (station <-> unit radio) control and stats",
	  "rx on [hours]   start listening on the current channel (default\n"
	  "                cfg rx_hours), ACK per cfg; RX mode auto-expires\n"
	  "rx off          stop, back to IDLE\n"
	  "rx stat         frames/ACKs/CRC errors, last RSSI, time remaining\n"
	  "rx raw on|off   also hex-dump every received frame\n" },
	{ "chan", "SRR channel", "chan red|blue   select the SRR channel (saved with cfg save)\n" },
	{ "ack", "answer punches with an ACK frame", "ack on|off      (saved with cfg save)\n" },
	{ "txtest", "transmit a test frame every 2 seconds", "txtest on|off   for range / spectrum checks\n" },
	{ "power", "force a power mode",
	  "power idle      stop radio, allow standby\n"
	  "power rx        same as rx on\n"
	  "power modem     same as modem test\n"
	  "power standby on|off\n"
	  "                debug: force the TI power policy (standby) on/off\n"
	  "                until the next mode change\n" },
	{ "sleep", "go to IDLE standby now", "sleep           wake sources: shake, magnet, VBUS, console RX\n" },
	{ "modem", "A7683E LTE Cat-1 modem",
	  "modem on|off        supply switch + PWRKEY/STATUS (a plain MCU reset runs\n"
	  "                    PWRKEY shutdown; flashing cuts VBAT_MODEM — run 'modem off'\n"
	  "                    before flashing)\n"
	  "modem at <cmd>      one AT command, prints the reply (e.g.\n"
	  "                    AT+CSQ, AT+CEREG?, AT+COPS?, AT+CPSI?)\n"
	  "modem test          full attach script: CPIN, LTE only, APN,\n"
	  "                    wait CEREG 1/5, activate PDP (~45 s cold)\n"
	  "modem dns [name] [server]\n"
	  "                    UDP round trip: DNS A query (default\n"
	  "                    example.com via 8.8.8.8), prints answer + RTT;\n"
	  "                    reuses an active PDP, leaves the modem on\n"
	  "                    (off again if it never answered AT)\n"
	  "modem scan [eu] [watch [s]]\n"
	  "                    scan visible LTE operators (AT+COPS=?), register\n"
	  "                    on each and read RSRP/RSRQ/RSSI via AT+CPSI?,\n"
	  "                    then restore AT+COPS=0. 'eu' is accepted for v2\n"
	  "                    scripts and changes nothing on the A7683E.\n"
	  "                    'watch [s]' repeats (default 5 s gap) until\n"
	  "                    'modem scan stop'. RSRP: -80 great, -100 ok, -115 weak.\n"
	  "modem send          attach + UDP JSON of the latest punch to\n"
	  "                    cfg host:port, then power off\n"
	  "UART0 is shared: the console is muted while the modem talks.\n" },
	{ "mem", "FreeRTOS heap and per-task stack headroom",
	  "mem             heap free / minimum ever free, and for every task the\n"
	  "                unused stack (high-water mark). Watch these after a\n"
	  "                BLE connection + modem session before shrinking anything.\n" },
	{ "ble", "Bluetooth LE terminal (this console over the air)",
	  "ble             state: advertising / connected / off, address\n"
	  "ble on|off      allow advertising (default on; off also disconnects)\n"
	  "Advertises as 'oroc' with TI's Data Stream service\n"
	  "(F000C0C0-0451-4000-B000-000000000000). Phone: nRF Connect or\n"
	  "'Serial Bluetooth Terminal' (custom profile, Data In write / Data\n"
	  "Out notify, newline terminated). Lines you send run as console\n"
	  "commands; all console output is notified back.\n"
	  "BLE and SRR RX share the radio: 'rx on' (or a magnet hold) stops\n"
	  "BLE and drops the link; 'rx off' brings it back.\n" },
	{ "punches", "list stored punches", "punches         index, link id, CN, card, time, RSSI, channel\n" },
	{ "cfg", "persistent settings (NVS; lost on every flash!)",
	  "cfg show        print all\n"
	  "cfg set <k> <v> keys: rx_hours channel(red|blue) ack(0|1)\n"
	  "                beep(0|1) boot_rx(0|1) apn host port\n"
	  "cfg save        write to NVS (needed after set, acc thr, chan, ack)\n"
	  "cfg reset       defaults in RAM (not saved)\n" },
};

static void cmd_help(const char *topic)
{
	if (topic) {
		for (size_t i = 0; i < sizeof(s_help) / sizeof(s_help[0]); i++) {
			if (!strcmp(s_help[i].name, topic)) {
				printf("%s", s_help[i].detail);
				return;
			}
		}
		printf("no help for '%s'\n", topic);
		return;
	}
	printf("commands (help <cmd> for details):\n");
	for (size_t i = 0; i < sizeof(s_help) / sizeof(s_help[0]); i++) {
		printf("  %-9s %s\n", s_help[i].name, s_help[i].summary);
	}
}

/* Blocks the console task; returns true if a key was pressed. */
static bool console_key_pressed(uint32_t wait_ms)
{
	uint8_t c;
	if (console_read(&c, 1, wait_ms) <= 0) {
		return false;
	}
	return c != '\r' && c != '\n';   /* the line ending that started us */
}

static void cmd_acc_watch(uint32_t secs)
{
	uint32_t last_ints = accel_int_count();
	printf("acc watch %lu s (any key stops)\n", (unsigned long)secs);
	for (uint32_t i = 0; i < secs * 5u; i++) {
		int16_t x, y, z;
		if (accel_read_xyz(&x, &y, &z) == 0) {
			uint32_t ints = accel_int_count();
			printf("%6ld ms  x=%5d y=%5d z=%5d mg  int1=%lu%s\n",
			       (long)(i * 200), x, y, z, (unsigned long)ints,
			       ints != last_ints ? "  <- INT1" : "");
			last_ints = ints;
		} else {
			printf("acc read failed\n");
		}
		if (console_key_pressed(200)) {
			break;
		}
	}
}

static void cmd_hall_watch(uint32_t secs)
{
	bool last = hall_active();
	uint32_t t0 = xTaskGetTickCount() * portTICK_PERIOD_MS;
	printf("hall watch %lu s (any key stops), now=%s\n",
	       (unsigned long)secs, last ? "MAGNET" : "open");
	for (;;) {
		uint32_t now = xTaskGetTickCount() * portTICK_PERIOD_MS;
		if (now - t0 >= secs * 1000u) {
			break;
		}
		bool cur = hall_active();
		if (cur != last) {
			printf("%6lu ms  %s\n", (unsigned long)(now - t0), cur ? "MAGNET" : "open");
			last = cur;
		}
		if (console_key_pressed(20)) {
			break;
		}
	}
}

static void handle_line(char *line)
{
	
	/* "<cmd> -h" / "<cmd> --help" / "<cmd> help" -> detailed help */
	{
		char *sp = strpbrk(line, " \t");
		if (sp) {
			char *a = sp;
			while (*a == ' ' || *a == '\t') a++;
			if (!strcmp(a, "-h") || !strcmp(a, "--help") || !strcmp(a, "help")) {
				*sp = 0;
				cmd_help(line);
				return;
			}
		}
	}

	char *tok = strtok(line, " \t");
	if (!tok) return;

	if (!strcmp(tok, "help") || !strcmp(tok, "?")) {
		cmd_help(strtok(NULL, " \t"));
	} else if (!strcmp(tok, "info")) {
		printf("oroc_v3 fw  mode=%s ch=%s ack=%d\n",
		       power_mode() == POWER_RX ? "RX" : (power_mode() == POWER_MODEM ? "MODEM" : "IDLE"),
		       radio_srr_channel() ? "BLUE" : "RED",
		       (int)radio_srr_ack());
		config_print();
		battery_print();
	} else if (!strcmp(tok, "selftest")) {
		post_cmd(APP_CMD_SELFTEST, 0);
	} else if (!strcmp(tok, "vbat")) {
		char *a = strtok(NULL, " ");
		if (a && !strcmp(a, "raw")) {
			battery_adc_sweep();
		} else {
			battery_print();
		}
	} else if (!strcmp(tok, "pins")) {
		printf("hall=%d status=%d vbus=%d\n",
		       (int)hall_active(), (int)modem_status(),
		       (int)battery_vbus_present());
	} else if (!strcmp(tok, "beep")) {
		char *a1 = strtok(NULL, " \t");
		if (a1 && !strcmp(a1, "sweep")) {
			buzzer_sweep(1500, 4000, 100, 80);
		} else {
			uint16_t hz = a1 ? (uint16_t)atoi(a1) : 2700;
			char *a2 = strtok(NULL, " \t");
			uint16_t ms = a2 ? (uint16_t)atoi(a2) : 100;
			buzzer_tone(hz, ms);
		}
	} else if (!strcmp(tok, "acc")) {
		char *a1 = strtok(NULL, " \t");
		if (a1 && !strcmp(a1, "thr")) {
			uint16_t mg = (uint16_t)atoi(strtok(NULL, " \t") ?: "250");
			uint8_t n = (uint8_t)atoi(strtok(NULL, " \t") ?: "3");
			uint8_t s = (uint8_t)atoi(strtok(NULL, " \t") ?: "2");
			accel_set_shake(mg, n, s);
			config_mut()->shake_threshold_mg = mg;
			config_mut()->shake_count = n;
			config_mut()->shake_window_s = s;
			printf("acc thr=%u n=%u win=%u\n", mg, n, s);
		} else if (a1 && !strcmp(a1, "watch")) {
			char *s = strtok(NULL, " \t");
			cmd_acc_watch(s ? (uint32_t)atoi(s) : 10u);
		} else {
			int16_t x, y, z;
			if (accel_read_xyz(&x, &y, &z) == 0) {
				printf("acc xyz=%d,%d,%d mg ints=%lu ok=%d\n",
				       x, y, z, (unsigned long)accel_int_count(), (int)accel_ok());
			} else {
				printf("acc read failed ok=%d\n", (int)accel_ok());
			}
		}
	} else if (!strcmp(tok, "hall")) {
		char *a1 = strtok(NULL, " \t");
		if (a1 && !strcmp(a1, "watch")) {
			char *s = strtok(NULL, " \t");
			cmd_hall_watch(s ? (uint32_t)atoi(s) : 20u);
		} else {
			printf("hall=%s\n", hall_active() ? "MAGNET" : "open");
		}
	} else if (!strcmp(tok, "rx")) {
		char *a1 = strtok(NULL, " \t");
		if (!a1 || !strcmp(a1, "stat")) {
			radio_srr_print_stats();
			printf("want=%d rem=%lu s\n", (int)radio_srr_running(),
			       (unsigned long)power_rx_remaining_s());
		} else if (!strcmp(a1, "on")) {
			char *h = strtok(NULL, " \t");
			post_cmd(APP_CMD_RX_ON, h ? (uint32_t)atoi(h) : 0);
		} else if (!strcmp(a1, "off")) {
			post_cmd(APP_CMD_RX_OFF, 0);
		} else if (!strcmp(a1, "raw")) {
			char *a2 = strtok(NULL, " \t");
			bool on = a2 && !strcmp(a2, "on");
			radio_srr_set_raw_dump(on);
			printf("rx raw=%d\n", (int)on);
		}
	} else if (!strcmp(tok, "chan")) {
		char *a1 = strtok(NULL, " \t");
		if (a1 && !strcmp(a1, "red")) {
			radio_srr_set_channel(0);
			config_mut()->channel = 0;
		} else if (a1 && !strcmp(a1, "blue")) {
			radio_srr_set_channel(1);
			config_mut()->channel = 1;
		}
		printf("chan=%s\n", radio_srr_channel() ? "BLUE" : "RED");
	} else if (!strcmp(tok, "ack")) {
		char *a1 = strtok(NULL, " \t");
		bool on = a1 && !strcmp(a1, "on");
		radio_srr_set_ack(on);
		config_mut()->ack_enable = on;
		printf("ack=%d\n", (int)on);
	} else if (!strcmp(tok, "txtest")) {
		char *a1 = strtok(NULL, " \t");
		bool on = a1 && !strcmp(a1, "on");
#if OROC_BLE
		/* SRR TX and the BLE controller cannot share the RCL. */
		ble_term_set_enabled(!on);
		for (int i = 0; on && i < 200 && ble_term_radio_busy(); i++) {
			vTaskDelay(pdMS_TO_TICKS(10));
		}
#endif
		radio_srr_set_tx_test(on);
		printf("txtest=%d\n", (int)on);
	} else if (!strcmp(tok, "power")) {
		char *a1 = strtok(NULL, " \t");
		if (a1 && !strcmp(a1, "idle")) post_cmd(APP_CMD_POWER_IDLE, 0);
		else if (a1 && !strcmp(a1, "rx")) post_cmd(APP_CMD_POWER_RX, 0);
		else if (a1 && !strcmp(a1, "modem")) post_cmd(APP_CMD_MODEM_TEST, 0);
		else if (a1 && !strcmp(a1, "standby")) {
			char *a2 = strtok(NULL, " \t");
			if (a2 && (!strcmp(a2, "on") || !strcmp(a2, "off"))) {
				power_allow_standby(!strcmp(a2, "on"));
			}
			printf("standby %s (debug override; mode changes reset it)\n",
			       power_standby_allowed() ? "allowed" : "blocked");
		}
		else printf("power idle|rx|modem\n");
	} else if (!strcmp(tok, "sleep")) {
		printf("sleep: entering IDLE standby (shake/hall/vbus wake)\n");
		post_cmd(APP_CMD_POWER_IDLE, 0);
		power_allow_standby(true);
	} else if (!strcmp(tok, "modem")) {
		char *a1 = strtok(NULL, " \t");
		if (!a1) { printf("modem on|off|test|send|at <cmd>|dns [name] [server]|scan [eu] [watch [s]]|scan stop\n"); return; }
		/* All modem/UART-mux work runs in the app task: UART0 is shared with
		 * this console and must only be re-muxed by one task. */
		if (!strcmp(a1, "on")) {
			post_cmd(APP_CMD_MODEM_ON, 0);
		} else if (!strcmp(a1, "off")) {
			post_cmd(APP_CMD_MODEM_OFF, 0);
		} else if (!strcmp(a1, "test")) {
			post_cmd(APP_CMD_MODEM_TEST, 0);
		} else if (!strcmp(a1, "send")) {
			post_cmd(APP_CMD_MODEM_SEND, 0);
		} else if (!strcmp(a1, "at")) {
			char *rest = strtok(NULL, "");
			while (rest && (*rest == ' ' || *rest == '\t')) rest++;
			if (!rest || !*rest) { printf("modem at <cmd>\n"); return; }
			if (modem_console_at_set(rest) != 0) {
				printf("modem at: busy\n");
				return;
			}
			post_cmd(APP_CMD_MODEM_AT, 0);
		} else if (!strcmp(a1, "dns")) {
			char *name = strtok(NULL, " \t");
			char *server = strtok(NULL, " \t");
			if (modem_console_dns_set(name, server) != 0) {
				printf("modem dns: busy\n");
				return;
			}
			post_cmd(APP_CMD_MODEM_DNS, 0);
		} else if (!strcmp(a1, "scan")) {
			bool eu = false, watch = false;
			uint32_t interval_s = 5;
			char *arg;
			while ((arg = strtok(NULL, " \t")) != NULL) {
				if (!strcmp(arg, "stop")) {
					modem_console_scan_stop();
					printf("scan: stop requested\n");
					return;
				} else if (!strcmp(arg, "eu")) {
					eu = true;
				} else if (!strcmp(arg, "watch")) {
					watch = true;
				} else if (arg[0] >= '0' && arg[0] <= '9') {
					interval_s = (uint32_t)atoi(arg);
					watch = true;
				} else {
					printf("modem scan [eu] [watch [sec]] | modem scan stop\n");
					return;
				}
			}
			if (modem_console_scan_set(eu, watch, interval_s) != 0) {
				printf("scan: already running ('modem scan stop' to cancel)\n");
				return;
			}
			post_cmd(APP_CMD_MODEM_SCAN, 0);
		} else {
			printf("modem on|off|test|send|at <cmd>|dns [name] [server]|scan [eu] [watch [s]]\n");
		}
	} else if (!strcmp(tok, "mem")) {
		extern volatile uint32_t g_malloc_failures;
		printf("heap: %u free, %u min free (of %u), %u failed allocs\n",
		       (unsigned)xPortGetFreeHeapSize(),
		       (unsigned)xPortGetMinimumEverFreeHeapSize(),
		       (unsigned)configTOTAL_HEAP_SIZE, (unsigned)g_malloc_failures);
		UBaseType_t n = uxTaskGetNumberOfTasks();
		TaskStatus_t *st = pvPortMalloc(n * sizeof(TaskStatus_t));
		if (st) {
			n = uxTaskGetSystemState(st, n, NULL);
			for (UBaseType_t i = 0; i < n; i++) {
				printf("  %-12s prio %u  stack headroom %u B\n",
				       st[i].pcTaskName, (unsigned)st[i].uxCurrentPriority,
				       (unsigned)st[i].usStackHighWaterMark * sizeof(StackType_t));
			}
			vPortFree(st);
		}
	} else if (!strcmp(tok, "ble")) {
		char *a = strtok(NULL, " \t");
#if OROC_BLE
		if (a && !strcmp(a, "on")) {
			if (power_mode() == POWER_RX) {
				printf("ble: SRR RX is running — 'rx off' first\n");
			} else {
				ble_term_set_enabled(true);
			}
		} else if (a && !strcmp(a, "off")) {
			ble_term_set_enabled(false);
		}
		ble_term_print_status();
#else
		(void)a;
		printf("ble: not built in (OROC_BLE=0)\n");
#endif
	} else if (!strcmp(tok, "punches")) {
		size_t n = punch_store_count();
		printf("punches: %u\n", (unsigned)n);
		for (size_t i = 0; i < n; i++) {
			const punch_rec_t *p = punch_store_get(i);
			if (!p) continue;
			printf("  [%u] kind=%u link=%lu cn=%u card=%lu t=%02u:%02u:%02u rssi=%d ch=%s\n",
			       (unsigned)i, (unsigned)p->frame.kind,
			       (unsigned long)p->frame.link_id,
			       (unsigned)p->frame.cn,
			       (unsigned long)p->frame.card,
			       (unsigned)(p->frame.time_s / 3600u),
			       (unsigned)((p->frame.time_s % 3600u) / 60u),
			       (unsigned)(p->frame.time_s % 60u),
			       (int)p->rssi,
			       p->channel ? "BLUE" : "RED");
		}
	} else if (!strcmp(tok, "cfg")) {
		char *a1 = strtok(NULL, " \t");
		if (!a1 || !strcmp(a1, "show")) {
			config_print();
		} else if (!strcmp(a1, "save")) {
			printf("cfg save %s\n", config_save() == 0 ? "ok" : "fail");
		} else if (!strcmp(a1, "reset")) {
			config_reset_defaults();
			config_print();
		} else if (!strcmp(a1, "set")) {
			char *k = strtok(NULL, " \t");
			char *v = strtok(NULL, " \t");
			if (!k || !v) { printf("cfg set <k> <v>\n"); return; }
			oroc_cfg_t *c = config_mut();
			if (!strcmp(k, "rx_hours")) c->rx_hours = (uint8_t)atoi(v);
			else if (!strcmp(k, "channel")) c->channel = !strcmp(v, "red") ? 0 : 1;
			else if (!strcmp(k, "ack")) c->ack_enable = (uint8_t)atoi(v);
			else if (!strcmp(k, "beep")) c->beep_enable = (uint8_t)atoi(v);
			else if (!strcmp(k, "boot_rx")) c->boot_rx = (uint8_t)atoi(v);
			else if (!strcmp(k, "apn")) { strncpy(c->apn, v, sizeof(c->apn)-1); }
			else if (!strcmp(k, "host")) { strncpy(c->host, v, sizeof(c->host)-1); }
			else if (!strcmp(k, "port")) c->port = (uint16_t)atoi(v);
			else { printf("unknown key %s\n", k); return; }
			config_print();
		}
	} else {
		printf("unknown: %s (help)\n", tok);
	}
}

void console_task(void *arg)
{
	(void)arg;
	char line[128];
	size_t len = 0;
	printf("console ready — type 'help'\n");
	for (;;) {
		uint8_t c;
		char injected[128];
		if (console_take_injected_line(injected, sizeof(injected))) {
			/* From the BLE terminal: no echo, but show it on the local log. */
			if (len > 0) {
				printf("\n");
				len = 0;
			}
			printf("[ble] %s\n", injected);
			handle_line(injected);
			printf("> ");
			continue;
		}
		int n = console_read(&c, 1, 100);
		if (n <= 0) {
			continue;
		}
		if (c == '\r' || c == '\n') {
			if (len > 0) {
				line[len] = 0;
				printf("\n");
				handle_line(line);
				printf("> ");
				len = 0;
			}
			continue;
		}
		if (c == 0x08 || c == 0x7f) {
			if (len > 0) {
				len--;
				printf("\b \b");
			}
			continue;
		}
		if (len + 1 < sizeof(line) && c >= 32 && c < 127) {
			line[len++] = (char)c;
			printf("%c", c);
		}
	}
}
