/*
 * SRR radio path on CC2340R5 via TI RCL (Radio Control Layer), SimpleLink
 * Low Power F3 SDK.
 *
 * PHY: SysConfig "Proprietary 250 kbps MSK" (srr_cc2340.syscfg) which TI
 * ships for CC2500 legacy interop. The packet engine is configured for an
 * 8-bit length header and a 16-bit CRC (poly 0x8005, init 0xFFFF, header
 * included) - identical to the CC2500 packet handler used by SportIdent.
 *
 *   RX entry data = [LEN][payload...]       (CRC checked and stripped by PBE)
 *   TX buffer     = [LEN][payload...]       (PBE appends CRC)
 *
 * The generic RX command runs with config.repeated=1 and stays in sync
 * search. On a valid punch (and SRR_ENABLE_ACK) the main loop stops RX,
 * transmits the 13-byte ACK and re-arms RX.
 */

#include "app_radio.h"
#include "app_config.h"
#include "srr.h"

#include <ti/drivers/RCL.h>
#include <ti/drivers/rcl/RCL_Scheduler.h>
#include <ti/drivers/rcl/commands/generic.h>

#include "ti_radio_config.h"

#include <stdio.h>
#include <string.h>

/* CC2500 FREQ 0x5D44EC + CHANNR 146 / 186 with 26 MHz XO (see srr-protocol). */
#define CHAN_RED_HZ    2461490914u
#define CHAN_BLUE_HZ   2471488474u
#define CHAN_RED_IDX   0
#define CHAN_BLUE_IDX  1
#define CHAN_COUNT     2

#define RX_MAX_PKT     (1u + SRR_MAX_PAYLOAD + 8u)
#define RX_MB_BYTES    512u                /* one multi-buffer, a few packets */
#define TX_PAD         0u
#define TX_HDR_LEN     1u

static const char *const s_chan_names[CHAN_COUNT] = { "RED", "BLUE" };
static const uint32_t     s_chan_hz[CHAN_COUNT]    = { CHAN_RED_HZ, CHAN_BLUE_HZ };

static RCL_Client       s_client;
static RCL_Handle       s_rcl;
static RCL_StatsGeneric s_stats;

static uint32_t         s_rx_mb_words[RCL_MultiBuffer_len_u32(RX_MB_BYTES)];
static RCL_MultiBuffer *s_rx_mb = (RCL_MultiBuffer *)s_rx_mb_words;
static uint32_t         s_tx_words[RCL_TxBuffer_len_u32(TX_PAD, TX_HDR_LEN, SRR_MAX_PAYLOAD)];
static RCL_Buffer_TxBuffer *s_tx_buf = (RCL_Buffer_TxBuffer *)s_tx_words;

static uint8_t  s_channel = (SRR_START_CHANNEL < CHAN_COUNT) ? SRR_START_CHANNEL : CHAN_BLUE_IDX;
static uint32_t s_last_stat_ms, s_scan_started_ms;
#if SRR_TX_TEST
static uint32_t s_last_tx_ms;
#endif

/* Counters (written in RCL callbacks, read in main loop). */
static volatile uint32_t s_rx_count, s_ack_count, s_err_count;
static volatile uint32_t s_tx_sent, s_tx_fail;
static volatile uint32_t s_ev_rx_ok, s_ev_rx_nok, s_ev_rx_ignored, s_ev_rx_buffull, s_ev_rx_done;
static volatile bool     s_rx_running;          /* RX command submitted and not finished */
static volatile bool     s_tx_running;
static volatile uint16_t s_last_rx_status, s_last_tx_status;
static uint16_t          s_tx_submit_status;
static uint32_t          s_tx_started_ms;
static volatile uint32_t s_tx_cb_count;

/* RSSI polled from the main loop between stat lines. */
static int8_t   s_rssi_max = LRF_RSSI_INVALID;
static uint32_t s_rssi_busy, s_rssi_polls;

/* Deferred report filled in the RX callback, printed from the main loop. */
static volatile bool s_report_pending;
static uint8_t       s_rep_data[RX_MAX_PKT];
static uint16_t      s_rep_len;
static int8_t        s_rep_rssi;
static uint8_t       s_rep_channel;

