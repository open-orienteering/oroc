#include "uart_mux.h"
#include "board.h"
#include "modem.h"
#include "battery.h"

#include <ti/drivers/UART2.h>
#include <ti/drivers/GPIO.h>
#include <ti/drivers/gpio/GPIOLPF3.h>
#include <ti/drivers/Power.h>
#include <ti/drivers/power/PowerCC23X0.h>

#include "SEGGER_RTT.h"
#if OROC_BLE
#include "ble_term.h"
#endif

#include <FreeRTOS.h>
#include <semphr.h>
#include <task.h>

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

static UART2_Handle s_uart;
static uart_mux_t s_mux = UART_MUX_USB;
static volatile bool s_console_in_read;   /* console task is inside UART2_readTimeout() */

/*
 * One UART2 handle, several tasks: the console task reads/echoes, the app
 * task prints stat lines and runs modem sessions. Writes and mux switches
 * are serialised with a mutex. Reads are single-owner by construction:
 * the console task reads only while s_mux == USB, the app task only while
 * s_mux == MODEM, and uart_mux_set() hands over explicitly (see below).
 */
static SemaphoreHandle_t s_lock;

static void lock(void)
{
	if (s_lock && xTaskGetSchedulerState() == taskSCHEDULER_RUNNING) {
		xSemaphoreTake(s_lock, portMAX_DELAY);
	}
}

static void unlock(void)
{
	if (s_lock && xTaskGetSchedulerState() == taskSCHEDULER_RUNNING) {
		xSemaphoreGive(s_lock);
	}
}

#define LOG_CAP 768
static char s_log[LOG_CAP];
static size_t s_log_len;
static bool s_buffering;

/*
 * UART0 pin mux values for the DIOs used on oroc_v2 and v3 (SysConfig device data,
 * CC2340R5RKP): DIO20=TXD/DIO22=RXD are PFUNC2, DIO13=TXD/DIO12=RXD are PFUNC3.
 * (DIO20 PFUNC3 is UART0 *RXD*, so the two pairs must not share one value.)
 */
#define UART0_USB_PIN_MUX    GPIO_MUX_PORTCFG_PFUNC2
#define UART0_MODEM_PIN_MUX  GPIO_MUX_PORTCFG_PFUNC3

static UART2_Handle open_uart(void)
{
	UART2_Params params;
	UART2_Params_init(&params);
	params.baudRate = 115200;
	params.readMode = UART2_Mode_BLOCKING;
	params.writeMode = UART2_Mode_BLOCKING;
	params.readReturnMode = UART2_ReadReturnMode_PARTIAL;
	return UART2_open(CONFIG_UART_CONSOLE, &params);
}

static void apply_usb_pins(void)
{
	GPIO_setConfigAndMux(OROC_UART_USB_TX_DIO,
	                     GPIO_CFG_OUT_STD | GPIO_CFG_OUT_HIGH,
	                     UART0_USB_PIN_MUX);
	/*
	 * Pull-up on DIO22 (v3): the CH340K holds its TXD high only weakly
	 * (~75 k) and is diode-isolated when unpowered, so on battery the
	 * input would float without it. R12 is 100 ohm on v3, so the bridge still
	 * pulls the pin low against the pull-up. (v2 needed NO pull here: with
	 * the CP2102N behind R12 = 10 k a pull-up turned every host low into a
	 * half-level the UART never saw as a start bit.) The UART2 driver
	 * itself muxes this pin pull-less in UART2_open() and after every
	 * standby wake-up; see uart_mux_init() and usb_rx_wake_notify().
	 */
	GPIO_setConfigAndMux(OROC_UART_USB_RX_DIO,
	                     GPIO_CFG_IN_PU,
	                     UART0_USB_PIN_MUX);
	/*
	 * Park the modem UART pins: on oroc_v3, UART_TX drives the 4.7k/5.1k
	 * resistor divider (R30/R31) into A7683E RXD. Drive LOW when the modem
	 * is powered off so the divider draws 0 uA and never back-powers U7;
	 * drive HIGH (UART idle) only while the modem is on.
	 */
	GPIO_setConfig(OROC_UART_MODEM_TX_DIO,
	               GPIO_CFG_OUT_STD | ((modem_en_is_high() && modem_status()) ? GPIO_CFG_OUT_HIGH : GPIO_CFG_OUT_LOW));
	GPIO_setConfig(OROC_UART_MODEM_RX_DIO, GPIO_CFG_IN_NOPULL);
}

