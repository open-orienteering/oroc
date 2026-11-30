#ifndef APP_RADIO_H
#define APP_RADIO_H

#include <stdint.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Initialise RAIL, apply SRR PHY/channel config, start RX (or TX test loop). */
int app_radio_init(void);

/* Poll RAIL events; call from main loop. Handles RX → immediate ACK → RX. */
void app_radio_process(void);

/* Current channel index: 0=red, 1=blue. */
uint8_t app_radio_channel(void);

#ifdef __cplusplus
}
#endif

#endif /* APP_RADIO_H */
