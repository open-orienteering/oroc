/*
 * SRR radio path on EFR32BG22 via Silicon Labs RAIL (2.x API).
 *
 * PHY comes from config/rail/radio_settings.radioconf (slc generates
 * autogen/rail_config.c). The PHY uses an 8-bit length header, so:
 *   - RX FIFO data = [LEN][payload...]           (CRC stripped by the packet engine)
 *   - TX FIFO data = [LEN][payload...]           (packet engine appends CRC)
 * which is exactly the CC2500 on-air layout minus preamble/sync/CRC.
 *
 * When SRR_ENABLE_ACK is 1 the ACK is queued and started from inside the RX
 * event before any printing, to stay within the ~1 ms window.
 */

#include "app_radio.h"
#include "app_config.h"
#include "srr.h"

#include "rail.h"
#include "rail_types.h"
#include "sl_rail_util_init.h"
#if SRR_BLE_TEST
#include "rail_ble.h"
#endif

#include <stdio.h>
#include <string.h>

#define CHAN_RED_IDX   0
#define CHAN_BLUE_IDX  1

/* Must match the channel_config_entry order in radio_settings.radioconf.
 * 2..22 = "blue_grid": RX tuned to blue + (-2.5 MHz .. +2.5 MHz) in 250 kHz
 * steps (receiver-tuning diagnostics with SRR_SCAN=1). */
static const char *const s_chan_names[] = {
	"RED", "BLUE",
	"B-2500k", "B-2250k", "B-2000k", "B-1750k", "B-1500k", "B-1250k", "B-1000k",
	"B-750k", "B-500k", "B-250k", "B+0k", "B+250k", "B+500k", "B+750k", "B+1000k",
	"B+1250k", "B+1500k", "B+1750k", "B+2000k", "B+2250k", "B+2500k",
};
#define CHAN_COUNT      ((uint8_t)(sizeof(s_chan_names) / sizeof(s_chan_names[0])))
#define SCAN_FIRST_CHAN 2u

static RAIL_Handle_t s_rail;
static uint8_t  s_channel = (SRR_START_CHANNEL < CHAN_COUNT) ? SRR_START_CHANNEL : CHAN_BLUE_IDX;
static uint32_t s_scan_started_ms;
static uint8_t  s_ack_seq;
static uint8_t  s_tx_buf[1u + SRR_MAX_PAYLOAD + 2u];   /* [len][payload][crc] */
static uint8_t  s_rx_buf[1u + SRR_MAX_PAYLOAD + 8u];
static volatile uint32_t s_rx_count;
static volatile uint32_t s_ack_count;
static volatile uint32_t s_err_count;
static volatile uint32_t s_tx_sent;
static volatile uint32_t s_tx_fail;
static volatile uint32_t s_ev_timing, s_ev_timing_lost, s_ev_preamble, s_ev_preamble_lost;
static volatile uint32_t s_ev_sync, s_ev_frame_err, s_ev_aborted, s_ev_overflow;
static uint32_t s_last_stat_ms;
static uint32_t s_last_tx_ms;
/* RSSI polled from the main loop between stat lines: peak and number of
 * polls above SRR_BUSY_DBM. Shows whether RF energy was present at all
 * while the event ladder stayed silent. */
static int16_t  s_rssi_max_q = RAIL_RSSI_INVALID;
static uint32_t s_rssi_busy, s_rssi_polls;
static volatile bool s_radio_started;

/* Deferred report filled in the RX event, printed from the main loop so the
 * event handler stays short. */
static volatile bool     s_report_pending;
static uint8_t           s_rep_data[sizeof(s_rx_buf)];
static uint16_t          s_rep_len;
static int8_t            s_rep_rssi;
static bool              s_rep_hw_crc_ok;
static bool              s_rep_acked;
static uint8_t           s_rep_channel;

uint32_t app_millis(void);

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

static void start_rx(void)
{
	RAIL_Status_t st = RAIL_StartRx(s_rail, s_channel, NULL);
	if (st != RAIL_STATUS_NO_ERROR) {
		s_err_count++;
	}
}