static void apply_modem_pins(void)
{
	/*
	 * TX only once the modem is up: a session takes the UART before it powers the modem,
	 * and an idle-high TX would feed the module through R30 for the whole start-up
	 * (~0.4 mA into its RXD protection, enough to disturb VDD_EXT / STATUS).
	 * modem_power_on() calls uart_mux_modem_tx(true) when STATUS shows VDD_EXT.
	 */
	if (modem_en_is_high() && modem_status()) {
		GPIO_setConfigAndMux(OROC_UART_MODEM_TX_DIO,
		                     GPIO_CFG_OUT_STD | GPIO_CFG_OUT_HIGH,
		                     UART0_MODEM_PIN_MUX);
	} else {
		GPIO_setConfig(OROC_UART_MODEM_TX_DIO, GPIO_CFG_OUT_STD | GPIO_CFG_OUT_LOW);
	}
	GPIO_setConfigAndMux(OROC_UART_MODEM_RX_DIO,
	                     GPIO_CFG_IN_PU,
	                     UART0_MODEM_PIN_MUX);
	/*
	 * Park the USB pins likewise (idle-high TX keeps the CH340K quiet; RX
	 * keeps its pull-up so it does not float while the bridge is unpowered).
	 */
	GPIO_setConfig(OROC_UART_USB_TX_DIO, GPIO_CFG_OUT_STD | GPIO_CFG_OUT_HIGH);
	GPIO_setConfig(OROC_UART_USB_RX_DIO, GPIO_CFG_IN_PU);
}

/*
 * The UART2 driver re-muxes its SysConfig pins (DIO20/22) on every wake-up
 * from standby (UART2LPF3_postNotifyFxn -> UART2LPF3_initIO), RX pull-less.
 * Put the DIO22 pull-up back. Registered after UART2_open(), so it runs
 * after the driver's own hook. Runs with interrupts disabled: no blocking.
 */
static Power_NotifyObj s_wake_notify;

static int_fast16_t usb_rx_wake_notify(uint_fast16_t eventType, uintptr_t eventArg, uintptr_t clientArg)
{
	(void)eventType;
	(void)eventArg;
	(void)clientArg;
	if (s_mux == UART_MUX_USB) {
		GPIO_setConfigAndMux(OROC_UART_USB_RX_DIO, GPIO_CFG_IN_PU, UART0_USB_PIN_MUX);
	}
	return Power_NOTIFYDONE;
}

void uart_mux_init(void)
{
	if (s_lock == NULL) {
		s_lock = xSemaphoreCreateMutex();
	}
	s_uart = open_uart();
	s_mux = UART_MUX_USB;
	s_buffering = false;
	s_log_len = 0;
	if (s_uart == NULL) {
		printf("uart_mux: UART2 open failed (RTT-only console)\n");
		return;
	}
	/* UART2_open() left DIO22 pull-less: add the pull-up (see apply_usb_pins()). */
	GPIO_setConfigAndMux(OROC_UART_USB_RX_DIO, GPIO_CFG_IN_PU, UART0_USB_PIN_MUX);
	Power_registerNotify(&s_wake_notify, PowerLPF3_AWAKE_STANDBY, usb_rx_wake_notify, 0);
}

uart_mux_t uart_mux_get(void) { return s_mux; }

void uart_mux_modem_tx(bool on)
{
	lock();
	if (!on) {
		GPIO_setConfig(OROC_UART_MODEM_TX_DIO, GPIO_CFG_OUT_STD | GPIO_CFG_OUT_LOW);
	} else if (s_mux == UART_MUX_MODEM) {
		GPIO_setConfigAndMux(OROC_UART_MODEM_TX_DIO,
		                     GPIO_CFG_OUT_STD | GPIO_CFG_OUT_HIGH,
		                     UART0_MODEM_PIN_MUX);
	} else {
		GPIO_setConfig(OROC_UART_MODEM_TX_DIO, GPIO_CFG_OUT_STD | GPIO_CFG_OUT_HIGH);
	}
	unlock();
}

static void flush_locked(void);

