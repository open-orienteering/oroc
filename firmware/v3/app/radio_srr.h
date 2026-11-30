#ifndef OROC_RADIO_SRR_H
#define OROC_RADIO_SRR_H

#include <stdint.h>
#include <stdbool.h>

int  radio_srr_init(void);
void radio_srr_process(void);     /* call often from app task */

void radio_srr_start(void);
void radio_srr_stop(void);
bool radio_srr_running(void);
/* An RCL command (RX or TX) is currently submitted/running. */
bool radio_srr_busy(void);

void radio_srr_set_channel(uint8_t ch);   /* 0=red, 1=blue */
uint8_t radio_srr_channel(void);
void radio_srr_set_ack(bool enable);
bool radio_srr_ack(void);
void radio_srr_set_raw_dump(bool enable);  /* hex-dump every received frame */

void radio_srr_set_tx_test(bool enable);
void radio_srr_print_stats(void);

#endif /* OROC_RADIO_SRR_H */