/* Pending ACK built in the RX callback, transmitted from the main loop. */
static volatile bool s_ack_pending;
#if SRR_ENABLE_ACK
static uint8_t       s_ack_payload[SRR_ACK_LEN];
static uint8_t       s_ack_seq;
static uint32_t      s_ack_rx_time;        /* RX callback time (0.25 us ticks) */
static uint32_t      s_ack_pkt_ts;         /* RCL packet timestamp of the punch */
static uint32_t      s_ack_submit_time;
static volatile int  s_ack_submit_rc;
static volatile bool s_ack_report;
#endif
static volatile uint32_t s_tx_start_time, s_tx_done_time;
static uint32_t      s_tx_abs_start;       /* 0 = RCL_Schedule_Now */
static int32_t       s_tx_freq_offset_hz;  /* TX test sweep: added to rfFrequency */
static int tx_frame(const uint8_t *payload, uint8_t len);

#if SRR_ENABLE_ACK
/* ACK TX command start, in us after the RCL packet timestamp (sync found) of
 * the punch. The punch itself ends ~1056 us after sync; the TX command needs
 * ~170 us from start until the first preamble bit is on air. 0 = ASAP. */
static const uint16_t s_ack_offsets_us[] = SRR_ACK_SWEEP_US;
#define ACK_OFFSETS_N (sizeof(s_ack_offsets_us) / sizeof(s_ack_offsets_us[0]))
static uint8_t       s_ack_offset_idx;
static uint16_t      s_ack_offset_used;
#endif

static const char *kind_name(srr_kind_t k)
{
	switch (k) {
	case SRR_KIND_ACK:     return "ACK";
	case SRR_KIND_PASSIVE: return "PASSIVE";
	case SRR_KIND_ACTIVE:  return "ACTIVE";
	case SRR_KIND_UNKNOWN: return "UNKNOWN";
	default:               return "NON-SRR";
	}
}

static const char *chan_name(uint8_t ch)
{
	return (ch < CHAN_COUNT) ? s_chan_names[ch] : "?";
}

/* ------------------------------------------------------------------ RX */

static void rx_callback(RCL_Command *cmd, LRF_Events lrf, RCL_Events rcl)
{
	(void)cmd;
	if (lrf.rxOk)      { s_ev_rx_ok++; }
	if (lrf.rxNok)     { s_ev_rx_nok++; s_err_count++; }
	if (lrf.rxIgnored) { s_ev_rx_ignored++; }
	if (lrf.rxBufFull) { s_ev_rx_buffull++; s_err_count++; }

	if (rcl.rxEntryAvail) {
		RCL_Buffer_DataEntry *e;
		while ((e = RCL_MultiBuffer_RxEntry_get(&rclPacketRxCmdGenericRx.rxBuffers, NULL)) != NULL) {
			/* Entry layout: length | numPad | pad0 | data[]. The packet starts
			 * numPad bytes after pad0 and spans length-1-numPad bytes. */
			const uint8_t *pkt = &e->pad0 + e->numPad;
			uint16_t n = (uint16_t)(e->length - 1u - e->numPad);
			if (n > RX_MAX_PKT) {
				n = RX_MAX_PKT;
			}
			s_rx_count++;

#if SRR_ENABLE_ACK
			if (n >= 1 && !s_ack_pending) {
				uint8_t plen = pkt[0];
				if (plen + 1u <= n) {
					srr_frame_t f;
					srr_decode(&pkt[1], plen, &f);
					if (f.kind == SRR_KIND_PASSIVE || f.kind == SRR_KIND_ACTIVE) {
						srr_build_ack(f.link_id, s_ack_seq++, s_ack_payload);
						s_ack_rx_time = RCL_Scheduler_getCurrentTime();   /* 250 ns ticks */
						s_ack_pkt_ts = s_stats.lastTimestamp;
						s_ack_pending = true;
					}
				}
			}
#endif
			if (!s_report_pending) {
				memcpy(s_rep_data, pkt, n);
				s_rep_len = n;
				s_rep_rssi = s_stats.lastRssi;
				s_rep_channel = s_channel;
				s_report_pending = true;
			}
		}
		/* All entries consumed: recycle the multi-buffer for the next packet. */
		if (s_rx_mb->headIndex >= s_rx_mb->tailIndex) {
			RCL_MultiBuffer_clear(s_rx_mb);
		}
	}
	if (rcl.lastCmdDone) {
		s_ev_rx_done++;
		s_last_rx_status = (uint16_t)rclPacketRxCmdGenericRx.common.status;
		s_rx_running = false;
#if SRR_ENABLE_ACK
		/* Fastest path: submit the ACK TX from here (RCL dispatch context),
		 * not from the main loop. */
		if (s_ack_pending) {
			s_ack_offset_used = s_ack_offsets_us[s_ack_offset_idx];
			s_ack_offset_idx = (uint8_t)((s_ack_offset_idx + 1u) % ACK_OFFSETS_N);
			s_tx_abs_start = s_ack_offset_used ? s_ack_pkt_ts + 4u * s_ack_offset_used : 0u;
			s_ack_submit_rc = tx_frame(s_ack_payload, SRR_ACK_LEN);
			s_tx_abs_start = 0;
			s_ack_submit_time = RCL_Scheduler_getCurrentTime();
			s_ack_pending = false;
			s_ack_report = true;
			if (s_ack_submit_rc == 0) {
				s_ack_count++;
			} else {
				s_err_count++;
			}
		}
#endif
	}
}

