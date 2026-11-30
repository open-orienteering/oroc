/*
 * SRR radio on CC2340R5 via TI RCL — FreeRTOS port of the v1 app_radio.c.
 * ACK TX is scheduled AbsTime at sync+2400 us; RX uses repeated=0 in ACK mode.
 */
#include "radio_srr.h"
#include "app_events.h"
#include "config.h"
#include "srr.h"
#include "buzzer.h"
#include "punch_store.h"
#include "power.h"

#include <ti/drivers/RCL.h>
#include <ti/drivers/rcl/RCL_Scheduler.h>
#include <ti/drivers/rcl/commands/generic.h>
#include "rf_srr_config.h"

#include <FreeRTOS.h>
#include <task.h>
#include <stdio.h>
#include <string.h>

#define CHAN_RED_HZ    2461490914u
#define CHAN_BLUE_HZ   2471488474u
#define CHAN_RED_IDX   0
#define CHAN_BLUE_IDX  1
#define CHAN_COUNT     2

#define RX_MAX_PKT     (1u + SRR_MAX_PAYLOAD + 8u)
#define RX_MB_BYTES    512u
#define ACK_OFFSET_US  2400u

static const char *const s_chan_names[CHAN_COUNT] = { "RED", "BLUE" };
static const uint32_t     s_chan_hz[CHAN_COUNT]    = { CHAN_RED_HZ, CHAN_BLUE_HZ };

static RCL_Client       s_client;
static RCL_Handle       s_rcl;
static RCL_StatsGeneric s_stats;

static uint32_t         s_rx_mb_words[RCL_MultiBuffer_len_u32(RX_MB_BYTES)];
static RCL_MultiBuffer *s_rx_mb = (RCL_MultiBuffer *)s_rx_mb_words;
static uint32_t         s_tx_words[RCL_TxBuffer_len_u32(0, 1, SRR_MAX_PAYLOAD)];
static RCL_Buffer_TxBuffer *s_tx_buf = (RCL_Buffer_TxBuffer *)s_tx_words;

static uint8_t  s_channel;
static bool     s_ack_enable = true;
static bool     s_want_rx;
static bool     s_tx_test;
static uint32_t s_last_tx_ms;
static uint32_t s_last_stat_ms;

static volatile bool s_rx_running, s_tx_running;
static volatile uint32_t s_rx_count, s_ack_count, s_err_count;
static volatile uint32_t s_ev_rx_ok, s_ev_rx_nok, s_ev_rx_done;
static volatile uint16_t s_last_rx_status;

static volatile bool s_report_pending;
static bool          s_raw_dump;          /* `rx raw on`: hex of every frame */
static uint8_t       s_rep_data[RX_MAX_PKT];
static uint16_t      s_rep_len;
static int8_t        s_rep_rssi;
static uint8_t       s_rep_channel;

static volatile bool s_ack_pending;
static uint8_t       s_ack_payload[SRR_ACK_LEN];
static uint8_t       s_ack_seq;
static uint32_t      s_ack_pkt_ts;
static uint32_t      s_tx_abs_start;

static int8_t   s_rssi_max = LRF_RSSI_INVALID;
static uint32_t s_rssi_busy, s_rssi_polls;

static uint32_t millis(void)
{
	return xTaskGetTickCount() * portTICK_PERIOD_MS;
}

static const char *chan_name(uint8_t ch)
{
	return (ch < CHAN_COUNT) ? s_chan_names[ch] : "?";
}

static int tx_frame(const uint8_t *payload, uint8_t len);

