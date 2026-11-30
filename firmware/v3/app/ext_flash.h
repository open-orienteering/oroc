#ifndef OROC_EXT_FLASH_H
#define OROC_EXT_FLASH_H

#include <stdbool.h>
#include <stdint.h>

/* Probe P25Q16H 2 MB SPI NOR flash on SPI0 and place it in <1 uA Deep Power-Down. */
void ext_flash_init(void);
bool ext_flash_ok(void);
void ext_flash_jedec(uint8_t id[3]);

#endif /* OROC_EXT_FLASH_H */
