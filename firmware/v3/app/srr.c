#include "srr.h"

#include <string.h>

/* CRC-16/CMS: poly 0x8005 (x^16+x^15+x^2+1), init 0xFFFF, refin=false, refout=false, xorout=0.
 * Matches the CC2500 hardware CRC used by SPORTident SRR. */
uint16_t srr_crc16_cms(const uint8_t *data, size_t len)
{
	uint16_t crc = 0xFFFFu;
	for (size_t i = 0; i < len; i++) {
		crc ^= (uint16_t)data[i] << 8;
		for (int b = 0; b < 8; b++) {
			if (crc & 0x8000u) {
				crc = (uint16_t)((crc << 1) ^ 0x8005u);
			} else {
				crc <<= 1;
			}
		}
	}
	return crc;
}

uint16_t srr_crc_over_frame(uint8_t length_byte, const uint8_t *payload, size_t payload_len)
{
	uint8_t tmp[1u + SRR_MAX_PAYLOAD];
	if (payload_len > SRR_MAX_PAYLOAD) {
		payload_len = SRR_MAX_PAYLOAD;
	}
	tmp[0] = length_byte;
	if (payload_len > 0) {
		memcpy(&tmp[1], payload, payload_len);
	}
	return srr_crc16_cms(tmp, 1u + payload_len);
}

static uint32_t be32(const uint8_t *p)
{
	return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
	       ((uint32_t)p[2] << 8)  | (uint32_t)p[3];
}

static uint16_t be16(const uint8_t *p)
{
	return (uint16_t)(((uint16_t)p[0] << 8) | p[1]);
}

/* SPORTident card number from SI2:SI1:SI0 (SI3 is always 0 on the air).
 * SI-Card 5 (numbers < 500000) is not a plain 24-bit integer: SI2 holds the
 * series (1..4) and SI1:SI0 the remainder, e.g. 04 CC 12 = 4*100000 + 52242
 * = 452242. Series 1 (and 0) is just SI1:SI0. Everything else (SI6/8/9/10/
 * 11, SIAC) is SI2<<16 | SI1<<8 | SI0. Same rule as the SI station protocol. */
uint32_t srr_si_card_number(uint8_t si2, uint8_t si1, uint8_t si0)
{
	uint32_t low = ((uint32_t)si1 << 8) | si0;
	if (si2 >= 2u && si2 <= 4u) {
		return (uint32_t)si2 * 100000u + low;
	}
	return ((uint32_t)si2 << 16) | low;
}

static const uint8_t ACK_MID[6] = { 0x7F, 0x15, 0x00, 0x0D, 0x3F, 0x23 };
static const uint8_t ACK_TAIL[2] = { 0x73, 0x60 };

srr_kind_t srr_decode(const uint8_t *payload, size_t len, srr_frame_t *out)
{
	memset(out, 0, sizeof(*out));

	if (len == SRR_ACK_LEN &&
	    memcmp(&payload[4], ACK_MID, 6) == 0 &&
	    memcmp(&payload[11], ACK_TAIL, 2) == 0) {
		out->kind = SRR_KIND_ACK;
		out->link_id = be32(&payload[0]);
		out->ack_seq = payload[10];
		return out->kind;
	}

	if (len <= SRR_OFF_TYPE ||
	    payload[0] != SRR_MAGIC0 || payload[1] != SRR_MAGIC1 ||
	    payload[2] != SRR_MAGIC2 || payload[3] != SRR_MAGIC3) {
		out->kind = SRR_KIND_NON_SRR;
		return out->kind;
	}

	out->link_id = be32(&payload[SRR_OFF_LINK_ID]);
	out->type = payload[SRR_OFF_TYPE];

	if (out->type == SRR_TYPE_PASSIVE && len >= SRR_B6_TIME + 3u) {
		out->kind = SRR_KIND_PASSIVE;
		out->cn = be16(&payload[SRR_B6_CN]);
		out->card = srr_si_card_number(payload[SRR_B6_CARD + 1],   /* SI2 */
		                               payload[SRR_B6_CARD + 2],   /* SI1 */
		                               payload[SRR_B6_CARD + 3]);  /* SI0 */
		out->td = payload[SRR_B6_TD];
		out->time_s = be16(&payload[SRR_B6_TIME]);
		if (out->td & SRR_TD_PM) {
			out->time_s += 12u * 3600u;
		}
		out->time_sub = payload[SRR_B6_TIME + 2];
		return out->kind;
	}

	if (out->type == SRR_TYPE_ACTIVE && len >= SRR_B7_TIME + 3u) {
		out->kind = SRR_KIND_ACTIVE;
		out->card = srr_si_card_number(payload[SRR_B7_CARD + 1],
		                               payload[SRR_B7_CARD + 2],
		                               payload[SRR_B7_CARD + 3]);
		out->mode = payload[SRR_B7_MODE];
		out->time_s = be16(&payload[SRR_B7_TIME]);
		out->time_sub = payload[SRR_B7_TIME + 2];
		return out->kind;
	}

	out->kind = SRR_KIND_UNKNOWN;
	return out->kind;
}

void srr_build_ack(uint32_t link_id, uint8_t seq, uint8_t out[SRR_ACK_LEN])
{
	out[0] = (uint8_t)(link_id >> 24);
	out[1] = (uint8_t)(link_id >> 16);
	out[2] = (uint8_t)(link_id >> 8);
	out[3] = (uint8_t)(link_id);
	memcpy(&out[4], ACK_MID, 6);
	out[10] = seq;
	out[11] = ACK_TAIL[0];
	out[12] = ACK_TAIL[1];
}

size_t srr_build_synthetic_b7(uint32_t card, uint8_t mode,
                              uint16_t time_s, uint8_t time_sub,
                              uint8_t *out, size_t out_cap)
{
	const size_t need = 25;
	if (out_cap < need) {
		return 0;
	}
	memset(out, 0, need);
	out[0] = SRR_MAGIC0;
	out[1] = SRR_MAGIC1;
	out[2] = SRR_MAGIC2;
	out[3] = SRR_MAGIC3;
	out[4] = (uint8_t)(card >> 24);
	out[5] = (uint8_t)(card >> 16);
	out[6] = (uint8_t)(card >> 8);
	out[7] = (uint8_t)(card);
	out[SRR_OFF_TYPE] = SRR_TYPE_ACTIVE;
	out[SRR_B7_CARD] = out[4];
	out[SRR_B7_CARD + 1] = out[5];
	out[SRR_B7_CARD + 2] = out[6];
	out[SRR_B7_CARD + 3] = out[7];
	out[SRR_B7_MODE] = mode;
	out[SRR_B7_TIME] = (uint8_t)(time_s >> 8);
	out[SRR_B7_TIME + 1] = (uint8_t)(time_s);
	out[SRR_B7_TIME + 2] = time_sub;
	return need;
}
