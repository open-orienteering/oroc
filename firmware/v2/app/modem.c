#include "modem.h"
#include "board.h"
#include "uart_mux.h"
#include "config.h"
#include "punch_store.h"

#include <ti/drivers/GPIO.h>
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

void modem_init(void)
{
	GPIO_write(CONFIG_GPIO_MODEM_PWRKEY, 0);
	GPIO_write(CONFIG_GPIO_MODEM_DTR, 0);
	/* Default pull-down so STATUS reads 0 (not float) while the modem is off. */
	GPIO_setConfig(CONFIG_GPIO_MODEM_STATUS, GPIO_CFG_INPUT | GPIO_CFG_IN_PD);
}

/*
 * STATUS reaches DIO19 through U8 (TXB0106). With the modem off, VDD_EXT is
 * 0 V and the TXB0106 leaves its MCU-side pins Hi-Z, so a plain read floats
 * (and read 1 on board #2 -> power_on() skipped PWRKEY). Probe the line with
 * both internal pulls: a driven line ignores them, a floating one follows.
 * The TXB0106 output (~4 kOhm) overrides the CC2340 pull, so a driven-high
 * STATUS still reads 1 against the pull-down.
 */
bool modem_status(void)
{
	GPIO_setConfig(CONFIG_GPIO_MODEM_STATUS, GPIO_CFG_INPUT | GPIO_CFG_IN_PD);
	vTaskDelay(1);
	bool with_pd = GPIO_read(CONFIG_GPIO_MODEM_STATUS) != 0;
	GPIO_setConfig(CONFIG_GPIO_MODEM_STATUS, GPIO_CFG_INPUT | GPIO_CFG_IN_PU);
	vTaskDelay(1);
	bool with_pu = GPIO_read(CONFIG_GPIO_MODEM_STATUS) != 0;
	GPIO_setConfig(CONFIG_GPIO_MODEM_STATUS, GPIO_CFG_INPUT | GPIO_CFG_IN_PD);
	return with_pd && with_pu;
}

int modem_power_on(void)
{
	if (modem_status()) {
		return 0;
	}
	printf("modem: PWRKEY pulse\n");
	GPIO_write(CONFIG_GPIO_MODEM_PWRKEY, 1);
	vTaskDelay(pdMS_TO_TICKS(1200));  /* SIM7080G: >1 s */
	GPIO_write(CONFIG_GPIO_MODEM_PWRKEY, 0);

	for (int i = 0; i < 50; i++) {
		vTaskDelay(pdMS_TO_TICKS(200));
		if (modem_status()) {
			printf("modem: STATUS high after %d ms\n", (i + 1) * 200);
			vTaskDelay(pdMS_TO_TICKS(2000)); /* settle */
			return 0;
		}
	}
	printf("modem: STATUS timeout\n");
	return -1;
}