/* RX command lifetime. RCL_Command_stop(RCL_StopType_Hard) on a repeated
 * generic RX did not end the command on the bench (stayed Active, the queued
 * TX never ran), so the RX command is never stopped from software:
 *  - ACK mode: repeated=0, the command ends by itself after one packet and
 *    the ACK TX is submitted right after (TI rfEchoRx pattern);
 *  - scan / TX-test: a relative hard-stop time ends the command periodically
 *    so the main loop can hop channels or transmit in between;
 *  - plain RX diagnostic: repeated=1, runs forever. */
static uint32_t rx_slot_ticks(void)
{
#if SRR_SCAN
	return (uint32_t)SRR_SCAN_MS * 4000u;        /* 0.25 us units */
#elif SRR_TX_TEST
	return (uint32_t)SRR_TX_PERIOD_MS * 4000u;
#else
	return 0;
#endif
}

static void start_rx(void) __attribute__((unused));   /* not used in TX-test builds */
static void start_rx(void)
{
	if (s_rx_running || s_tx_running) {
		return;
	}
	RCL_MultiBuffer_clear(s_rx_mb);
	/* The list may still hold the buffer from the previous run; rebuild it. */
	rclPacketRxCmdGenericRx.rxBuffers.head = NULL;
	rclPacketRxCmdGenericRx.rxBuffers.tail = NULL;
	RCL_MultiBuffer_put(&rclPacketRxCmdGenericRx.rxBuffers, s_rx_mb);

	rclPacketRxCmdGenericRx.rfFrequency = s_chan_hz[s_channel];
	rclPacketRxCmdGenericRx.common.scheduling = RCL_Schedule_Now;
	rclPacketRxCmdGenericRx.common.timing.relGracefulStopTime = 0;
	rclPacketRxCmdGenericRx.common.timing.relHardStopTime = rx_slot_ticks();
	rclPacketRxCmdGenericRx.config.repeated = SRR_ENABLE_ACK ? 0 : 1;

	s_rx_running = true;
	RCL_CommandStatus st = RCL_Command_submit(s_rcl, &rclPacketRxCmdGenericRx);
	if (st >= RCL_CommandStatus_Finished) {
		s_rx_running = false;
		s_err_count++;
		printf("RX submit failed: 0x%02X\n", (unsigned)st);
	}
}

/* ------------------------------------------------------------------ TX */

static void tx_callback(RCL_Command *cmd, LRF_Events lrf, RCL_Events rcl)
{
	(void)cmd; (void)lrf;
	s_tx_cb_count++;
	if (rcl.cmdStarted) {
		s_tx_start_time = RCL_Scheduler_getCurrentTime();
	}
	if (rcl.lastCmdDone) {
		s_tx_done_time = RCL_Scheduler_getCurrentTime();
		s_last_tx_status = (uint16_t)rclPacketTxCmdGenericTx.common.status;
		if (rclPacketTxCmdGenericTx.common.status == RCL_CommandStatus_Finished) {
			s_tx_sent++;
		} else {
			s_tx_fail++;
		}
		s_tx_running = false;
	}
}

