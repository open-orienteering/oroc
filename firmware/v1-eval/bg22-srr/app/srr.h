#ifndef SRR_H
#define SRR_H

#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

#define SRR_MAGIC0              's'
#define SRR_MAGIC1              'i'
#define SRR_MAGIC2              'o'
#define SRR_MAGIC3              'k'

#define SRR_TYPE_PASSIVE        0xB6u  /* station-originated punch */
#define SRR_TYPE_ACTIVE         0xB7u  /* SIAC-originated punch */

#define SRR_OFF_LINK_ID         4
#define SRR_OFF_TYPE            14
#define SRR_B6_CN               19
#define SRR_B6_CARD             20
#define SRR_B6_TIME             24
#define SRR_B7_CARD             15
#define SRR_B7_MODE             19
#define SRR_B7_TIME             22

#define SRR_ACK_LEN             13
#define SRR_MAX_PAYLOAD         41

/* CC2500 CRC-16: poly 0x8005, init 0xFFFF, no refin/refout, xorout 0 ("CRC-16/CMS"). */
uint16_t srr_crc16_cms(const uint8_t *data, size_t len);

/* On-air frame = [LEN][payload LEN bytes][CRC16]. CRC covers LEN+payload. */
uint16_t srr_crc_over_frame(uint8_t length_byte, const uint8_t *payload, size_t payload_len);

typedef enum {
	SRR_KIND_NON_SRR = 0,
	SRR_KIND_ACK,
	SRR_KIND_PASSIVE,
	SRR_KIND_ACTIVE,
	SRR_KIND_UNKNOWN,
} srr_kind_t;

typedef struct {
	srr_kind_t kind;
	uint32_t   link_id;
	uint8_t    type;
	uint32_t   card;
	uint8_t    cn;
	uint8_t    mode;
	uint16_t   time_s;
	uint8_t    time_sub;
	uint8_t    ack_seq;
	bool       crc_ok;       /* software CRC verdict when caller supplies CRC */
} srr_frame_t;

/* Decode payload only (no length byte, no CRC). */
srr_kind_t srr_decode(const uint8_t *payload, size_t len, srr_frame_t *out);

/* Build 13-byte ACK payload echoing link_id. */
void srr_build_ack(uint32_t link_id, uint8_t seq, uint8_t out[SRR_ACK_LEN]);

/* Build a synthetic type-0xB7 (SIAC) punch payload for TX tests. */
size_t srr_build_synthetic_b7(uint32_t card, uint8_t mode,
                              uint16_t time_s, uint8_t time_sub,
                              uint8_t *out, size_t out_cap);

#ifdef __cplusplus
}
#endif

#endif /* SRR_H */