/* Queue [len][payload] and start TX on the current channel. */
static RAIL_Status_t tx_frame(const uint8_t *payload, uint8_t len)
{
	if (len > SRR_MAX_PAYLOAD) {
		return RAIL_STATUS_INVALID_PARAMETER;
	}
	s_tx_buf[0] = len;
	memcpy(&s_tx_buf[1], payload, len);
	uint16_t n = (uint16_t)(1u + len);
#if SRR_SW_CRC
	/* Radio CRC engine disabled: append CRC-16/CMS over [len][payload]
	 * ourselves (MSB first), exactly as decode_srr.py expects it. */
	uint16_t crc = srr_crc_over_frame(len, payload, len);
	s_tx_buf[n++] = (uint8_t)(crc >> 8);
	s_tx_buf[n++] = (uint8_t)(crc);
#endif
	RAIL_Idle(s_rail, RAIL_IDLE_ABORT, true);
	RAIL_WriteTxFifo(s_rail, s_tx_buf, n, true);
	return RAIL_StartTx(s_rail, s_channel, RAIL_TX_OPTION_ALT_PREAMBLE_LEN, NULL);
}

static void handle_rx_packet(void)
{
	RAIL_RxPacketInfo_t info;
	RAIL_RxPacketHandle_t pkt =
		RAIL_GetRxPacketInfo(s_rail, RAIL_RX_PACKET_HANDLE_NEWEST, &info);
	if (pkt == RAIL_RX_PACKET_HANDLE_INVALID) {
		return;
	}

	RAIL_RxPacketDetails_t details;
	memset(&details, 0, sizeof(details));
	RAIL_GetRxPacketDetails(s_rail, pkt, &details);

	uint16_t len = info.packetBytes;
	if (len > sizeof(s_rx_buf)) {
		len = sizeof(s_rx_buf);
	}
	RAIL_CopyRxPacket(s_rx_buf, &info);
	RAIL_ReleaseRxPacket(s_rail, pkt);

	bool hw_crc_ok = details.crcPassed;
	bool acked = false;

#if SRR_BLE_TEST
	(void)acked;
	s_rx_count++;
	if (!s_report_pending) {
		memcpy(s_rep_data, s_rx_buf, len);
		s_rep_len = len; s_rep_rssi = details.rssi; s_rep_hw_crc_ok = hw_crc_ok;
		s_rep_acked = false; s_rep_channel = s_channel; s_report_pending = true;
	}
	return;
#endif
	if (len >= 1) {
		uint8_t plen = s_rx_buf[0];
#if SRR_SW_CRC
		/* Frame is [len][payload][crc_hi][crc_lo]; the radio treated the CRC
		 * as two extra payload bytes (var_length_adjust=2). */
		if (plen + 3u <= len) {
			uint16_t want = srr_crc_over_frame(plen, &s_rx_buf[1], plen);
			uint16_t got  = (uint16_t)((s_rx_buf[1 + plen] << 8) | s_rx_buf[2 + plen]);
			hw_crc_ok = (want == got);
		} else {
			hw_crc_ok = false;
		}
#endif
		if (plen + 1u > len) {
			plen = (uint8_t)(len - 1u);
		}
		srr_frame_t frame;
		srr_decode(&s_rx_buf[1], plen, &frame);

#if SRR_ENABLE_ACK
		if (hw_crc_ok &&
		    (frame.kind == SRR_KIND_PASSIVE || frame.kind == SRR_KIND_ACTIVE)) {
			uint8_t ack[SRR_ACK_LEN];
			srr_build_ack(frame.link_id, s_ack_seq++, ack);
			if (tx_frame(ack, SRR_ACK_LEN) == RAIL_STATUS_NO_ERROR) {
				s_ack_count++;
				acked = true;
			} else {
				s_err_count++;
				start_rx();
			}
		}
#endif
	}

	s_rx_count++;

	/* Hand off to main loop for printing (drop if previous not yet printed). */
	if (!s_report_pending) {
		memcpy(s_rep_data, s_rx_buf, len);
		s_rep_len = len;
		s_rep_rssi = details.rssi;
		s_rep_hw_crc_ok = hw_crc_ok;
		s_rep_acked = acked;
		s_rep_channel = s_channel;
		s_report_pending = true;
	}
}