/* Stop RX if running, queue [len][payload] (PBE appends CRC) and transmit. */
static int tx_frame(const uint8_t *payload, uint8_t len) __attribute__((unused));
static int tx_frame(const uint8_t *payload, uint8_t len)
{
	if (len > SRR_MAX_PAYLOAD || s_tx_running) {
		return -1;
	}
	if (s_rx_running) {
		return -3;    /* caller must wait for the RX command to end (see start_rx) */
	}

	uint8_t *p = RCL_TxBuffer_init(s_tx_buf, TX_PAD, TX_HDR_LEN, len);
	p[0] = len;
	memcpy(&p[1], payload, len);

	rclPacketTxCmdGenericTx.txBuffers.head = NULL;
	rclPacketTxCmdGenericTx.txBuffers.tail = NULL;
	RCL_TxBuffer_put(&rclPacketTxCmdGenericTx.txBuffers, s_tx_buf);

	rclPacketTxCmdGenericTx.rfFrequency = (uint32_t)((int32_t)s_chan_hz[s_channel] + s_tx_freq_offset_hz);
	rclPacketTxCmdGenericTx.txPower.dBm = SRR_TX_DBM;
	rclPacketTxCmdGenericTx.txPower.fraction = 0;
	if (s_tx_abs_start != 0u) {
		rclPacketTxCmdGenericTx.common.scheduling = RCL_Schedule_AbsTime;
		rclPacketTxCmdGenericTx.common.allowDelay = true;
		rclPacketTxCmdGenericTx.common.timing.absStartTime = s_tx_abs_start;
	} else {
		rclPacketTxCmdGenericTx.common.scheduling = RCL_Schedule_Now;
	}
	rclPacketTxCmdGenericTx.common.status = RCL_CommandStatus_Idle;

	s_tx_running = true;
	s_tx_started_ms = app_millis();
	RCL_CommandStatus st = RCL_Command_submit(s_rcl, &rclPacketTxCmdGenericTx);
	s_tx_submit_status = (uint16_t)st;
	if (st >= RCL_CommandStatus_Finished) {
		s_tx_running = false;
		s_tx_fail++;
		return -2;
	}
	return 0;
}

/* A 13-byte ACK is ~1 ms on air; if the TX command has not reported done
 * after 200 ms something is wrong - log the statuses and recover. */
static void tx_watchdog(void)
{
	if (!s_tx_running || (app_millis() - s_tx_started_ms) < 200u) {
		return;
	}
	printf("TX stuck: submit=0x%02X cmd_status=0x%02X cb=%lu rx_status=0x%02X - hard stop\n",
	       (unsigned)s_tx_submit_status,
	       (unsigned)rclPacketTxCmdGenericTx.common.status,
	       (unsigned long)s_tx_cb_count,
	       (unsigned)rclPacketRxCmdGenericRx.common.status);
	RCL_Command_stop(&rclPacketTxCmdGenericTx, RCL_StopType_Hard);
	uint32_t t0 = app_millis();
	while (s_tx_running && (app_millis() - t0) < 20u) { }
	s_tx_running = false;
	s_tx_fail++;
}

/* ------------------------------------------------------------- reports */

