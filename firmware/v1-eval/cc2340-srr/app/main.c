/*
 * oroc_v1 CC2340R5 (U3, RF-BM-2340B1) SRR bring-up firmware.
 *
 * NoRTOS super-loop. Console over SEGGER RTT (printf -> _write -> RTT ch 0).
 */

#include "app_config.h"
#include "app_radio.h"

#include <NoRTOS.h>
#include <ti/drivers/Board.h>
#include <ti/drivers/Power.h>
#include <ti/drivers/dpl/ClockP.h>

#include "SEGGER_RTT.h"

#include <stdio.h>
#include <stdint.h>
#include <unistd.h>

uint32_t app_millis(void)
{
	/* ClockP tick period is in microseconds (nortos LPF3: 10 us). */
	uint64_t us = (uint64_t)ClockP_getSystemTicks64() * ClockP_getSystemTickPeriod();
	return (uint32_t)(us / 1000u);
}

/* newlib retarget: everything written to stdout/stderr goes to RTT channel 0.
 * The other syscalls are stubs so libnosys is not pulled in (and its "not
 * implemented" link warnings disappear). */
int _write(int fd, const void *buf, size_t n)
{
	(void)fd;
	SEGGER_RTT_Write(0, buf, n);
	return (int)n;
}
int _read(int fd, void *buf, size_t n)   { (void)fd; (void)buf; (void)n; return 0; }
int _close(int fd)                       { (void)fd; return -1; }
int _fstat(int fd, void *st)             { (void)fd; (void)st; return -1; }
int _isatty(int fd)                      { (void)fd; return 1; }
int _lseek(int fd, int off, int whence)  { (void)fd; (void)off; (void)whence; return 0; }
/* Tiny heap for newlib internals (printf keeps stdout unbuffered, see main). */
void *_sbrk(int incr)
{
	static uint8_t heap[1024];
	static size_t  used;
	if (incr < 0 || used + (size_t)incr > sizeof(heap)) {
		return (void *)-1;
	}
	void *p = &heap[used];
	used += (size_t)incr;
	return p;
}

int main(void)
{
	Board_init();
	NoRTOS_start();

	SEGGER_RTT_Init();
	setvbuf(stdout, NULL, _IONBF, 0);

	/* Diagnostic build: stay awake so RTT keeps working and the main loop
	 * polls RSSI continuously. (Standby would also be blocked by the
	 * repeated RX command anyway.) */
	Power_disablePolicy();

	printf("\n=== oroc CC2340R5 SRR bring-up ===\n");
	printf("ACK=%d RAW=%d TX_TEST=%d SCAN=%d CH=%s TX=%ddBm\n",
	       SRR_ENABLE_ACK, SRR_DUMP_RAW, SRR_TX_TEST, SRR_SCAN,
	       SRR_START_CHANNEL == 0 ? "RED" : "BLUE", SRR_TX_DBM);
	printf("Punch a SIAC / BSF8-SRR, or build with SRR_TX_TEST=1 and watch a dongle.\n");

	if (app_radio_init() != 0) {
		printf("radio init failed\n");
	}

	for (;;) {
		app_radio_process();
	}
}
