#ifndef APP_RADIO_H
#define APP_RADIO_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Open RCL, configure the SRR PHY commands and start receiving. 0 on success. */
int app_radio_init(void);

/* Call from the main loop: prints deferred reports, restarts RX, stats, TX test. */
void app_radio_process(void);

uint8_t app_radio_channel(void);

/* Milliseconds since boot (provided by main.c). */
uint32_t app_millis(void);

#ifdef __cplusplus
}
#endif

#endif /* APP_RADIO_H */