static void print_report(void)
{
	uint8_t  data[sizeof(s_rx_buf)];
	uint16_t len;
	int8_t   rssi;
	bool     hw_ok, acked;
	uint8_t  ch;

	/* snapshot */
	memcpy(data, s_rep_data, s_rep_len);
	len = s_rep_len; rssi = s_rep_rssi; hw_ok = s_rep_hw_crc_ok;
	acked = s_rep_acked; ch = s_rep_channel;
	s_report_pending = false;

	if (len == 0) {
		printf("[%s] empty packet\n", chan_name(ch));
		return;
	}
#if SRR_BLE_TEST
	/* BLE advertising PDU: [hdr][len][AdvA 6 B][AdvData...] */
	printf("[BLE37] adv rssi=%d crc=%s len=%u hdr=%02X:", (int)rssi, hw_ok ? "OK" : "FAIL",
	       (unsigned)len, data[0]);
	for (uint16_t i = 1; i < len && i < 20; i++) {
		printf(" %02X", data[i]);
	}
	printf("%s\n", len > 20 ? " ..." : "");
	return;
#endif
	uint8_t plen = data[0];
	if (plen + 1u > len) {
		plen = (uint8_t)(len - 1u);
	}
	const uint8_t *payload = &data[1];

	/* Software CRC over [len][payload] for comparison. The packet engine
	 * strips the received CRC, so we can only report the expected value;
	 * hw_crc tells whether the radio's CRC matched. */
	uint16_t sw_crc = srr_crc_over_frame(plen, payload, plen);

	srr_frame_t f;
	srr_decode(payload, plen, &f);

#if SRR_DUMP_RAW
	printf("[%s] RAW %u:", chan_name(ch), plen);
	for (uint8_t i = 0; i < plen; i++) {
		printf(" %02X", payload[i]);
	}
	if (plen + 3u <= len) {
		printf(" | %02X %02X", payload[plen], payload[plen + 1]);  /* trailing CRC bytes */
	}
	printf("\n");
#endif

	printf("[%s] %s | link=%lu rssi=%d %s=%s sw_crc=0x%04X%s",
	       chan_name(ch), kind_name(f.kind), (unsigned long)f.link_id,
	       (int)rssi, SRR_SW_CRC ? "crc" : "hw_crc", hw_ok ? "OK" : "FAIL",
	       sw_crc, acked ? " ACKED" : "");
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

static void maybe_tx_test(void)
{
#if SRR_TX_TEST
	uint32_t now = app_millis();
	if ((now - s_last_tx_ms) < SRR_TX_PERIOD_MS) {
		return;
	}
	s_last_tx_ms = now;
#if SRR_TX_ALTERNATE
	/* Like a real transmitter: alternate colours so a dongle on either hears us. */
	s_channel = (s_channel == CHAN_RED_IDX) ? CHAN_BLUE_IDX : CHAN_RED_IDX;
#endif

	uint8_t payload[SRR_MAX_PAYLOAD];
	size_t n = srr_build_synthetic_b7(SRR_TX_CARD, SRR_TX_MODE,
	                                  (uint16_t)((now / 1000u) % 43200u),
	                                  (uint8_t)((now / 4u) & 0xFFu),
	                                  payload, sizeof(payload));
	if (n == 0) {
		return;
	}
	RAIL_Status_t st = tx_frame(payload, (uint8_t)n);
	printf("[%s] TX test %u B st=%d card=%lu crc=0x%04X | sent#%lu fail#%lu\n",
	       chan_name(s_channel), (unsigned)n, (int)st,
	       (unsigned long)SRR_TX_CARD, srr_crc_over_frame((uint8_t)n, payload, n),
	       (unsigned long)s_tx_sent, (unsigned long)s_tx_fail);
#endif
}

/* Called from RAIL's event dispatcher (sl_rail_util_callbacks.c). */
void sl_rail_util_on_event(RAIL_Handle_t rail_handle, RAIL_Events_t events)
{
	/* Events (e.g. CAL_NEEDED) can arrive during sl_main_init(), before
	 * app_radio_init() ran. Adopt the handle RAIL gives us. */
	if (s_rail == NULL) {
		s_rail = rail_handle;
	}
	if (events & RAIL_EVENT_CAL_NEEDED) {
		RAIL_Calibrate(rail_handle, NULL, RAIL_CAL_ALL_PENDING);
	}
	if (!s_radio_started) {
		return;   /* not yet configured by app_radio_init(); ignore RX/TX events */
	}
	if (events & RAIL_EVENT_RX_PACKET_RECEIVED) {
		handle_rx_packet();
	}
	if (events & RAIL_EVENT_RX_TIMING_DETECT)   { s_ev_timing++; }
	if (events & RAIL_EVENT_RX_TIMING_LOST)     { s_ev_timing_lost++; }
	if (events & RAIL_EVENT_RX_PREAMBLE_DETECT) { s_ev_preamble++; }
	if (events & RAIL_EVENT_RX_PREAMBLE_LOST)   { s_ev_preamble_lost++; }
	if (events & RAIL_EVENT_RX_SYNC1_DETECT)    { s_ev_sync++; }
	if (events & RAIL_EVENT_RX_FRAME_ERROR)     { s_ev_frame_err++; s_err_count++; }
	if (events & RAIL_EVENT_RX_PACKET_ABORTED)  { s_ev_aborted++; s_err_count++; }
	if (events & RAIL_EVENT_RX_FIFO_OVERFLOW)   { s_ev_overflow++; s_err_count++; }
	if (events & RAIL_EVENT_TX_PACKET_SENT) {
		s_tx_sent++;
	}
	if (events & (RAIL_EVENT_TX_ABORTED | RAIL_EVENT_TX_BLOCKED | RAIL_EVENT_TX_UNDERFLOW)) {
		s_tx_fail++;
	}
	if (events & (RAIL_EVENT_TX_PACKET_SENT | RAIL_EVENT_TX_ABORTED |
	              RAIL_EVENT_TX_BLOCKED | RAIL_EVENT_TX_UNDERFLOW)) {
		/* Auto-transitions are configured TX->RX; make sure we are in RX. */
		start_rx();
	}
}

int app_radio_init(void)
{
	s_rail = sl_rail_util_get_handle(SL_RAIL_UTIL_HANDLE_INST0);
	if (s_rail == NULL) {
		printf("app_radio: no RAIL handle\n");
		return -1;
	}

#if SRR_IGNORE_CRC_ERRORS
	RAIL_ConfigRxOptions(s_rail, RAIL_RX_OPTION_IGNORE_CRC_ERRORS,
	                     RAIL_RX_OPTION_IGNORE_CRC_ERRORS);
#endif

	RAIL_SetTxFifo(s_rail, s_tx_buf, 0, sizeof(s_tx_buf));

	/* Diagnostic event ladder on top of what sl_rail_util_init enabled. */
	RAIL_Events_t diag = RAIL_EVENT_RX_TIMING_DETECT | RAIL_EVENT_RX_TIMING_LOST |
	                     RAIL_EVENT_RX_PREAMBLE_DETECT | RAIL_EVENT_RX_PREAMBLE_LOST |
	                     RAIL_EVENT_RX_SYNC1_DETECT | RAIL_EVENT_RX_FRAME_ERROR |
	                     RAIL_EVENT_RX_PACKET_ABORTED | RAIL_EVENT_RX_FIFO_OVERFLOW |
	                     RAIL_EVENT_RX_PACKET_RECEIVED | RAIL_EVENT_TX_PACKET_SENT |
	                     RAIL_EVENT_TX_ABORTED | RAIL_EVENT_TX_BLOCKED |
	                     RAIL_EVENT_TX_UNDERFLOW | RAIL_EVENT_CAL_NEEDED;
	RAIL_ConfigEvents(s_rail, diag, diag);

	/* The PHY is configured to *detect* a short preamble (see radioconf); on
	 * TX send the full 32 bits like a CC2500 (4 x 0xAA). */
	RAIL_SetTxAltPreambleLength(s_rail, 32);

#if SRR_BLE_TEST
	/* Receiver sanity check with Silabs' own golden PHY: BLE 1M Viterbi on
	 * advertising channel 37 (2402 MHz, physical channel 0). Any phone or
	 * laptop nearby provides packets. */
	RAIL_Status_t bst = RAIL_BLE_Init(s_rail);
	RAIL_Status_t pst = RAIL_BLE_ConfigPhy1MbpsViterbi(s_rail);
	RAIL_Status_t cst = RAIL_BLE_ConfigChannelRadioParams(s_rail, 0x555555u, 0x8E89BED6u, 37u, false);
	s_channel = 0;    /* physical channel 0 = 2402 MHz */
	printf("BLE test: init=%d phy=%d chan=%d -> RX on adv ch 37 (2402 MHz)\n",
	       (int)bst, (int)pst, (int)cst);
#endif

	printf("SRR radio: ch=%s (0=red 2461.49 MHz, 1=blue 2471.49 MHz)\n",
	       chan_name(s_channel));
	s_radio_started = true;
	start_rx();
	return 0;
}

static void maybe_print_stats(void)
{
#if SRR_DIAG_STATS
	uint32_t now = app_millis();
	if ((now - s_last_stat_ms) < SRR_DIAG_STATS_MS) {
		return;
	}
	s_last_stat_ms = now;
	int16_t rssi_q = RAIL_GetRssi(s_rail, false);   /* quarter-dBm, or RAIL_RSSI_INVALID */
	RAIL_RadioState_t rs = RAIL_GetRadioState(s_rail);
	const char *rsn = (rs & RAIL_RF_STATE_RX) ? ((rs & RAIL_RF_STATE_ACTIVE) ? "RX*" : "RX") :
	                  (rs & RAIL_RF_STATE_TX) ? "TX" : (rs == RAIL_RF_STATE_IDLE ? "IDLE" : "INACTIVE");
	if (rssi_q == RAIL_RSSI_INVALID) {
		printf("[%s] stat %s rssi=n/a", chan_name(s_channel), rsn);
	} else {
		printf("[%s] stat %s rssi=%d", chan_name(s_channel), rsn, (int)(rssi_q / 4));
	}
	if (s_rssi_max_q == RAIL_RSSI_INVALID) {
		printf(" max=n/a");
	} else {
		printf(" max=%d busy=%lu/%lu", (int)(s_rssi_max_q / 4),
		       (unsigned long)s_rssi_busy, (unsigned long)s_rssi_polls);
	}
	s_rssi_max_q = RAIL_RSSI_INVALID;
	s_rssi_busy = s_rssi_polls = 0;
	/* Per-interval deltas (easier to correlate with a punch than totals). */
	static uint32_t l_timing, l_timing_lost, l_pre, l_pre_lost, l_sync, l_ferr, l_abort, l_ovf, l_rx;
	uint32_t timing = s_ev_timing, timing_lost = s_ev_timing_lost, pre = s_ev_preamble,
	         pre_lost = s_ev_preamble_lost, sync = s_ev_sync, ferr = s_ev_frame_err,
	         abort = s_ev_aborted, ovf = s_ev_overflow, rx = s_rx_count;
	printf(" timing=%lu/%lu pre=%lu/%lu sync=%lu frame_err=%lu abort=%lu ovf=%lu rx=%lu (tot rx=%lu sync=%lu)\n",
	       (unsigned long)(timing - l_timing), (unsigned long)(timing_lost - l_timing_lost),
	       (unsigned long)(pre - l_pre), (unsigned long)(pre_lost - l_pre_lost),
	       (unsigned long)(sync - l_sync), (unsigned long)(ferr - l_ferr),
	       (unsigned long)(abort - l_abort), (unsigned long)(ovf - l_ovf),
	       (unsigned long)(rx - l_rx), (unsigned long)rx, (unsigned long)sync);
	l_timing = timing; l_timing_lost = timing_lost; l_pre = pre; l_pre_lost = pre_lost;
	l_sync = sync; l_ferr = ferr; l_abort = abort; l_ovf = ovf; l_rx = rx;
#endif
}

static void maybe_scan_hop(void)
{
#if SRR_SCAN
	uint32_t now = app_millis();
	if (s_channel < SCAN_FIRST_CHAN) {
		s_channel = SCAN_FIRST_CHAN;
		s_scan_started_ms = now;
		RAIL_Idle(s_rail, RAIL_IDLE_ABORT, true);
		start_rx();
		printf("scan: -> %s\n", chan_name(s_channel));
		return;
	}
	if ((now - s_scan_started_ms) < SRR_SCAN_MS) {
		return;
	}
	s_scan_started_ms = now;
	s_channel = (uint8_t)(s_channel + 1u);
	if (s_channel >= CHAN_COUNT) {
		s_channel = SCAN_FIRST_CHAN;
	}
	RAIL_Idle(s_rail, RAIL_IDLE_ABORT, true);
	start_rx();
	printf("scan: -> %s\n", chan_name(s_channel));
#endif
}

static void poll_rssi(void)
{
#if SRR_DIAG_STATS
	int16_t q = RAIL_GetRssi(s_rail, false);
	if (q == RAIL_RSSI_INVALID) {
		return;
	}
	s_rssi_polls++;
	if (s_rssi_max_q == RAIL_RSSI_INVALID || q > s_rssi_max_q) {
		s_rssi_max_q = q;
	}
	if (q > (int16_t)(SRR_BUSY_DBM * 4)) {
		s_rssi_busy++;
	}
#endif
}

void app_radio_process(void)
{
	if (s_report_pending) {
		print_report();
	}
	poll_rssi();
	maybe_tx_test();
	maybe_print_stats();
	maybe_scan_hop();
}

uint8_t app_radio_channel(void)
{
	return s_channel;
}
