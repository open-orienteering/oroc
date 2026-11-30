/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * oroc_v1 low-power test.
 *
 * Two modes selectable at build time:
 *   - SLEEP_MODE_IDLE (default): drive MAGPIO0 LOW (LNA off), then leave the
 *     SoC in System ON IDLE (CPU in WFI). GPIO state is retained, so the LNA
 *     stays disabled. Expected current: ~500 uA – 2 mA depending on peripherals.
 *   - SLEEP_MODE_OFF: call sys_poweroff() to enter true System OFF. nRF9160
 *     alone drops to ~3 uA, BUT on this oroc rev the GPIO controller powers
 *     down and MAGPIO0 floats high, enabling the GPS LNA U2 (~3 mA). Fix in
 *     v2 hardware: 100 kOhm pull-down on MAGPIO0 to GND.
 *
 * Keeps a 10 s window after boot with the console alive before sleeping, so
 * you can re-flash without having to power-cycle every time. Watch RTT with
 * ./log.sh during this window to confirm boot.
 *
 * Build:
 *   ./build.sh                                  # SLEEP_MODE_IDLE
 *   EXTRA_CFLAGS=-DSLEEP_MODE_OFF=1 ./build.sh  # SLEEP_MODE_OFF
 *
 * MAGPIO0 = P0.16 on the nRF9160 (SiP pad 55).
 */

#include <zephyr/device.h>
#include <zephyr/devicetree.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/pm/device.h>
#include <zephyr/sys/poweroff.h>

LOG_MODULE_REGISTER(oroc, LOG_LEVEL_INF);

#define MAGPIO0_NODE DT_NODELABEL(gpio0)
#define MAGPIO0_PIN  16

#define FLASH_WINDOW_MS 10000

int main(void)
{
	const struct device *gpio0 = DEVICE_DT_GET(MAGPIO0_NODE);
#if defined(SLEEP_MODE_OFF)
	const struct device *cons = DEVICE_DT_GET(DT_CHOSEN(zephyr_console));
#endif
	int rc;

	if (device_is_ready(gpio0)) {
		rc = gpio_pin_configure(gpio0, MAGPIO0_PIN,
					GPIO_OUTPUT_INACTIVE | GPIO_PULL_DOWN);
		if (rc < 0) {
			LOG_ERR("MAGPIO0 configure failed (%d)", rc);
		}
	} else {
		LOG_ERR("gpio0 not ready");
	}

	LOG_INF("oroc: MAGPIO0=LOW, %d s flashing window before sleep", FLASH_WINDOW_MS / 1000);
	k_sleep(K_MSEC(FLASH_WINDOW_MS));

#if defined(SLEEP_MODE_OFF)
	LOG_INF("oroc: entering System OFF (deep sleep, GPIO lost)");
	k_sleep(K_MSEC(100));
	if (device_is_ready(cons)) {
		(void)pm_device_action_run(cons, PM_DEVICE_ACTION_SUSPEND);
	}
	sys_poweroff();
	CODE_UNREACHABLE;
#else
	LOG_INF("oroc: entering System ON Idle (WFI loop, GPIO retained)");
	/* Main thread sleeps forever; kernel idle thread runs WFI between ticks.
	 * MAGPIO0 stays driven LOW because GPIO controller is powered on.
	 */
	k_sleep(K_FOREVER);
	return 0;
#endif
}
