#include "punch_store.h"

#include <FreeRTOS.h>
#include <task.h>
#include <string.h>

static punch_rec_t s_buf[PUNCH_STORE_CAP];
static size_t s_head;   /* next write */
static size_t s_count;

void punch_store_init(void)
{
	s_head = s_count = 0;
	memset(s_buf, 0, sizeof(s_buf));
}

bool punch_store_add(const srr_frame_t *f, int8_t rssi, uint8_t channel)
{
	if (f == NULL) {
		return false;
	}
	/* Dedupe: same link_id + card + time within last few entries. */
	for (size_t i = 0; i < s_count && i < 4; i++) {
		size_t idx = (s_head + PUNCH_STORE_CAP - 1 - i) % PUNCH_STORE_CAP;
		const punch_rec_t *p = &s_buf[idx];
		if (p->frame.link_id == f->link_id &&
		    p->frame.card == f->card &&
		    p->frame.time_s == f->time_s &&
		    p->frame.kind == f->kind) {
			return false;
		}
	}
	punch_rec_t *slot = &s_buf[s_head];
	slot->frame = *f;
	slot->rssi = rssi;
	slot->channel = channel;
	slot->ms = xTaskGetTickCount() * portTICK_PERIOD_MS;
	s_head = (s_head + 1) % PUNCH_STORE_CAP;
	if (s_count < PUNCH_STORE_CAP) {
		s_count++;
	}
	return true;
}

size_t punch_store_count(void) { return s_count; }

const punch_rec_t *punch_store_get(size_t index)
{
	if (index >= s_count) {
		return NULL;
	}
	size_t oldest = (s_count < PUNCH_STORE_CAP)
	                    ? 0
	                    : s_head;
	size_t idx = (oldest + index) % PUNCH_STORE_CAP;
	return &s_buf[idx];
}

const punch_rec_t *punch_store_latest(void)
{
	if (s_count == 0) {
		return NULL;
	}
	size_t idx = (s_head + PUNCH_STORE_CAP - 1) % PUNCH_STORE_CAP;
	return &s_buf[idx];
}

void punch_store_clear(void)
{
	s_head = s_count = 0;
}
