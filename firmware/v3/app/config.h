#ifndef OROC_CONFIG_H
#define OROC_CONFIG_H

#include <stdint.h>
#include <stdbool.h>

typedef struct {
	uint32_t magic;
	uint16_t version;
	uint8_t  rx_hours;          /* hours of RX after shake / rx on */
	uint8_t  channel;           /* 0=red, 1=blue */
	uint8_t  ack_enable;
	uint8_t  beep_enable;
	uint8_t  boot_rx;           /* 1 = start in RX mode */
	uint16_t shake_threshold_mg;
	uint8_t  shake_count;
	uint8_t  shake_window_s;
	char     apn[32];
	char     host[48];
	uint16_t port;
	uint16_t crc;               /* MUST stay last: cfg_crc() hashes bytes 0..offsetof(crc) */
} oroc_cfg_t;

void config_init(void);
const oroc_cfg_t *config_get(void);
oroc_cfg_t *config_mut(void);
int  config_save(void);
void config_reset_defaults(void);
void config_print(void);

#endif /* OROC_CONFIG_H */
