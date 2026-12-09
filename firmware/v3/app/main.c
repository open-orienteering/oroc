/*
 * oroc_v3 firmware — FreeRTOS entry.
 *
 * Tasks:
 *   app      — state machine + radio process + sensor poll
 *   console  — USB/RTT command line
 */
#include "board.h"
#include "uart_mux.h"
#include "config.h"
#include "power.h"
#include "radio_srr.h"
#include "buzzer.h"
#include "accel.h"
#include "hall.h"
#include "battery.h"
#include "modem.h"
#include "ext_flash.h"
#include "punch_store.h"
#include "app_state.h"
#include "app_events.h"
#include "console.h"
#if OROC_BLE
#include "ble_term.h"
#endif

#include <ti/drivers/Board.h>
#include <ti/drivers/GPIO.h>
#include <ti/drivers/Power.h>
#include <ti/drivers/ADC.h>
#include <ti/drivers/PWM.h>
#include <ti/drivers/I2C.h>
#include <ti/drivers/SPI.h>
#include <ti/drivers/NVS.h>
#include <ti/devices/DeviceFamily.h>
#include DeviceFamily_constructPath(driverlib/interrupt.h)
#include DeviceFamily_constructPath(driverlib/pmctl.h)
#include DeviceFamily_constructPath(inc/hw_ints.h)

#include <FreeRTOS.h>
#include <task.h>
#include <queue.h>

#include "SEGGER_RTT.h"

#include <stdio.h>
#include <string.h>

#define APP_QUEUE_LEN 16

static QueueHandle_t s_app_q;
void hard_fault_handler(void);

bool app_post_event(const app_event_t *ev)
{
	if (s_app_q == NULL || ev == NULL) {
		return false;
	}
	return xQueueSend(s_app_q, ev, 0) == pdTRUE;
}

bool app_post_event_from_isr(const app_event_t *ev)
{
	BaseType_t woken = pdFALSE;
	if (s_app_q == NULL || ev == NULL) {
		return false;
	}
	bool ok = xQueueSendFromISR(s_app_q, ev, &woken) == pdTRUE;
	portYIELD_FROM_ISR(woken);
	return ok;
}

static void vbus_irq(uint_least8_t index)
{
	(void)index;
	app_event_t ev = { .type = APP_EVT_VBUS };
	ev.u.vbus.connected = battery_vbus_present();
	app_post_event_from_isr(&ev);
}

static void app_task(void *arg)
{
	(void)arg;
	app_event_t ev;

	printf("\n=== oroc_v3 firmware (FreeRTOS + SRR + A7683E) ===\n");
	config_init();
	punch_store_init();
	power_init();
	buzzer_init();
	battery_init();
	hall_init();
	accel_init();
	ext_flash_init();
	modem_init();
#if !defined(OROC_NO_SRR)
	if (radio_srr_init() != 0) {
		printf("radio init failed\n");
	}
#endif

	GPIO_setCallback(CONFIG_GPIO_VBUS_DET, vbus_irq);
	GPIO_enableInt(CONFIG_GPIO_VBUS_DET);

	buzzer_pattern(BUZZ_BOOT);
	app_state_init();
	printf("> ");

	for (;;) {
		if (xQueueReceive(s_app_q, &ev, pdMS_TO_TICKS(20)) == pdTRUE) {
			app_state_handle(&ev);
		}
		radio_srr_process();
		accel_poll();
		hall_poll();
		power_rx_expired();
		modem_poll();
	}
}

int main(void)
{
	Board_init();   /* Power_init + GPIO_init only */
	modem_boot_hold();   /* first thing: Q11 opens ~100 ms after a reset released MODEM_EN */
	/* TI drivers whose *_open() refuses until *_init() has run. */
	ADC_init();
	PWM_init();
	I2C_init();
	SPI_init();
	NVS_init();
	SEGGER_RTT_Init();
	IntRegister(INT_HARD_FAULT, hard_fault_handler);   /* RAM vector table */

	uart_mux_init();

	s_app_q = xQueueCreate(APP_QUEUE_LEN, sizeof(app_event_t));
	if (s_app_q == NULL) {
		app_fatal("init", "event queue");
	}

	BaseType_t ok;
	/* Stacks come from FreeRTOS heap (see oroc_fw.syscfg heapSize). */
	ok = xTaskCreate(app_task, "app", 640, NULL, 2, NULL);        /* words; see `mem` */
	if (ok != pdPASS) {
		app_fatal("init", "app task");
	}
	ok = xTaskCreate(console_task, "console", 512, NULL, 1, NULL);
	if (ok != pdPASS) {
		app_fatal("init", "console task");
	}
#if OROC_BLE && !defined(OROC_NO_BLE_INIT)
	/* BLE stack task + BLEAppUtil task (pthreads, started with the scheduler). */
	ble_term_init();
#endif

	vTaskStartScheduler();
	return 0;
}

/*
 * Fatal hooks: may run from any context (ISR, scheduler), so no printf and
 * no mutex — RTT only. The stack-trace lives in the debugger; this just
 * says which wall we hit.
 *
 * There is no watchdog, so a fatal error must not end in a silent loop with the
 * modem supply switched on: open the modem switch, leave the text in the RTT
 * buffer for about half a second, then reset.  The next boot discharges
 * VBAT_MODEM (modem_init()).  Build with -DOROC_HALT_ON_FATAL to stop here
 * instead when a debugger is attached.
 */
void app_fatal(const char *what, const char *detail)
{
	taskDISABLE_INTERRUPTS();
	/* Plain register writes (GPIOLPF3.c): buzzer pin and modem RXD feed low, whatever the timer / UART do. */
	GPIO_setConfig(CONFIG_GPIO_LGPTIMER_0_CH2, GPIO_CFG_OUT_STD | GPIO_CFG_OUT_LOW);
	GPIO_setConfig(OROC_UART_MODEM_TX_DIO, GPIO_CFG_OUT_STD | GPIO_CFG_OUT_LOW);
	GPIO_write(CONFIG_GPIO_MODEM_PWRKEY, 0);
	GPIO_write(CONFIG_GPIO_MODEM_DISCH, 0);
	GPIO_write(CONFIG_GPIO_MODEM_EN, 0);
	SEGGER_RTT_WriteString(0, "\n!!! ");
	SEGGER_RTT_WriteString(0, what);
	if (detail) {
		SEGGER_RTT_WriteString(0, ": ");
		SEGGER_RTT_WriteString(0, detail);
	}
	SEGGER_RTT_WriteString(0, "\n");
#if defined(OROC_HALT_ON_FATAL)
	for (;;) {}
#else
	for (volatile uint32_t i = 0; i < 2000000u; i++) {}
	PMCTLResetSystem();
	for (;;) {}
#endif
}

/*
 * Not fatal: the BLE stack probes the heap (ICall_malloc) and copes with NULL
 * (bleMemAllocError -> caller retries), so just count it. `mem` reports it;
 * the app's own allocations happen at init and are checked there.
 */
volatile uint32_t g_malloc_failures;
void vApplicationMallocFailedHook(void)
{
	g_malloc_failures++;
}

void vApplicationStackOverflowHook(TaskHandle_t t, char *name)
{
	(void)t;
	app_fatal("stack overflow", name ? name : "?");
}

void hard_fault_handler(void)
{
	app_fatal("HardFault", NULL);
}
