#ifndef OROC_APP_EVENTS_H
#define OROC_APP_EVENTS_H

#include <stdint.h>
#include <stdbool.h>
#include "srr.h"

typedef enum {
	APP_EVT_NONE = 0,
	APP_EVT_SHAKE,
	APP_EVT_HALL_SHORT,
	APP_EVT_HALL_LONG,
	APP_EVT_PUNCH,
	APP_EVT_RX_TIMEOUT,     /* RX-mode hours elapsed */
	APP_EVT_VBUS,
	APP_EVT_CONSOLE_CMD,    /* console posted a high-level request */
	APP_EVT_MODEM_DONE,
} app_evt_type_t;

typedef enum {
	APP_CMD_RX_ON = 1,
	APP_CMD_RX_OFF,
	APP_CMD_POWER_IDLE,
	APP_CMD_POWER_RX,
	APP_CMD_MODEM_TEST,
	APP_CMD_MODEM_SEND,
	APP_CMD_MODEM_ON,
	APP_CMD_MODEM_OFF,
	APP_CMD_MODEM_AT,      /* command text via modem_console_at_set() */
	APP_CMD_MODEM_DNS,     /* args via modem_console_dns_set() */
	APP_CMD_MODEM_SCAN,    /* args via modem_console_scan_set() */
	APP_CMD_SELFTEST,
} app_cmd_t;

typedef struct {
	app_evt_type_t type;
	union {
		struct {
			srr_frame_t frame;
			int8_t      rssi;
			uint8_t     channel;   /* 0=red, 1=blue */
		} punch;
		struct {
			app_cmd_t cmd;
			uint32_t  arg;         /* e.g. hours for RX_ON */
		} console;
		struct {
			bool connected;
		} vbus;
	} u;
} app_event_t;

/* Posted from ISRs / other tasks; processed by the app task. */
bool app_post_event(const app_event_t *ev);
bool app_post_event_from_isr(const app_event_t *ev);

/* Fatal error, any context: modem switch open, RTT text, reset after ~0.5 s (main.c). */
void app_fatal(const char *what, const char *detail);

#endif /* OROC_APP_EVENTS_H */
