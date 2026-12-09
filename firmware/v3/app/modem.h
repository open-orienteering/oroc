#ifndef OROC_MODEM_H
#define OROC_MODEM_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

void modem_boot_hold(void);       /* main(), before the scheduler: keep a running modem powered through an MCU reset */
void modem_init(void);            /* app task: shut down / discharge VBAT_MODEM (blocks 0.7 s, longer if it was running) */
void modem_poll(void);            /* app loop: releases MODEM_DISCH after the off time */
bool modem_status(void);          /* VDD_EXT active-low sense = powered on */
bool modem_en_is_high(void);      /* true while MODEM_EN load switch is commanded on */
int  modem_power_on(void);        /* PWRKEY pulse; wait for STATUS */
int  modem_power_off(void);

/* Full attach + optional UDP send. Borrows UART (mux to modem). */
int  modem_selftest(void);        /* power on, ATI, power off */
int  modem_test_attach(void);     /* attach script, print results, power off */
int  modem_send_punch(void);      /* attach + UDP JSON of latest punch */

/* Single AT command while already powered / muxed. */
int  modem_at(const char *cmd, char *resp, size_t resp_cap, uint32_t timeout_ms);

/* Console 'modem on|off|at' — executed in the app task (the only task that
 * may switch the UART mux). The console stores the AT text, then posts. */
void modem_console_on(void);      /* power on, UART back to USB */
void modem_console_off(void);
int  modem_console_at_set(const char *cmd);   /* -1 if one is still pending */
void modem_console_at_exec(void);             /* mux→modem, run, mux→USB, print */

/* 'modem dns [name] [server]': attach if needed, UDP DNS A query, print the
 * answer + RTT. Leaves the modem powered and the PDP context up (off if it never answered AT). */
int  modem_console_dns_set(const char *name, const char *server);
void modem_console_dns_exec(void);

/* 'modem scan [eu] [watch [s]]' / 'modem scan stop': discover visible
 * LTE operators via AT+COPS=?, register on each to read RSRP/RSRQ/RSSI
 * via AT+CPSI?, print a summary, and restore AT+COPS=0. */
int  modem_console_scan_set(bool eu_bands, bool watch, uint32_t interval_s);
void modem_console_scan_stop(void);
void modem_console_scan_exec(void);

#endif /* OROC_MODEM_H */