static void print_report(void)
{
	uint8_t  data[RX_MAX_PKT];
	uint16_t len;
	int8_t   rssi;
	uint8_t  ch;

	memcpy(data, s_rep_data, s_rep_len);
	len = s_rep_len; rssi = s_rep_rssi; ch = s_rep_channel;
	s_report_pending = false;

	if (len == 0) {
		printf("[%s] empty entry\n", chan_name(ch));
		return;
	}

#if SRR_DUMP_RAW
	printf("[%s] RAW %u:", chan_name(ch), (unsigned)len);
	for (uint16_t i = 0; i < len; i++) {
		printf(" %02X", data[i]);
	}
	printf("\n");
#endif

	/* Expect [LEN][payload]; be tolerant if the PBE stored only the payload. */
	uint8_t plen = data[0];
	const uint8_t *payload = &data[1];
	bool has_len = (plen + 1u == len) || (plen + 1u < len && plen >= 4);
	if (!has_len) {
		payload = data;
		plen = (uint8_t)len;
	} else if (plen + 1u > len) {
		plen = (uint8_t)(len - 1u);
	}

	uint16_t sw_crc = srr_crc_over_frame(plen, payload, plen);
	srr_frame_t f;
	srr_decode(payload, plen, &f);

	printf("[%s] %s | link=%lu rssi=%d hw_crc=OK sw_crc=0x%04X%s",
	       chan_name(ch), kind_name(f.kind), (unsigned long)f.link_id, (int)rssi,
	       sw_crc, s_ack_pending ? " (ack queued)" : "");
	if (f.kind == SRR_KIND_PASSIVE) {
		printf(" | station=%lu cn=%u card=%lu t=%02u:%02u:%02u.%03u",
		       (unsigned long)f.link_id, f.cn, (unsigned long)f.card,
		       f.time_s / 3600u, (f.time_s % 3600u) / 60u, f.time_s % 60u,
		       (unsigned)(f.time_sub * 1000u / 256u));
	} else if (f.kind == SRR_KIND_ACTIVE) {
		printf(" | card=%lu mode=0x%02X t=%02u:%02u:%02u.%03u",
		       (unsigned long)f.card, f.mode,
		       f.time_s / 3600u, (f.time_s % 3600u) / 60u, f.time_s % 60u,
		       (unsigned)(f.time_sub * 1000u / 256u));
	} else if (f.kind == SRR_KIND_ACK) {
		printf(" | seq=%u", f.ack_seq);
	}
	printf(" | rx#%lu ack#%lu err#%lu\n",
	       (unsigned long)s_rx_count, (unsigned long)s_ack_count,
	       (unsigned long)s_err_count);
}

static void maybe_send_ack(void)
{
#if SRR_ENABLE_ACK
	if (s_ack_report && !s_tx_running) {
		/* TX finished (or failed): print the timeline of this ACK. All times
		 * relative to the RCL packet timestamp of the punch (0.25 us ticks). */
		s_ack_report = false;
		uint32_t t0 = s_ack_pkt_ts;
		printf("ACK: sched=%u pkt_ts+%lu us cb, +%lu us submit (rc=%d st=0x%02X), +%lu us tx start, +%lu us tx done\n",
		       (unsigned)s_ack_offset_used,
		       (unsigned long)((s_ack_rx_time - t0) / 4u),
		       (unsigned long)((s_ack_submit_time - t0) / 4u),
		       s_ack_submit_rc, (unsigned)s_tx_submit_status,
		       (unsigned long)((s_tx_start_time - t0) / 4u),
		       (unsigned long)((s_tx_done_time - t0) / 4u));
	}
	if (s_ack_pending && !s_rx_running) {
		/* Fallback if lastCmdDone arrived before the entry (should not happen). */
		s_ack_submit_rc = tx_frame(s_ack_payload, SRR_ACK_LEN);
		s_ack_submit_time = RCL_Scheduler_getCurrentTime();
		s_ack_pending = false;
		s_ack_report = true;
		if (s_ack_submit_rc == 0) { s_ack_count++; } else { s_err_count++; }
	}
	if (s_ack_pending && s_rx_running &&
	    (RCL_Scheduler_getCurrentTime() - s_ack_rx_time) > 5u * 4000u) {
		printf("ACK: RX command did not end (status 0x%02X), dropping ACK\n",
		       (unsigned)rclPacketRxCmdGenericRx.common.status);
		s_ack_pending = false;
		s_err_count++;
	}
#endif
}

