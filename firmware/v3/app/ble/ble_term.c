/*
 * BLE terminal — see ble_term.h.
 *
 * Built on TI's BLEAppUtil framework (own pthread + mqueue) and the Data
 * Stream profile. Everything that touches the stack runs in the BLEAppUtil
 * task: other tasks only set flags / fill the TX ring and ask for a callback
 * via BLEAppUtil_invokeFunction().
 */
#include "ble_term.h"
#include "uart_mux.h"
#include "app_events.h"

/* ble_user_config.h must come before icall_ble_api.h (pulled in by
 * bleapputil_api.h), whose function-like macros clash with its prototypes. */
#include "ti/ble/stack_util/bcomdef.h"
#include "ti/ble/app_util/config/ble_user_config.h"
#include "ti/ble/stack_util/icall/app/icall.h"
#include "ti/ble/stack_util/health_toolkit/assert.h"
#include "ti_ble_config.h"
#include "ti/ble/app_util/framework/bleapputil_api.h"
#include "ti/ble/app_util/framework/bleapputil_timers.h"
#include <ti/ble/profiles/data_stream/data_stream_profile.h>

#include <FreeRTOS.h>
#include <task.h>
#include <ti/drivers/dpl/HwiP.h>

#include <stdio.h>
#include <string.h>
#include "SEGGER_RTT.h"

/* ---------- stack user config (what TI's main_freertos.c does) ---------- */
icall_userCfg_t user0Cfg = BLE_USER_CFG;

/* ---------- state ---------- */
static bool     s_enabled = true;          /* policy: may advertise */
static bool     s_advertising;             /* reported by adv events */
static bool     s_adv_pending;             /* start/stop in flight */
static uint16_t s_conn = LINKDB_CONNHANDLE_INVALID;
static bool     s_notify;                  /* client enabled Data Out notifications */
static uint16_t s_mtu = 23;
static uint8_t  s_adv_handle;
static uint8_t  s_addr[6];
static bool     s_stack_up;
static TaskHandle_t s_ble_task;

/* ---------- TX ring (console -> BLE) ---------- */
#define TX_CAP 512
static uint8_t  s_tx[TX_CAP];
static volatile uint16_t s_tx_head, s_tx_tail;   /* head = write */
static volatile bool s_flush_queued;
static BLEAppUtil_timerHandle s_retry_timer = BLEAPPUTIL_TIMER_INVALID_HANDLE;

static uint16_t tx_used(void)
{
	return (uint16_t)((s_tx_head - s_tx_tail + TX_CAP) % TX_CAP);
}

/* ---------- forward decls ---------- */
static void flush_cb(char *unused);
static void adv_apply_cb(char *unused);

/* ======================================================================
 * Output path (any task -> ring -> BLE task -> notifications)
 * ====================================================================== */
static bool in_isr(void)
{
	return (*(volatile uint32_t *)0xE000ED04u & 0x1FFu) != 0;   /* SCB->ICSR VECTACTIVE */
}

static void kick_flush(void)
{
	uintptr_t key = HwiP_disable();
	bool need = !s_flush_queued;
	if (need) {
		s_flush_queued = true;
	}
	HwiP_restore(key);
	if (need && BLEAppUtil_invokeFunction(flush_cb, NULL) != SUCCESS) {
		s_flush_queued = false;
	}
}

void ble_term_console_out(const void *buf, size_t n)
{
	if (!s_stack_up || !s_notify || s_conn == LINKDB_CONNHANDLE_INVALID || n == 0) {
		return;
	}
	const uint8_t *p = buf;
	bool may_block = !in_isr() && xTaskGetSchedulerState() == taskSCHEDULER_RUNNING &&
	                 xTaskGetCurrentTaskHandle() != s_ble_task;
	while (n > 0) {
		uintptr_t key = HwiP_disable();
		uint16_t room = (uint16_t)(TX_CAP - 1 - tx_used());
		size_t chunk = n < room ? n : room;
		for (size_t i = 0; i < chunk; i++) {
			s_tx[s_tx_head] = p[i];
			s_tx_head = (uint16_t)((s_tx_head + 1) % TX_CAP);
		}
		HwiP_restore(key);
		if (chunk > 0) {
			p += chunk;
			n -= chunk;
			continue;
		}
		if (!may_block) {
			break;                         /* drop rather than deadlock */
		}
		kick_flush();
		int waited = 0;
		while ((TX_CAP - 1 - tx_used()) == 0 && s_notify && waited < 500) {
			vTaskDelay(pdMS_TO_TICKS(5));
			waited += 5;
		}
		if ((TX_CAP - 1 - tx_used()) == 0) {
			break;                         /* link stalled: drop the rest */
		}
	}
	kick_flush();
}