int uart_mux_set(uart_mux_t target)
{
	if (target == s_mux) {
		return 0;
	}
	lock();
	if (s_uart == NULL) {
		unlock();
		return -1;
	}
	/*
	 * The UART2 instance stays open for the lifetime of the firmware; only
	 * the DIO -> UART0 pin mux moves. Closing and reopening the driver from
	 * one task while another task was blocked in it left the console read
	 * stuck forever (2026-11-09), and it is not needed: UART0 does not care
	 * which DIOs it is routed to. (UART2LPF3_open() muxes the SysConfig pins
	 * DIO20/22 itself, which is why uart_mux_init() opens before anything.)
	 */
	s_mux = target;                 /* readers check this after waking */
	if (target == UART_MUX_MODEM) {
		s_buffering = true;
		/*
		 * UART2 allows one reader at a time and UART2_readCancel() clears
		 * readInUse before the cancelled task has actually left
		 * UART2_readTimeout(); if we started the modem read in that window
		 * the console task's wake-up path would clobber it. Wait until the
		 * console task has really returned (it runs at lower priority, so
		 * yield to it).
		 */
		do {
			UART2_readCancel(s_uart);
			if (!s_console_in_read) {
				break;
			}
			vTaskDelay(1);
		} while (true);
		/*
		 * console_read() keeps the receiver off while USB is unplugged.
		 * A modem session needs it on from here, as it always was: bytes
		 * are buffered between reads, and the driver's RX standby
		 * constraint keeps the MCU out of standby for the whole session.
		 */
		UART2_rxEnable(s_uart);
		UART2_flushRx(s_uart);      /* drop typed-ahead console bytes */
		apply_modem_pins();
	} else {
		UART2_flushRx(s_uart);      /* drop stray modem URC bytes */
		apply_usb_pins();
		s_buffering = false;
		flush_locked();
	}
	unlock();
	return 0;
}

/*
 * Lines injected by another transport (BLE terminal). The console task takes
 * them with console_take_injected_line() and runs them without echo.
 */
#define INJECT_SLOTS 2
#define INJECT_LINE  128
static char s_inject[INJECT_SLOTS][INJECT_LINE];
static volatile uint8_t s_inject_head, s_inject_tail;   /* head = next write */

bool console_inject_line(const char *s, size_t n)
{
	bool ok = false;
	if (n >= INJECT_LINE) {
		n = INJECT_LINE - 1;
	}
	lock();
	uint8_t next = (uint8_t)((s_inject_head + 1) % INJECT_SLOTS);
	if (next != s_inject_tail) {
		memcpy(s_inject[s_inject_head], s, n);
		s_inject[s_inject_head][n] = 0;
		s_inject_head = next;
		ok = true;
	}
	unlock();
	return ok;
}

bool console_take_injected_line(char *dst, size_t cap)
{
	bool ok = false;
	lock();
	if (s_inject_tail != s_inject_head) {
		strncpy(dst, s_inject[s_inject_tail], cap - 1);
		dst[cap - 1] = 0;
		s_inject_tail = (uint8_t)((s_inject_tail + 1) % INJECT_SLOTS);
		ok = true;
	}
	unlock();
	return ok;
}

void console_write(const void *buf, size_t n)
{
	SEGGER_RTT_Write(0, buf, n);
#if OROC_BLE
	ble_term_console_out(buf, n);
#endif
	lock();
	if (s_buffering) {
		size_t room = LOG_CAP - s_log_len;
		if (n > room) {
			n = room;
		}
		memcpy(&s_log[s_log_len], buf, n);
		s_log_len += n;
	} else if (s_uart != NULL && s_mux == UART_MUX_USB) {
		size_t wrote = 0;
		UART2_write(s_uart, buf, n, &wrote);
	}
	unlock();
}