static void maybe_tx_test(void)
{
#if SRR_TX_TEST
	uint32_t now = app_millis();
	/* TX-only mode: RX is never started (a repeated RX with relHardStopTime
	 * did not end on the bench, cmd_done stayed 0), so just pace the TX. */
	if (s_rx_running || s_tx_running || (now - s_last_tx_ms) < SRR_TX_PERIOD_MS) {
		return;
	}
	s_last_tx_ms = now;
#if SRR_TX_ALTERNATE
	s_channel = (s_channel == CHAN_RED_IDX) ? CHAN_BLUE_IDX : CHAN_RED_IDX;
#endif
	/* Optional carrier-offset sweep (receiver-tuning diagnostics): frame k is
	 * sent at channel + offs[k]; the card number encodes the offset so a
	 * receiver that only hears some of them tells us where it is tuned:
	 * card = SRR_TX_CARD + 1000 * (offset_Hz / SRR_TX_SWEEP_STEP_HZ + 100). */
	static const int32_t offs[] = SRR_TX_SWEEP_HZ;
	static uint8_t k;
	int32_t off = offs[k];
	k = (uint8_t)((k + 1u) % (sizeof(offs) / sizeof(offs[0])));
	uint32_t card = SRR_TX_CARD + 1000u * (uint32_t)(off / SRR_TX_SWEEP_STEP_HZ + 100);
	s_tx_freq_offset_hz = off;

	uint8_t payload[SRR_MAX_PAYLOAD];
	size_t n = srr_build_synthetic_b7(card, SRR_TX_MODE,
	                                  (uint16_t)((now / 1000u) % 43200u),
	                                  (uint8_t)((now / 4u) & 0xFFu),
	                                  payload, sizeof(payload));
	if (n == 0) {
		return;
	}
	int rc = tx_frame(payload, (uint8_t)n);
	s_tx_freq_offset_hz = 0;
	printf("[%s%+ld] TX test %u B rc=%d card=%lu crc=0x%04X | sent#%lu fail#%lu\n",
	       chan_name(s_channel), (long)(off / 1000), (unsigned)n, rc, (unsigned long)card,
	       srr_crc_over_frame((uint8_t)n, payload, n),
	       (unsigned long)s_tx_sent, (unsigned long)s_tx_fail);
#endif
}

static void maybe_print_stats(void)
{
#if SRR_DIAG_STATS
	uint32_t now = app_millis();
	if ((now - s_last_stat_ms) < SRR_DIAG_STATS_MS) {
		return;
	}
	s_last_stat_ms = now;

	int8_t rssi = RCL_readRssi();
	const char *state = s_tx_running ? "TX" : (s_rx_running ? "RX" : "IDLE");
	if (rssi == LRF_RSSI_INVALID) {
		printf("[%s] stat %s rssi=n/a", chan_name(s_channel), state);
	} else {
		printf("[%s] stat %s rssi=%d", chan_name(s_channel), state, (int)rssi);
	}
	if (s_rssi_max == LRF_RSSI_INVALID) {
		printf(" max=n/a");
	} else {
		printf(" max=%d busy=%lu/%lu", (int)s_rssi_max,
		       (unsigned long)s_rssi_busy, (unsigned long)s_rssi_polls);
	}
	s_rssi_max = LRF_RSSI_INVALID;
	s_rssi_busy = s_rssi_polls = 0;

	static uint32_t l_ok, l_nok, l_ign, l_full, l_done, l_rx;
	uint32_t ok = s_ev_rx_ok, nok = s_ev_rx_nok, ign = s_ev_rx_ignored,
	         full = s_ev_rx_buffull, done = s_ev_rx_done, rx = s_rx_count;
	printf(" rx_ok=%lu crc_err=%lu ign=%lu full=%lu cmd_done=%lu rx=%lu"
	       " (tot rx=%lu ok=%lu nok=%lu st=0x%02X) tx sent=%lu fail=%lu st=0x%02X\n",
	       (unsigned long)(ok - l_ok), (unsigned long)(nok - l_nok),
	       (unsigned long)(ign - l_ign), (unsigned long)(full - l_full),
	       (unsigned long)(done - l_done), (unsigned long)(rx - l_rx),
	       (unsigned long)rx, (unsigned long)s_stats.nRxOk,
	       (unsigned long)s_stats.nRxNok, (unsigned)s_last_rx_status,
	       (unsigned long)s_tx_sent, (unsigned long)s_tx_fail, (unsigned)s_last_tx_status);
	l_ok = ok; l_nok = nok; l_ign = ign; l_full = full; l_done = done; l_rx = rx;
#endif
}

