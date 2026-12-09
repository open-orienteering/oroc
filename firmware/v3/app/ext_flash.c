#include "ext_flash.h"
#include "board.h"

#include <ti/drivers/GPIO.h>
#include <ti/drivers/SPI.h>
#include <FreeRTOS.h>
#include <task.h>
#include <stdio.h>
#include <string.h>

static bool s_ok;
static uint8_t s_jedec[3];

static bool xfer(SPI_Handle h, const uint8_t *tx, uint8_t *rx, size_t n)
{
	SPI_Transaction t;
	memset(&t, 0, sizeof(t));
	t.count = n;
	t.txBuf = (void *)tx;
	t.rxBuf = (void *)rx;
	GPIO_write(CONFIG_GPIO_FLASH_CS, 0);
	bool ok = SPI_transfer(h, &t);
	GPIO_write(CONFIG_GPIO_FLASH_CS, 1);
	return ok;
}

void ext_flash_init(void)
{
	GPIO_write(CONFIG_GPIO_FLASH_CS, 1);

	SPI_Params params;
	SPI_Params_init(&params);
	params.bitRate = 4000000u;
	params.dataSize = 8;
	params.frameFormat = SPI_POL0_PHA0;
	params.mode = SPI_CONTROLLER;
	params.transferMode = SPI_MODE_BLOCKING;

	SPI_Handle h = SPI_open(CONFIG_SPI_FLASH, &params);
	if (h == NULL) {
		printf("flash: SPI_open failed\n");
		return;
	}

	/* Release from Deep Power-Down in case of soft reset. */
	uint8_t wake = 0xABu;
	uint8_t dummy = 0;
	xfer(h, &wake, &dummy, 1);
	vTaskDelay(pdMS_TO_TICKS(1));

	/* Read JEDEC ID (0x9F). */
	uint8_t tx[4] = { 0x9Fu, 0, 0, 0 };
	uint8_t rx[4] = { 0 };
	if (xfer(h, tx, rx, 4)) {
		s_jedec[0] = rx[1];
		s_jedec[1] = rx[2];
		s_jedec[2] = rx[3];
		s_ok = (s_jedec[0] == OROC_FLASH_JEDEC_MFR &&
		        s_jedec[1] == OROC_FLASH_JEDEC_TYPE &&
		        s_jedec[2] == OROC_FLASH_JEDEC_CAP);
		printf("flash: JEDEC %02X %02X %02X (%s)\n",
		       s_jedec[0], s_jedec[1], s_jedec[2], s_ok ? "P25Q16H ok" : "unexpected");
	} else {
		printf("flash: SPI transfer failed\n");
	}

	/* Enter Deep Power-Down (0xB9) -> <1 uA standby until OTA staging is used. */
	uint8_t dpd = 0xB9u;
	xfer(h, &dpd, &dummy, 1);

	SPI_close(h);
	/* SPI_close() reverts SCLK/PICO/POCI to floating inputs; park them for <1 uA DPD standby. */
	GPIO_setConfig(CONFIG_GPIO_SPI_FLASH_SCLK, GPIO_CFG_OUT_STD | GPIO_CFG_OUT_LOW);
	GPIO_setConfig(CONFIG_GPIO_SPI_FLASH_PICO, GPIO_CFG_OUT_STD | GPIO_CFG_OUT_LOW);
	GPIO_setConfig(CONFIG_GPIO_SPI_FLASH_POCI, GPIO_CFG_IN_PD);
}

bool ext_flash_ok(void)
{
	return s_ok;
}

void ext_flash_jedec(uint8_t id[3])
{
	memcpy(id, s_jedec, 3);
}
