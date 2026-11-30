#ifndef OROC_PUNCH_STORE_H
#define OROC_PUNCH_STORE_H

#include "srr.h"
#include <stdint.h>
#include <stddef.h>

#define PUNCH_STORE_CAP 16

typedef struct {
	srr_frame_t frame;
	int8_t      rssi;
	uint8_t     channel;
	uint32_t    ms;
} punch_rec_t;

void punch_store_init(void);
bool punch_store_add(const srr_frame_t *f, int8_t rssi, uint8_t channel);
size_t punch_store_count(void);
const punch_rec_t *punch_store_get(size_t index);  /* 0 = oldest */
const punch_rec_t *punch_store_latest(void);
void punch_store_clear(void);

#endif /* OROC_PUNCH_STORE_H */