static void maybe_scan_hop(void)
{
#if SRR_SCAN
	/* The RX command ends by its hard-stop time every SRR_SCAN_MS; hop then. */
	if (s_rx_running || s_tx_running) {
		return;
	}
	s_scan_started_ms = app_millis();
	s_channel = (uint8_t)((s_channel + 1u) % CHAN_COUNT);
	printf("scan: -> %s\n", chan_name(s_channel));
#endif
}

static void poll_rssi(void)
{
#if SRR_DIAG_STATS
	if (!s_rx_running) {
		return;
	}
	int8_t r = RCL_readRssi();
	if (r == LRF_RSSI_INVALID) {
		return;
	}
	s_rssi_polls++;
	if (s_rssi_max == LRF_RSSI_INVALID || r > s_rssi_max) {
		s_rssi_max = r;
	}
	if (r > (int8_t)SRR_BUSY_DBM) {
		s_rssi_busy++;
	}
#endif
}

/* --------------------------------------------------------------- public */

int app_radio_init(void)
{
	RCL_init();
	s_rcl = RCL_open(&s_client, &LRF_config);
	if (s_rcl == NULL) {
		printf("app_radio: RCL_open failed\n");
		return -1;
	}

	/* RX command: keep PLL on between packets (faster ACK turnaround),
	 * stay in sync search after each packet, report RX events. */
	rclPacketRxCmdGenericRx.maxPktLen = RX_MAX_PKT;
	rclPacketRxCmdGenericRx.config.repeated = 1;
	rclPacketRxCmdGenericRx.config.fsOff = 0;
	rclPacketRxCmdGenericRx.config.discardRxPackets = 0;
	rclPacketRxCmdGenericRx.config.disableSyncB = 1;
	s_stats = RCL_StatsGeneric_DefaultRuntime();
	s_stats.config.activeUpdate = 1;
	s_stats.config.accumulate = 1;
	rclPacketRxCmdGenericRx.stats = &s_stats;
	rclPacketRxCmdGenericRx.common.runtime.callback = rx_callback;
	rclPacketRxCmdGenericRx.common.runtime.rclCallbackMask.value =
		RCL_EventLastCmdDone.value | RCL_EventRxEntryAvail.value;
	rclPacketRxCmdGenericRx.common.runtime.lrfCallbackMask.value =
		LRF_EventRxOk.value | LRF_EventRxNok.value |
		LRF_EventRxIgnored.value | LRF_EventRxBufFull.value;

	rclPacketTxCmdGenericTx.config.fsOff = 0;
	rclPacketTxCmdGenericTx.common.runtime.callback = tx_callback;
	rclPacketTxCmdGenericTx.common.runtime.rclCallbackMask.value =
		RCL_EventLastCmdDone.value | RCL_EventCmdStarted.value;
	rclPacketTxCmdGenericTx.common.runtime.lrfCallbackMask.value = 0;

	RCL_MultiBuffer_init(s_rx_mb, sizeof(s_rx_mb_words));

	printf("SRR radio: sync=0x%08lX ch=%s (0=red 2461.49 MHz, 1=blue 2471.49 MHz)\n",
	       (unsigned long)rclPacketRxCmdGenericRx.syncWordA, chan_name(s_channel));
	s_scan_started_ms = app_millis();
#if !SRR_TX_TEST
	start_rx();
#endif
	return 0;
}

void app_radio_process(void)
{
	maybe_send_ack();          /* first: the ACK window is ~1 ms */
	tx_watchdog();
	if (!s_rx_running && !s_tx_running) {
		maybe_tx_test();       /* TX in the gap between RX slots */
		maybe_scan_hop();
	}
#if !SRR_TX_TEST
	if (!s_rx_running && !s_tx_running) {
		start_rx();
	}
#endif
	if (s_report_pending) {
		print_report();
	}
	poll_rssi();
	maybe_print_stats();
}

uint8_t app_radio_channel(void)
{
	return s_channel;
}
