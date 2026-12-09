#ifndef OROC_UART_MUX_H
#define OROC_UART_MUX_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

typedef enum {
	UART_MUX_USB = 0,
	UART_MUX_MODEM,
} uart_mux_t;

void uart_mux_init(void);
uart_mux_t uart_mux_get(void);

/* Switch pinmux + (re)open UART. While on MODEM, printf is buffered. */
int  uart_mux_set(uart_mux_t target);

/* Console I/O (USB UART when muxed there; always also mirrors to RTT and,
 * when a client is subscribed, the BLE terminal). */
void console_write(const void *buf, size_t n);
int  console_read(uint8_t *buf, size_t n, uint32_t timeout_ms);

/* Whole command lines from another transport (BLE). Executed by the console
 * task without local echo. */
bool console_inject_line(const char *s, size_t n);
bool console_take_injected_line(char *dst, size_t cap);

/*
 * UART_TX reaches the modem RXD through R30/R31 (4.7k/5.1k).  on = false: plain GPIO held low
 * (nothing flows into a module without supply).  on = true: idle high, and the UART function
 * while the mux is on MODEM.  modem.c switches it on once VDD_EXT is up and off before the
 * supply is cut; a mux change keeps the state that matches the modem.
 */
void uart_mux_modem_tx(bool on);

/* Modem session raw I/O (only valid while mux == MODEM). */
int  modem_uart_write(const void *buf, size_t n);
int  modem_uart_read(uint8_t *buf, size_t n, uint32_t timeout_ms);

/* Flush any printf buffered during a modem session back to USB. */
void uart_mux_flush_log(void);

#endif /* OROC_UART_MUX_H */