int console_read(uint8_t *buf, size_t n, uint32_t timeout_ms)
{
	/* Prefer RTT (J-Link / v1) so a floating USB UART does not starve input. */
	int rtt = (int)SEGGER_RTT_Read(0, buf, n);
	if (rtt > 0) {
		return rtt;
	}
	if (s_uart == NULL || s_mux != UART_MUX_USB) {
		/* UART belongs to the modem session right now: idle, don't spin. */
		vTaskDelay(pdMS_TO_TICKS(timeout_ms ? timeout_ms : 10));
		return 0;
	}
	if (!battery_vbus_present()) {
		/*
		 * No USB host: keep the receiver off and just wait. UART2 holds a
		 * DISALLOW_STANDBY constraint from UART2_rxEnable() until
		 * UART2_rxDisable(), so reading here would keep the MCU out of
		 * standby for good. Done under the mux lock (and with s_mux
		 * re-checked) so it cannot switch RX off under a modem session
		 * that started meanwhile. UART2_readTimeout() enables RX again by
		 * itself once VBUS is back.
		 */
		lock();
		if (s_mux == UART_MUX_USB) {
			UART2_rxDisable(s_uart);
		}
		unlock();
		vTaskDelay(pdMS_TO_TICKS(timeout_ms ? timeout_ms : 10));
		return 0;
	}
	size_t got = 0;
	lock();
	if (s_mux != UART_MUX_USB) {
		unlock();
		vTaskDelay(pdMS_TO_TICKS(timeout_ms ? timeout_ms : 10));
		return 0;
	}
	s_console_in_read = true;
	unlock();
	UART2_readTimeout(s_uart, buf, n, &got, timeout_ms * 1000u);   /* ClockP tick = 1 us */
	s_console_in_read = false;
	if (got > 0 && s_mux == UART_MUX_USB) {
		return (int)got;
	}
	return 0;   /* cancelled by a mux switch, or bytes that belong to the modem */
}

int modem_uart_write(const void *buf, size_t n)
{
	if (s_uart == NULL || s_mux != UART_MUX_MODEM) {
		return -1;
	}
	size_t wrote = 0;
	if (UART2_write(s_uart, buf, n, &wrote) != UART2_STATUS_SUCCESS) {
		return -1;
	}
	return (int)wrote;
}

int modem_uart_read(uint8_t *buf, size_t n, uint32_t timeout_ms)
{
	if (s_uart == NULL || s_mux != UART_MUX_MODEM) {
		return -1;
	}
	size_t got = 0;
	UART2_readTimeout(s_uart, buf, n, &got, timeout_ms * 1000u);
	return (int)got;
}

static void flush_locked(void)
{
	if (s_log_len == 0) {
		return;
	}
	if (s_uart != NULL && s_mux == UART_MUX_USB) {
		size_t wrote = 0;
		UART2_write(s_uart, s_log, s_log_len, &wrote);
	}
	/* RTT already saw every line live in console_write(). */
	s_log_len = 0;
}

void uart_mux_flush_log(void)
{
	lock();
	flush_locked();
	unlock();
}

/*
 * printf family: format into a stack buffer and hand it to console_write.
 * Defining these here keeps the TI RTS stdio layer (FILE table, CIO buffer,
 * tmpnam table, device table: ~800 B of .bss) out of the image entirely;
 * RAM is the tightest resource on this part. Lines longer than the buffer
 * are truncated with a marker — keep single printf calls short.
 */
int vprintf(const char *fmt, va_list ap)
{
	char buf[160];
	int n = vsnprintf(buf, sizeof(buf), fmt, ap);
	if (n < 0) {
		return n;
	}
	if ((size_t)n >= sizeof(buf)) {
		memcpy(buf + sizeof(buf) - 5, "...\n", 5);
		n = (int)sizeof(buf) - 1;
	}
	console_write(buf, (size_t)n);
	return n;
}

int printf(const char *fmt, ...)
{
	va_list ap;
	va_start(ap, fmt);
	int n = vprintf(fmt, ap);
	va_end(ap);
	return n;
}

int puts(const char *s)                 /* clang lowers printf("...\n") to puts */
{
	size_t n = strlen(s);
	console_write(s, n);
	console_write("\n", 1);
	return (int)n + 1;
}

int putchar(int c)
{
	char ch = (char)c;
	console_write(&ch, 1);
	return c;
}

/*
 * TI Arm Clang RTS: anything still reaching the "HOST" (CIO) device would hit
 * a BKPT-based hook — a HardFault without CCS. Keep this override as a net.
 */
int HOSTwrite(int dev_fd, const char *buf, unsigned count)
{
	(void)dev_fd;
	console_write(buf, count);
	return (int)count;
}

/* newlib-style hooks (harmless under TI RTS, used if the RTS is swapped). */
int _write(int fd, const void *buf, size_t n)
{
	(void)fd;
	console_write(buf, n);
	return (int)n;
}
int _read(int fd, void *buf, size_t n)   { (void)fd; (void)buf; (void)n; return 0; }
int _close(int fd)                       { (void)fd; return -1; }
int _fstat(int fd, void *st)             { (void)fd; (void)st; return -1; }
int _isatty(int fd)                      { (void)fd; return 1; }
int _lseek(int fd, int off, int whence)  { (void)fd; (void)off; (void)whence; return 0; }