static void rx_callback(RCL_Command *cmd, LRF_Events lrf, RCL_Events rcl)
{
	(void)cmd;
	if (lrf.rxOk)  { s_ev_rx_ok++; }
	if (lrf.rxNok) { s_ev_rx_nok++; s_err_count++; }

	if (rcl.rxEntryAvail) {
		RCL_Buffer_DataEntry *e;
		while ((e = RCL_MultiBuffer_RxEntry_get(&srrRxCmd.rxBuffers, NULL)) != NULL) {
			const uint8_t *pkt = &e->pad0 + e->numPad;
			uint16_t n = (uint16_t)(e->length - 1u - e->numPad);
			if (n > RX_MAX_PKT) n = RX_MAX_PKT;
			s_rx_count++;

			if (s_ack_enable && n >= 1 && !s_ack_pending) {
				uint8_t plen = pkt[0];
				if (plen + 1u <= n) {
					srr_frame_t f;
					srr_decode(&pkt[1], plen, &f);
					if (f.kind == SRR_KIND_PASSIVE || f.kind == SRR_KIND_ACTIVE) {
						srr_build_ack(f.link_id, s_ack_seq++, s_ack_payload);
						s_ack_pkt_ts = s_stats.lastTimestamp;
						s_ack_pending = true;
					}
				}
			}
			if (!s_report_pending) {
				memcpy(s_rep_data, pkt, n);
				s_rep_len = n;
				s_rep_rssi = s_stats.lastRssi;
				s_rep_channel = s_channel;
				s_report_pending = true;
			}
		}
		if (s_rx_mb->headIndex >= s_rx_mb->tailIndex) {
			RCL_MultiBuffer_clear(s_rx_mb);
		}
	}
	if (rcl.lastCmdDone) {
		s_ev_rx_done++;
		s_last_rx_status = (uint16_t)srrRxCmd.common.status;
		s_rx_running = false;
		if (s_ack_pending) {
			s_tx_abs_start = s_ack_pkt_ts + 4u * ACK_OFFSET_US;
			if (tx_frame(s_ack_payload, SRR_ACK_LEN) == 0) {
				s_ack_count++;
			} else {
				s_err_count++;
			}
			s_tx_abs_start = 0;
			s_ack_pending = false;
		}
	}
}

static void tx_callback(RCL_Command *cmd, LRF_Events lrf, RCL_Events rcl)
{
	(void)cmd; (void)lrf;
	if (rcl.lastCmdDone) {
		s_tx_running = false;
	}
}

static int tx_frame(const uint8_t *payload, uint8_t len)
{
	if (len > SRR_MAX_PAYLOAD || s_tx_running) {
		return -1;
	}
	if (s_rx_running) {
		return -3;
	}
	uint8_t *p = RCL_TxBuffer_init(s_tx_buf, 0, 1, len);
	p[0] = len;
	memcpy(&p[1], payload, len);

	srrTxCmd.txBuffers.head = NULL;
	srrTxCmd.txBuffers.tail = NULL;
	RCL_TxBuffer_put(&srrTxCmd.txBuffers, s_tx_buf);

	srrTxCmd.rfFrequency = s_chan_hz[s_channel];
	srrTxCmd.txPower.dBm = 5;
	srrTxCmd.txPower.fraction = 0;
	if (s_tx_abs_start != 0u) {
		srrTxCmd.common.scheduling = RCL_Schedule_AbsTime;
		srrTxCmd.common.allowDelay = true;
		srrTxCmd.common.timing.absStartTime = s_tx_abs_start;
	} else {
		srrTxCmd.common.scheduling = RCL_Schedule_Now;
	}
	srrTxCmd.common.status = RCL_CommandStatus_Idle;

	s_tx_running = true;
	RCL_CommandStatus st = RCL_Command_submit(s_rcl, &srrTxCmd);
	if (st >= RCL_CommandStatus_Finished) {
		s_tx_running = false;
		return -2;
	}
	return 0;
}

static void start_rx(void)
{
	if (!s_want_rx || s_rx_running || s_tx_running || s_tx_test) {
		return;
	}
	RCL_MultiBuffer_clear(s_rx_mb);
	srrRxCmd.rxBuffers.head = NULL;
	srrRxCmd.rxBuffers.tail = NULL;
	RCL_MultiBuffer_put(&srrRxCmd.rxBuffers, s_rx_mb);

	srrRxCmd.rfFrequency = s_chan_hz[s_channel];
	srrRxCmd.common.scheduling = RCL_Schedule_Now;
	srrRxCmd.common.timing.relGracefulStopTime = 0;
	srrRxCmd.common.timing.relHardStopTime = 0;
	srrRxCmd.config.repeated = s_ack_enable ? 0 : 1;

	s_rx_running = true;
	RCL_CommandStatus st = RCL_Command_submit(s_rcl, &srrRxCmd);
	if (st >= RCL_CommandStatus_Finished) {
		s_rx_running = false;
		s_err_count++;
		printf("RX submit failed: 0x%02X\n", (unsigned)st);
	}
}