int modem_power_off(void)
{
	if (!modem_status()) {
		return 0;
	}
	/* Prefer AT power-down if UART is muxed; else PWRKEY. */
	if (uart_mux_get() == UART_MUX_MODEM) {
		modem_at("AT+CPOWD=1", NULL, 0, 5000);
	} else {
		GPIO_write(CONFIG_GPIO_MODEM_PWRKEY, 1);
		vTaskDelay(pdMS_TO_TICKS(1200));
		GPIO_write(CONFIG_GPIO_MODEM_PWRKEY, 0);
	}
	for (int i = 0; i < 40; i++) {
		vTaskDelay(pdMS_TO_TICKS(200));
		if (!modem_status()) {
			return 0;
		}
	}
	return -1;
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
			    strstr(resp, "DOWNLOAD") || strstr(resp, "+CAOPEN:")) {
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
 * The first "AT" after (re)taking the UART is regularly unanswered
 * (SIM7080G autobaud / first-edge sync); poke it quietly until it talks.
 */
static int modem_sync(int tries)
{
	for (int i = 0; i < tries; i++) {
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
	printf("modem on: %s\n", rc == 0 ? "ok" : "STATUS timeout");
}

void modem_console_off(void)
{
	uart_mux_set(UART_MUX_MODEM);
	int rc = modem_power_off();
	uart_mux_set(UART_MUX_USB);
	printf("modem off: %s\n", rc == 0 ? "ok" : "STATUS still high");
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
	if (modem_sync(5) == 0) {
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

static int modem_attach_script(void)
{
	const oroc_cfg_t *c = config_get();
	char cmd[96];

	if (at_expect("ATE0", "OK", 1000) != 0) return -1;
	if (at_expect("AT+CPIN?", "READY", 3000) != 0) return -1;
	if (at_expect("AT+CNMP=38", "OK", 2000) != 0) return -1;   /* LTE only */
	if (at_expect("AT+CMNB=1", "OK", 2000) != 0) return -1;    /* Cat-M */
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
	if (at_expect("AT+CNACT=0,1", "OK", 30000) != 0) return -1;
	/* OK comes back at once; activation is async ("+APP PDP: 0,ACTIVE").
	 * Poll until context 0 is active with an address: +CNACT: 0,1,"x.x.x.x" */
	for (int i = 0; i < 15; i++) {
		char resp[160];
		if (modem_at("AT+CNACT?", resp, sizeof(resp), 2000) > 0 &&
		    strstr(resp, "+CNACT: 0,1,") != NULL) {
			printf("%s", resp);
			return 0;
		}
		vTaskDelay(pdMS_TO_TICKS(2000));
	}
	printf("modem: PDP context not active\n");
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

	snprintf(cmd, sizeof(cmd), "AT+CAOPEN=0,0,\"UDP\",\"%s\",%u", c->host, c->port);
	if (at_expect(cmd, "OK", 10000) != 0) {
		modem_session_end();
		return -1;
	}
	snprintf(cmd, sizeof(cmd), "AT+CASEND=0,%u", (unsigned)strlen(payload));
	/* CASEND prompts for data */
	{
		char resp[64];
		modem_at(cmd, resp, sizeof(resp), 2000);
		modem_uart_write(payload, strlen(payload));
		vTaskDelay(pdMS_TO_TICKS(500));
	}
	at_expect("AT+CACLOSE=0", "OK", 3000);
	at_expect("AT+CNACT=0,0", "OK", 5000);
	modem_session_end();
	printf("modem: send done (%s)\n", payload);
	return 0;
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

static int modem_dns_run(void)
{
	char cmd[128];
	char resp[256];
	uint8_t pkt[512];

	if (modem_power_on() != 0) {
		return -1;
	}
	if (modem_sync(5) != 0) {
		printf("modem: no AT response\n");
		return -1;
	}
	/* Reuse an already-active PDP context (modem left on by an earlier test). */
	if (modem_at("AT+CNACT?", resp, sizeof(resp), 2000) <= 0 ||
	    strstr(resp, "+CNACT: 0,1,") == NULL) {
		printf("modem: attaching...\n");
		if (modem_attach_script() != 0) {
			return -1;
		}
	} else {
		printf("modem: PDP already active\n");
	}

	at_expect("AT+CACLOSE=0", NULL, 2000);   /* in case a socket was left open */
	snprintf(cmd, sizeof(cmd), "AT+CAOPEN=0,0,\"UDP\",\"%s\",53", s_dns_server);
	if (at_expect(cmd, "+CAOPEN: 0,0", 15000) != 0) {
		return -1;
	}

	uint16_t id = (uint16_t)(xTaskGetTickCount() ^ 0x5A5A);
	size_t qlen = dns_build_query(pkt, sizeof(pkt), s_dns_name, id);
	if (qlen == 0) {
		printf("dns: bad name '%s'\n", s_dns_name);
		at_expect("AT+CACLOSE=0", "OK", 3000);
		return -1;
	}
	snprintf(cmd, sizeof(cmd), "AT+CASEND=0,%u\r\n", (unsigned)qlen);
	modem_uart_write(cmd, strlen(cmd));
	size_t n = modem_read_idle((uint8_t *)resp, sizeof(resp) - 1, 2000, 50);
	resp[n] = 0;
	if (find_bytes((uint8_t *)resp, n, ">") == NULL) {
		printf("dns: no '>' prompt (%s)\n", resp);
		at_expect("AT+CACLOSE=0", "OK", 3000);
		return -1;
	}
	uint32_t t0 = xTaskGetTickCount();
	modem_uart_write(pkt, qlen);
	n = modem_read_idle((uint8_t *)resp, sizeof(resp) - 1, 3000, 50);
	resp[n] = 0;
	printf("dns: sent %u B query for %s to %s:53 -> %s\n", (unsigned)qlen,
	       s_dns_name, s_dns_server, find_bytes((uint8_t *)resp, n, "OK") ? "OK" : resp);

	/* Poll for the datagram (the +CADATAIND URC may already be in resp). */
	int rc = -1;
	for (int tries = 0; tries < 40; tries++) {
		modem_uart_write("AT+CARECV=0,512\r\n", 17);
		n = modem_read_idle(pkt, sizeof(pkt), 1500, 60);
		const uint8_t *h = find_bytes(pkt, n, "+CARECV: ");
		if (h == NULL) {
			vTaskDelay(pdMS_TO_TICKS(250));
			continue;
		}
		h += 9;
		unsigned len = (unsigned)atoi((const char *)h);
		if (len == 0) {
			vTaskDelay(pdMS_TO_TICKS(250));
			continue;
		}
		const uint8_t *comma = (const uint8_t *)strchr((const char *)h, ',');
		if (comma == NULL) {
			break;
		}
		const uint8_t *data = comma + 1;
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
	at_expect("AT+CACLOSE=0", "OK", 3000);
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
	printf("modem dns: %s (modem left on; 'modem off' to power down)\n",
	       rc == 0 ? "PASS" : "FAIL");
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
	op->rsrq = (int16_t)atoi(f[10]);
	op->rsrp = (int16_t)atoi(f[11]);
	op->rssi = (int16_t)atoi(f[12]);
	/* -140 dBm / 0 dBm is the SIM7080G sentinel right after attach before
	 * L1 finishes its first RSRP measurement — let the caller poll again. */
	if (op->rsrp <= -140 || op->rsrp >= 0) {
		return false;
	}
	return true;
}

static const char *act_str(uint8_t act)
{
	if (act == 7) return "Cat-M";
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

	char saved_bands[80] = { 0 };
	bool bands_changed = false;

	printf("scan: starting (%s bands%s)...\n",
	       s_scan_eu ? "EU 1,3,8,20,28" : "all configured",
	       s_scan_watch ? ", watch" : "");

	if (uart_mux_set(UART_MUX_MODEM) != 0) {
		printf("scan: UART mux failed\n");
		goto out_free;
	}
	if (modem_power_on() != 0 || modem_sync(5) != 0) {
		uart_mux_set(UART_MUX_USB);
		printf("scan: modem did not respond\n");
		goto out_free;
	}

	char resp[256];
	modem_at("ATE0", resp, sizeof(resp), 1000);
	if (modem_at("AT+CPIN?", resp, sizeof(resp), 3000) <= 0 || !strstr(resp, "READY")) {
		uart_mux_set(UART_MUX_USB);
		printf("scan: SIM not ready\n");
		goto out_free;
	}
	modem_at("AT+CNMP=38", resp, sizeof(resp), 2000);   /* LTE only */
	modem_at("AT+CMNB=1", resp, sizeof(resp), 2000);    /* Cat-M1 */

	if (s_scan_eu) {
		if (modem_at("AT+CBANDCFG?", resp, sizeof(resp), 2000) > 0) {
			const char *p = strstr(resp, "+CBANDCFG: \"CAT-M\",");
			if (p) {
				p += 19;
				size_t k = 0;
				while (p[k] && p[k] != '\r' && p[k] != '\n' && k + 1 < sizeof(saved_bands)) {
					saved_bands[k] = p[k];
					k++;
				}
				saved_bands[k] = 0;
			}
		}
		if (modem_at("AT+CBANDCFG=\"CAT-M\",1,3,8,20,28", resp, sizeof(resp), 2000) > 0 &&
		    strstr(resp, "OK")) {
			bands_changed = true;
		}
	}

	/* Discover visible operators (can take ~20 s on EU bands, ~45 s on all). */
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
		if (bands_changed && saved_bands[0]) {
			char cmd[112];
			snprintf(cmd, sizeof(cmd), "AT+CBANDCFG=\"CAT-M\",%s", saved_bands);
			modem_at(cmd, resp, sizeof(resp), 2000);
		}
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