static void retry_cb(BLEAppUtil_timerHandle h, BLEAppUtil_timerTermReason_e reason, void *d)
{
	(void)h; (void)d;
	s_retry_timer = BLEAPPUTIL_TIMER_INVALID_HANDLE;
	if (reason == BLEAPPUTIL_TIMER_TIMEOUT) {
		flush_cb(NULL);
	}
}

/* Runs in the BLEAppUtil task. */
static void flush_cb(char *unused)
{
	(void)unused;
	s_flush_queued = false;
	if (!s_notify || s_conn == LINKDB_CONNHANDLE_INVALID) {
		s_tx_tail = s_tx_head;                 /* nobody listening: discard */
		return;
	}
	uint8_t pkt[244];
	uint16_t max = (uint16_t)(s_mtu - 3);
	if (max > sizeof(pkt)) {
		max = sizeof(pkt);
	}
	int sent = 0;
	while (tx_used() > 0) {
		uint16_t n = tx_used();
		if (n > max) {
			n = max;
		}
		for (uint16_t i = 0; i < n; i++) {
			pkt[i] = s_tx[(s_tx_tail + i) % TX_CAP];
		}
		bStatus_t st = DSP_sendData(pkt, n);
		if (st != SUCCESS) {
			/* TX queue full (MAX_NUM_PDU) or similar: retry shortly. */
			if (s_retry_timer == BLEAPPUTIL_TIMER_INVALID_HANDLE) {
				s_retry_timer = BLEAppUtil_startTimer(retry_cb, 30, false, NULL);
			}
			return;
		}
		s_tx_tail = (uint16_t)((s_tx_tail + n) % TX_CAP);
		if (++sent >= 4) {
			/* Let the stack breathe; come back for the rest. */
			if (tx_used() > 0 && s_retry_timer == BLEAPPUTIL_TIMER_INVALID_HANDLE) {
				s_retry_timer = BLEAppUtil_startTimer(retry_cb, 15, false, NULL);
			}
			return;
		}
	}
}

/* ======================================================================
 * Input path (Data In write -> console line)
 * ====================================================================== */
static char s_rx_line[128];
static size_t s_rx_len;

static void ds_incoming_cb(uint16 connHandle, char *pValue, uint16 len)
{
	(void)connHandle;
	for (uint16 i = 0; i < len; i++) {
		char c = pValue[i];
		if (c == '\r' || c == '\n') {
			if (s_rx_len > 0) {
				console_inject_line(s_rx_line, s_rx_len);
				s_rx_len = 0;
			}
		} else if (c >= 32 && c < 127 && s_rx_len + 1 < sizeof(s_rx_line)) {
			s_rx_line[s_rx_len++] = c;
		}
	}
	/*
	 * Most phone terminals send a whole line per write; nRF Connect sends
	 * exactly what you typed, usually without a newline. Treat a write that
	 * does not end in CR/LF as a complete line too.
	 */
	if (s_rx_len > 0 && len > 0 && pValue[len - 1] != '\n' && pValue[len - 1] != '\r') {
		console_inject_line(s_rx_line, s_rx_len);
		s_rx_len = 0;
	}
}

static void ds_ccc_cb(uint16 connHandle, uint16 value)
{
	(void)connHandle;
	s_notify = (value == GATT_CLIENT_CFG_NOTIFY);
	printf("ble: notifications %s\n", s_notify ? "on (terminal live)" : "off");
	if (s_notify) {
		const char hello[] = "\noroc BLE terminal — type 'help'\n> ";
		ble_term_console_out(hello, sizeof(hello) - 1);
	}
}

static DSP_cb_t s_ds_cb = { ds_ccc_cb, ds_incoming_cb };

/* ======================================================================
 * GAP: advertising + connection
 * ====================================================================== */
static const BLEAppUtil_AdvInit_t s_adv_init = {
	.advDataLen      = sizeof(advData1),
	.advData         = advData1,
	.scanRespDataLen = sizeof(scanResData1),
	.scanRespData    = scanResData1,
	.advParam        = &advParams1,
};
static const BLEAppUtil_AdvStart_t s_adv_start = {
	.enableOptions       = GAP_ADV_ENABLE_OPTIONS_USE_MAX,
	.durationOrMaxEvents = 0,
};

static BLEAppUtil_timerHandle s_adv_retry = BLEAPPUTIL_TIMER_INVALID_HANDLE;
static void adv_retry_cb(BLEAppUtil_timerHandle h, BLEAppUtil_timerTermReason_e reason, void *d)
{
	(void)h; (void)d;
	s_adv_retry = BLEAPPUTIL_TIMER_INVALID_HANDLE;
	if (reason == BLEAPPUTIL_TIMER_TIMEOUT) {
		adv_apply_cb(NULL);
	}
}