static void print_report(void)
{
	uint8_t data[RX_MAX_PKT];
	uint16_t len = s_rep_len;
	int8_t rssi = s_rep_rssi;
	uint8_t ch = s_rep_channel;
	memcpy(data, s_rep_data, len);
	s_report_pending = false;

	if (len == 0) return;

	if (s_raw_dump) {
		/* Whole RCL buffer: [LEN] payload ... (+ CRC/status bytes if appended). */
		printf("raw(%u):", (unsigned)len);
		for (uint16_t i = 0; i < len; i++) {
			printf(" %02X", data[i]);
		}
		printf("\n");
	}

	uint8_t plen = data[0];
	const uint8_t *payload = &data[1];
	bool has_len = (plen + 1u == len) || (plen + 1u < len && plen >= 4);
	if (!has_len) {
		payload = data;
		plen = (uint8_t)len;
	} else if (plen + 1u > len) {
		plen = (uint8_t)(len - 1u);
	}

	srr_frame_t f;
	srr_decode(payload, plen, &f);

	const char *kind = (f.kind == SRR_KIND_PASSIVE) ? "PASSIVE" :
	                   (f.kind == SRR_KIND_ACTIVE)  ? "ACTIVE"  :
	                   (f.kind == SRR_KIND_ACK)     ? "ACK"     : "OTHER";

	printf("[%s] %s | link=%lu rssi=%d",
	       chan_name(ch), kind, (unsigned long)f.link_id, (int)rssi);
	if (f.kind == SRR_KIND_PASSIVE) {
		printf(" | station=%lu cn=%u card=%lu t=%02u:%02u:%02u",
		       (unsigned long)f.link_id, (unsigned)f.cn, (unsigned long)f.card,
		       (unsigned)(f.time_s / 3600u), (unsigned)((f.time_s % 3600u) / 60u),
		       (unsigned)(f.time_s % 60u));
	} else if (f.kind == SRR_KIND_ACTIVE) {
		printf(" | card=%lu mode=0x%02X t=%02u:%02u:%02u",
		       (unsigned long)f.card, f.mode,
		       (unsigned)(f.time_s / 3600u), (unsigned)((f.time_s % 3600u) / 60u),
		       (unsigned)(f.time_s % 60u));
	}
	printf(" | rx#%lu ack#%lu\n",
	       (unsigned long)s_rx_count, (unsigned long)s_ack_count);

	if (f.kind == SRR_KIND_PASSIVE || f.kind == SRR_KIND_ACTIVE) {
		if (config_get()->beep_enable) {
			buzzer_pattern(BUZZ_PUNCH);
		}
		punch_store_add(&f, rssi, ch);
		app_event_t ev = { .type = APP_EVT_PUNCH };
		ev.u.punch.frame = f;
		ev.u.punch.rssi = rssi;
		ev.u.punch.channel = ch;
		app_post_event(&ev);
	}
}

int radio_srr_init(void)
{
	const oroc_cfg_t *c = config_get();
	s_channel = (c->channel < CHAN_COUNT) ? c->channel : CHAN_BLUE_IDX;
	s_ack_enable = c->ack_enable != 0;

	RCL_init();
	s_rcl = RCL_open(&s_client, &SRR_LRF_config);
	if (s_rcl == NULL) {
		printf("radio: RCL_open failed\n");
		return -1;
	}

	srrRxCmd.maxPktLen = RX_MAX_PKT;
	srrRxCmd.config.repeated = 1;
	/*
	 * fsOff=1 (power the synth down when the op ends) is required: with
	 * fsOff=0 the generic PBE accepts OP_STOP but never raises opDone, so
	 * RCL_Command_stop() leaves the command Active forever and the radio
	 * can't be handed to the BLE stack. The ACK goes out 2.4 ms after the
	 * punch; synth lock is ~0.15 ms and RCL schedules it, so no cost.
	 */
	srrRxCmd.config.fsOff = 1;
	srrRxCmd.config.discardRxPackets = 0;
	srrRxCmd.config.disableSyncB = 1;
	s_stats = RCL_StatsGeneric_DefaultRuntime();
	s_stats.config.activeUpdate = 1;
	s_stats.config.accumulate = 1;
	srrRxCmd.stats = &s_stats;
	srrRxCmd.common.runtime.callback = rx_callback;
	srrRxCmd.common.runtime.rclCallbackMask.value =
		RCL_EventLastCmdDone.value | RCL_EventRxEntryAvail.value;
	srrRxCmd.common.runtime.lrfCallbackMask.value =
		LRF_EventRxOk.value | LRF_EventRxNok.value |
		LRF_EventRxIgnored.value | LRF_EventRxBufFull.value;

	srrTxCmd.config.fsOff = 1;
	srrTxCmd.common.runtime.callback = tx_callback;
	srrTxCmd.common.runtime.rclCallbackMask.value =
		RCL_EventLastCmdDone.value | RCL_EventCmdStarted.value;

	RCL_MultiBuffer_init(s_rx_mb, sizeof(s_rx_mb_words));
	printf("radio: SRR MSK250 ch=%s ack=%d\n", chan_name(s_channel), (int)s_ack_enable);
	return 0;
}

