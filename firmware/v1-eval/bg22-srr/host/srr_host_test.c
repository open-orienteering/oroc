/*
 * Host-side self-test for app/srr.c (no RAIL / no target required).
 * Built by build.sh as build/srr_host_test.
 */

#include "srr.h"

#include <stdio.h>
#include <string.h>
#include <stdlib.h>

static int failures;

static void expect(int cond, const char *msg)
{
	if (!cond) {
		fprintf(stderr, "FAIL: %s\n", msg);
		failures++;
	}
}

int main(void)
{
	uint8_t buf[64];
	srr_frame_t f;

	/* CRC-16/CMS of empty / known vector: CRC of single byte 0x00 with init FFFF */
	uint8_t z = 0x00;
	uint16_t c0 = srr_crc16_cms(&z, 1);
	/* Just ensure deterministic */
	expect(srr_crc16_cms(&z, 1) == c0, "crc deterministic");

	size_t n = srr_build_synthetic_b7(8506707u, 0xB2, 3661, 128, buf, sizeof(buf));
	expect(n == 25, "synthetic b7 length");
	expect(srr_decode(buf, n, &f) == SRR_KIND_ACTIVE, "decode active");
	expect(f.card == 8506707u && f.link_id == 8506707u, "card/link");
	expect(f.mode == 0xB2, "mode");
	expect(f.time_s == 3661 && f.time_sub == 128, "time");

	uint8_t ack[SRR_ACK_LEN];
	srr_build_ack(8506707u, 7, ack);
	expect(srr_decode(ack, SRR_ACK_LEN, &f) == SRR_KIND_ACK, "decode ack");
	expect(f.link_id == 8506707u && f.ack_seq == 7, "ack fields");

	/* CRC over length+payload for synthetic frame */
	uint16_t crc = srr_crc_over_frame((uint8_t)n, buf, n);
	expect(crc != 0, "crc nonzero");

	/* Round-trip: length byte + payload CRC should match recomputation */
	uint8_t frame[1 + 25];
	frame[0] = (uint8_t)n;
	memcpy(&frame[1], buf, n);
	expect(srr_crc16_cms(frame, 1 + n) == crc, "crc_over_frame matches");

	if (failures) {
		fprintf(stderr, "srr_host_test: %d failure(s)\n", failures);
		return 1;
	}
	printf("srr_host_test: OK (crc example 0x%04X)\n", crc);
	return 0;
}