/* Bring advertising in line with policy. BLE task only. */
static void adv_apply_cb(char *unused)
{
	(void)unused;
	if (!s_stack_up) {
		return;
	}
	bool want_adv = s_enabled && s_conn == LINKDB_CONNHANDLE_INVALID;
	if (!s_enabled && s_conn != LINKDB_CONNHANDLE_INVALID) {
		BLEAppUtil_disconnect(s_conn);
	}
	if (want_adv && !s_advertising && !s_adv_pending) {
		s_adv_pending = true;
		bStatus_t st = BLEAppUtil_advStart(s_adv_handle, &s_adv_start);
		if (st != SUCCESS) {
			s_adv_pending = false;
			printf("ble: advStart failed (0x%02x), retrying\n", (unsigned)st);
			if (s_adv_retry == BLEAPPUTIL_TIMER_INVALID_HANDLE) {
				s_adv_retry = BLEAppUtil_startTimer(adv_retry_cb, 500, false, NULL);
			}
		}
	} else if (!want_adv && s_advertising && !s_adv_pending) {
		s_adv_pending = true;
		bStatus_t st = BLEAppUtil_advStop(s_adv_handle);
		if (st != SUCCESS) {
			s_adv_pending = false;
			printf("ble: advStop failed (0x%02x)\n", (unsigned)st);
		}
	}
}

static void adv_event_handler(uint32 event, BLEAppUtil_msgHdr_t *pMsgData)
{
	(void)pMsgData;
	switch (event) {
	case BLEAPPUTIL_ADV_START_AFTER_ENABLE:
		s_advertising = true;
		s_adv_pending = false;
		break;
	case BLEAPPUTIL_ADV_END_AFTER_DISABLE:
		s_advertising = false;
		s_adv_pending = false;
		/*
		 * Legacy advertising also ends when a central connects, and that
		 * event can arrive before LINK_ESTABLISHED; re-applying now would
		 * try to restart advertising mid-connection (bleIncorrectMode).
		 * Reconcile a little later instead.
		 */
		if (s_adv_retry == BLEAPPUTIL_TIMER_INVALID_HANDLE) {
			s_adv_retry = BLEAppUtil_startTimer(adv_retry_cb, 200, false, NULL);
		}
		return;
	default:
		break;
	}
	adv_apply_cb(NULL);
}

static void conn_event_handler(uint32 event, BLEAppUtil_msgHdr_t *pMsgData)
{
	switch (event) {
	case BLEAPPUTIL_LINK_ESTABLISHED_EVENT: {
		gapEstLinkReqEvent_t *e = (gapEstLinkReqEvent_t *)pMsgData;
		s_conn = e->connectionHandle;
		s_notify = false;
		s_mtu = 23;
		s_advertising = false;                 /* legacy adv stops on connect */
		s_adv_pending = false;
		printf("ble: connected %s (heap %u)\n", BLEAppUtil_convertBdAddr2Str(e->devAddr),
		       (unsigned)xPortGetFreeHeapSize());
		break;
	}
	case BLEAPPUTIL_LINK_TERMINATED_EVENT: {
		gapTerminateLinkEvent_t *e = (gapTerminateLinkEvent_t *)pMsgData;
		printf("ble: disconnected (reason %u)\n", (unsigned)e->reason);
		s_conn = LINKDB_CONNHANDLE_INVALID;
		s_notify = false;
		s_tx_tail = s_tx_head;
		s_rx_len = 0;
		break;
	}
	case BLEAPPUTIL_LINK_PARAM_UPDATE_REQ_EVENT: {
		gapUpdateLinkParamReqEvent_t *req = (gapUpdateLinkParamReqEvent_t *)pMsgData;
		BLEAppUtil_paramUpdateRsp(req, TRUE);
		break;
	}
	default:
		break;
	}
	adv_apply_cb(NULL);
}

static void gatt_event_handler(uint32 event, BLEAppUtil_msgHdr_t *pMsgData)
{
	(void)event;
	gattMsgEvent_t *g = (gattMsgEvent_t *)pMsgData;
	if (g->method == ATT_MTU_UPDATED_EVENT) {
		s_mtu = g->msg.mtuEvt.MTU;
		printf("ble: MTU %u (heap %u)\n", (unsigned)s_mtu, (unsigned)xPortGetFreeHeapSize());
	}
}