void radio_srr_start(void)
{
	s_want_rx = true;
	power_allow_standby(false);
	start_rx();
}

void radio_srr_stop(void)
{
	s_want_rx = false;
	/*
	 * RX never ends by itself (repeated with ack off, or waiting for sync
	 * with ack on) and the BLE stack needs the RCL back. A graceful stop
	 * only takes effect at a packet boundary, which never comes while the
	 * radio is in sync search — measured: still running 1 s later. Hard
	 * stop aborts immediately; rx_callback() then sees lastCmdDone and
	 * clears s_rx_running.
	 */
	if (s_rx_running) {
		RCL_CommandStatus st = RCL_Command_stop(&srrRxCmd.common, RCL_StopType_Hard);
		if (st < RCL_CommandStatus_Finished) {
			/* Normal: 0x39 HardStopApi synchronously. Anything else is news. */
			printf("radio: RX stop pending (status 0x%02X)\n", (unsigned)st);
		}
	}
}

bool radio_srr_running(void) { return s_want_rx; }
bool radio_srr_busy(void) { return s_rx_running || s_tx_running; }

void radio_srr_set_channel(uint8_t ch)
{
	if (ch < CHAN_COUNT) {
		s_channel = ch;
	}
}

uint8_t radio_srr_channel(void) { return s_channel; }

void radio_srr_set_ack(bool enable) { s_ack_enable = enable; }
bool radio_srr_ack(void) { return s_ack_enable; }
void radio_srr_set_raw_dump(bool enable) { s_raw_dump = enable; }

void radio_srr_set_tx_test(bool enable)
{
	s_tx_test = enable;
	if (enable) {
		s_want_rx = false;
	}
}

void radio_srr_print_stats(void)
{
	int8_t rssi = RCL_readRssi();
	printf("[%s] %s rssi=%d max=%d busy=%lu/%lu rx_ok=%lu crc_err=%lu rx=%lu ack=%lu st=0x%02X\n",
	       chan_name(s_channel),
	       s_tx_running ? "TX" : (s_rx_running ? "RX" : "IDLE"),
	       (rssi == LRF_RSSI_INVALID) ? 0 : (int)rssi,
	       (s_rssi_max == LRF_RSSI_INVALID) ? 0 : (int)s_rssi_max,
	       (unsigned long)s_rssi_busy, (unsigned long)s_rssi_polls,
	       (unsigned long)s_ev_rx_ok, (unsigned long)s_ev_rx_nok,
	       (unsigned long)s_rx_count, (unsigned long)s_ack_count,
	       (unsigned)srrRxCmd.common.status);
	s_rssi_max = LRF_RSSI_INVALID;
	s_rssi_busy = s_rssi_polls = 0;
}

void radio_srr_process(void)
{
	if (s_report_pending) {
		print_report();
	}

	if (s_tx_test && !s_tx_running && !s_rx_running) {
		uint32_t now = millis();
		if ((now - s_last_tx_ms) >= 2000u) {
			s_last_tx_ms = now;
			s_channel = (s_channel == CHAN_RED_IDX) ? CHAN_BLUE_IDX : CHAN_RED_IDX;
			uint8_t payload[SRR_MAX_PAYLOAD];
			size_t n = srr_build_synthetic_b7(8506707u, 0xB2u,
			                                  (uint16_t)((now / 1000u) % 43200u),
			                                  (uint8_t)((now / 4u) & 0xFFu),
			                                  payload, sizeof(payload));
			if (n) {
				int rc = tx_frame(payload, (uint8_t)n);
				printf("[%s] TX test %u B rc=%d\n", chan_name(s_channel), (unsigned)n, rc);
			}
		}
	}

	if (s_want_rx && !s_rx_running && !s_tx_running && !s_tx_test) {
		start_rx();
	}

	if (s_rx_running) {
		int8_t r = RCL_readRssi();
		if (r != LRF_RSSI_INVALID) {
			s_rssi_polls++;
			if (s_rssi_max == LRF_RSSI_INVALID || r > s_rssi_max) {
				s_rssi_max = r;
			}
			if (r > -85) {
				s_rssi_busy++;
			}
		}
	}

	uint32_t now = millis();
	if ((now - s_last_stat_ms) >= 2000u && s_want_rx) {
		s_last_stat_ms = now;
		radio_srr_print_stats();
	}
}
