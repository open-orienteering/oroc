#include "config.h"
#include "board.h"

#include <ti/drivers/NVS.h>
#include <stdio.h>
#include <string.h>
#include <stddef.h>

#define CFG_MAGIC   0x4F524F43u  /* 'OROC' */
#define CFG_VERSION 2u

static oroc_cfg_t s_cfg;
static NVS_Handle s_nvs;

static uint16_t cfg_crc(const oroc_cfg_t *c)
{
	const uint8_t *p = (const uint8_t *)c;
	uint16_t crc = 0xFFFFu;
	size_t n = offsetof(oroc_cfg_t, crc);
	for (size_t i = 0; i < n; i++) {
		crc ^= (uint16_t)p[i] << 8;
		for (int b = 0; b < 8; b++) {
			crc = (crc & 0x8000u) ? (uint16_t)((crc << 1) ^ 0x8005u) : (uint16_t)(crc << 1);
		}
	}
	return crc;
}

void config_reset_defaults(void)
{
	memset(&s_cfg, 0, sizeof(s_cfg));
	s_cfg.magic = CFG_MAGIC;
	s_cfg.version = CFG_VERSION;
	s_cfg.rx_hours = OROC_DEFAULT_RX_HOURS;
	s_cfg.channel = OROC_DEFAULT_CHANNEL;
	s_cfg.ack_enable = OROC_DEFAULT_ACK;
	s_cfg.beep_enable = OROC_DEFAULT_BEEP;
	s_cfg.boot_rx = 0;
	s_cfg.shake_threshold_mg = OROC_DEFAULT_SHAKE_THRESHOLD_MG;
	s_cfg.shake_count = OROC_DEFAULT_SHAKE_COUNT;
	s_cfg.shake_window_s = OROC_DEFAULT_SHAKE_WINDOW_S;
	strncpy(s_cfg.apn, "internet", sizeof(s_cfg.apn) - 1);
	strncpy(s_cfg.host, "192.0.2.1", sizeof(s_cfg.host) - 1);
	s_cfg.port = 9000;
	s_cfg.crc = cfg_crc(&s_cfg);
}

void config_init(void)
{
	config_reset_defaults();
	NVS_Params params;
	NVS_Params_init(&params);
	s_nvs = NVS_open(CONFIG_NVS_CFG, &params);
	if (s_nvs == NULL) {
		printf("config: NVS open failed, using defaults\n");
		return;
	}
	oroc_cfg_t tmp;
	if (NVS_read(s_nvs, 0, &tmp, sizeof(tmp)) == NVS_STATUS_SUCCESS &&
	    tmp.magic == CFG_MAGIC && tmp.version == CFG_VERSION &&
	    tmp.crc == cfg_crc(&tmp)) {
		s_cfg = tmp;
		s_cfg.apn[sizeof(s_cfg.apn) - 1] = 0;
		s_cfg.host[sizeof(s_cfg.host) - 1] = 0;
		printf("config: loaded from NVS (rx_hours=%u ch=%u ack=%u)\n",
		       s_cfg.rx_hours, s_cfg.channel, s_cfg.ack_enable);
	} else {
		printf("config: NVS empty/invalid, defaults\n");
	}
}

const oroc_cfg_t *config_get(void) { return &s_cfg; }
oroc_cfg_t *config_mut(void) { return &s_cfg; }

int config_save(void)
{
	s_cfg.magic = CFG_MAGIC;
	s_cfg.version = CFG_VERSION;
	s_cfg.crc = cfg_crc(&s_cfg);
	if (s_nvs == NULL) {
		return -1;
	}
	int st = NVS_write(s_nvs, 0, &s_cfg, sizeof(s_cfg),
	                   NVS_WRITE_ERASE | NVS_WRITE_POST_VERIFY);
	return (st == NVS_STATUS_SUCCESS) ? 0 : -1;
}

void config_print(void)
{
	const oroc_cfg_t *c = &s_cfg;
	printf("cfg: rx_hours=%u channel=%s ack=%u beep=%u boot_rx=%u\n",
	       c->rx_hours, c->channel ? "BLUE" : "RED",
	       c->ack_enable, c->beep_enable, c->boot_rx);
	printf("     shake=%umg x%u / %us\n",
	       c->shake_threshold_mg, c->shake_count, c->shake_window_s);
	printf("     apn=%s host=%s port=%u\n", c->apn, c->host, c->port);
}