static BLEAppUtil_EventHandler_t s_conn_handler = {
	.handlerType   = BLEAPPUTIL_GAP_CONN_TYPE,
	.pEventHandler = conn_event_handler,
	.eventMask     = BLEAPPUTIL_LINK_ESTABLISHED_EVENT |
	                 BLEAPPUTIL_LINK_TERMINATED_EVENT |
	                 BLEAPPUTIL_LINK_PARAM_UPDATE_REQ_EVENT,
};
static BLEAppUtil_EventHandler_t s_adv_handler = {
	.handlerType   = BLEAPPUTIL_GAP_ADV_TYPE,
	.pEventHandler = adv_event_handler,
	.eventMask     = BLEAPPUTIL_ADV_START_AFTER_ENABLE |
	                 BLEAPPUTIL_ADV_END_AFTER_DISABLE,
};
static BLEAppUtil_EventHandler_t s_gatt_handler = {
	.handlerType   = BLEAPPUTIL_GATT_TYPE,
	.pEventHandler = gatt_event_handler,
	.eventMask     = BLEAPPUTIL_ATT_MTU_UPDATED_EVENT,
};

/* ======================================================================
 * Stack bring-up
 * ====================================================================== */
static BLEAppUtil_GeneralParams_t s_params = {
	.taskPriority         = 1,
	.taskStackSize        = 1536,   /* bytes; our handlers printf */
	.profileRole          = (BLEAppUtil_Profile_Roles_e)(HOST_CONFIG),
	.addressMode          = DEFAULT_ADDRESS_MODE,
	.deviceNameAtt        = attDeviceName,
	.pDeviceRandomAddress = pRandomAddress,
};

static BLEAppUtil_PeriCentParams_t s_pc_params = {
	.connParamUpdateDecision = DEFAULT_PARAM_UPDATE_REQ_DECISION,
#ifdef GAP_BOND_MGR
	.gapBondParams = &gapBondParams,
#endif
};

static void critical_error(int32 code, void *info)
{
	(void)info;
	printf("ble: critical error %ld\n", (long)code);
}

static void stack_init_done(gapDeviceInitDoneEvent_t *ev)
{
	s_ble_task = xTaskGetCurrentTaskHandle();
	memcpy(s_addr, ev->devAddr, 6);

	DSP_start(&s_ds_cb);
	BLEAppUtil_registerEventHandler(&s_conn_handler);
	BLEAppUtil_registerEventHandler(&s_adv_handler);
	BLEAppUtil_registerEventHandler(&s_gatt_handler);
	BLEAppUtil_initAdvSet(&s_adv_handle, &s_adv_init);

	s_stack_up = true;
	printf("ble: up, addr %s, %s\n", BLEAppUtil_convertBdAddr2Str(s_addr),
	       s_enabled ? "advertising as 'oroc'" : "idle (ble on to advertise)");
	adv_apply_cb(NULL);
}

extern assertCback_t halAssertCback;

/* Stack asserts can fire from the LL (ISR context): RTT only, no printf. */
void AssertHandler(uint8 cause, uint8 sub)
{
	static const char hex[] = "0123456789ABCDEF";
	char msg[] = "BLE stack assert cause=0x00 sub=0x00";
	msg[25] = hex[cause >> 4]; msg[26] = hex[cause & 15];
	msg[34] = hex[sub >> 4];   msg[35] = hex[sub & 15];
	app_fatal(msg, NULL);      /* modem switch open, reset: no silent loop */
}

void ble_term_init(void)
{
	halAssertCback = (assertCback_t)AssertHandler;
	RegisterAssertCback(AssertHandler);
	user0Cfg.appServiceInfo->timerTickPeriod = ICall_getTickPeriod();
	user0Cfg.appServiceInfo->timerMaxMillisecond = ICall_getMaxMSecs();
	BLEAppUtil_init(critical_error, stack_init_done, &s_params, &s_pc_params);
}

/* ======================================================================
 * Control from other tasks
 * ====================================================================== */
void ble_term_set_enabled(bool on)
{
	s_enabled = on;
	if (s_stack_up) {
		BLEAppUtil_invokeFunction(adv_apply_cb, NULL);
	}
}

bool ble_term_enabled(void)
{
	return s_enabled;
}

bool ble_term_radio_busy(void)
{
	return s_stack_up && (s_advertising || s_adv_pending ||
	                      s_conn != LINKDB_CONNHANDLE_INVALID);
}

bool ble_term_connected(void)
{
	return s_conn != LINKDB_CONNHANDLE_INVALID;
}

void ble_term_print_status(void)
{
	if (!s_stack_up) {
		printf("ble: stack not up\n");
		return;
	}
	printf("ble: %s, %s%s%s, addr %s, mtu %u\n",
	       s_enabled ? "enabled" : "disabled",
	       s_conn != LINKDB_CONNHANDLE_INVALID ? "connected" :
	       (s_advertising ? "advertising" : "idle"),
	       s_adv_pending ? " (adv change pending)" : "",
	       s_notify ? " (terminal live)" : "",
	       BLEAppUtil_convertBdAddr2Str(s_addr), (unsigned)s_mtu);
}
