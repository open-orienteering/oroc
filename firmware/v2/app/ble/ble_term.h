#ifndef OROC_BLE_TERM_H
#define OROC_BLE_TERM_H

/*
 * BLE terminal: peripheral advertising "oroc" with TI's Data Stream service
 * (UUID F000C0C0-0451-4000-B000-000000000000). Lines written to the Data In
 * characteristic are executed as console commands; everything the console
 * prints is sent back as notifications on Data Out (when the client has
 * enabled them). Works with nRF Connect, Serial Bluetooth Terminal, or any
 * generic GATT tool; also from a PC (bleak / bluetoothctl).
 *
 * The BLE controller and the SRR proprietary RX share one RCL, and RCL does
 * not preempt without DMM — so BLE is only allowed while the app is not in
 * RX mode. app_enter_rx() calls ble_term_set_enabled(false) (and waits for the
 * radio to be released) before starting SRR RX; app_leave_rx() re-enables it.
 */

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

/* Called once from main() before vTaskStartScheduler(). Creates the BLE
 * app-util task and the stack task. */
void ble_term_init(void);

/* Advertising on/off (policy + immediate effect). Disabling also drops an
 * active connection. Returns once the request is queued; use
 * ble_term_radio_busy() to wait for the radio to be released. */
void ble_term_set_enabled(bool on);
bool ble_term_enabled(void);

/* True while the BLE stack may be using the radio (advertising, connected,
 * or a stop/disconnect is still in flight). */
bool ble_term_radio_busy(void);
bool ble_term_connected(void);

/* Output path: called from console_write() for every byte the console
 * prints. Non-blocking-ish (bounded wait when a client is subscribed). */
void ble_term_console_out(const void *buf, size_t n);

/* Console: "ble" status print. */
void ble_term_print_status(void);

#endif /* OROC_BLE_TERM_H */
