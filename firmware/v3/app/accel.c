#include "accel.h"
#include "board.h"
#include "app_events.h"
#include "config.h"

#include <ti/drivers/I2C.h>
#include <ti/drivers/GPIO.h>
#include <FreeRTOS.h>
#include <task.h>
#include <stdio.h>
#include <string.h>

/* LIS2DE12 registers (I2C, SA0=+3.3V → 0x19) */
#define REG_WHO_AM_I   0x0F
#define REG_CTRL_REG0  0x1E
#define REG_CTRL_REG1  0x20
#define REG_CTRL_REG2  0x21
#define REG_CTRL_REG3  0x22
#define REG_CTRL_REG4  0x23
#define REG_CTRL_REG5  0x24
#define REG_CTRL_REG6  0x25
#define REG_INT1_CFG   0x30
#define REG_REFERENCE  0x26
#define REG_INT1_SRC   0x31
#define REG_INT1_THS   0x32
#define REG_INT1_DURATION 0x33
#define REG_OUT_X      0x29
#define REG_OUT_Y      0x2B
#define REG_OUT_Z      0x2D

static I2C_Handle s_i2c;
static bool s_ok;
static volatile uint32_t s_int_count;
static uint16_t s_thr_mg = OROC_DEFAULT_SHAKE_THRESHOLD_MG;
static uint8_t  s_need = OROC_DEFAULT_SHAKE_COUNT;
static uint8_t  s_win_s = OROC_DEFAULT_SHAKE_WINDOW_S;
static uint32_t s_evt_ms[8];
static uint8_t  s_evt_n;

static bool i2c_write_reg(uint8_t reg, uint8_t val)
{
	uint8_t buf[2] = { reg, val };
	I2C_Transaction t = { 0 };
	t.targetAddress = OROC_I2C_ADDR_LIS2DE12;
	t.writeBuf = buf;
	t.writeCount = 2;
	return I2C_transfer(s_i2c, &t);
}

static bool i2c_read_reg(uint8_t reg, uint8_t *val)
{
	I2C_Transaction t = { 0 };
	t.targetAddress = OROC_I2C_ADDR_LIS2DE12;
	t.writeBuf = &reg;
	t.writeCount = 1;
	t.readBuf = val;
	t.readCount = 1;
	return I2C_transfer(s_i2c, &t);
}

static void accel_irq(uint_least8_t index)
{
	(void)index;
	s_int_count++;
}

void accel_init(void)
{
	const oroc_cfg_t *c = config_get();
	s_thr_mg = c->shake_threshold_mg;
	s_need = c->shake_count;
	s_win_s = c->shake_window_s;

	I2C_Params params;
	I2C_Params_init(&params);
	params.bitRate = I2C_400kHz;
	s_i2c = I2C_open(CONFIG_I2C_0, &params);
	if (s_i2c == NULL) {
		printf("accel: I2C open failed\n");
		return;
	}

	uint8_t who = 0;
	if (!i2c_read_reg(REG_WHO_AM_I, &who) || who != OROC_LIS2DE12_WHO_AM_I) {
		printf("accel: WHO_AM_I=0x%02X (expected 0x%02X)\n", who, OROC_LIS2DE12_WHO_AM_I);
		return;
	}

	/*
	 * Disconnect the sensor's internal SA0 pull-up (SDO_PU_DISC = 1; bits
	 * 6:0 must stay 0010000). No effect with SA0 strapped to +3.3V (v3);
	 * it removes the pull-up current wherever SA0 is tied to GND.
	 */
	i2c_write_reg(REG_CTRL_REG0, 0x90);

	/* LP 10 Hz, XYZ on. */
	i2c_write_reg(REG_CTRL_REG1, 0x2F);
	/*
	 * High-pass filter on the interrupt path only (HP_IA1). FDS must stay 0:
	 * with FDS=1 the OUT_X/Y/Z registers are high-pass filtered too, which
	 * removes gravity and made 'acc' read ~0,0,0 at rest.
	 */
	i2c_write_reg(REG_CTRL_REG2, 0x01);
	/* INT1 on AOI1. */
	i2c_write_reg(REG_CTRL_REG3, 0x40);
	/* BDU, ±2g. */
	i2c_write_reg(REG_CTRL_REG4, 0x80);
	/* Latch interrupt on INT1. */
	i2c_write_reg(REG_CTRL_REG5, 0x08);

	/* Threshold: 1 LSB = 16 mg at ±2g. */
	uint8_t ths = (uint8_t)((s_thr_mg + 8) / 16);
	if (ths == 0) {
		ths = 1;
	}
	i2c_write_reg(REG_INT1_THS, ths);
	i2c_write_reg(REG_INT1_DURATION, 0);
	/* OR of X/Y/Z high events. */
	i2c_write_reg(REG_INT1_CFG, 0x2A);

	/* Latch HPF reference and clear any boot transient before arming INT1. */
	uint8_t dummy = 0;
	i2c_read_reg(REG_REFERENCE, &dummy);
	i2c_read_reg(REG_INT1_SRC, &dummy);

	GPIO_setCallback(CONFIG_GPIO_ACCEL_INT1, accel_irq);
	GPIO_enableInt(CONFIG_GPIO_ACCEL_INT1);

	s_ok = true;
	printf("accel: LIS2DH12 ok thr=%umg\n", s_thr_mg);
}

bool accel_ok(void) { return s_ok; }
uint32_t accel_int_count(void) { return s_int_count; }

int accel_read_xyz(int16_t *x_mg, int16_t *y_mg, int16_t *z_mg)
{
	if (!s_ok) {
		return -1;
	}
	/*
	 * Burst-read OUT_X_L..OUT_Z_H (0x28..0x2D, MSB of the sub-address =
	 * auto-increment). With BDU set the device only releases a new sample
	 * once the L and H of an axis were both read; single reads of the H
	 * registers returned the same frozen 0/-16/0 forever.
	 */
	uint8_t reg = 0x28 | 0x80;
	uint8_t out[6] = { 0 };
	I2C_Transaction t = { 0 };
	t.targetAddress = OROC_I2C_ADDR_LIS2DE12;
	t.writeBuf = &reg;
	t.writeCount = 1;
	t.readBuf = out;
	t.readCount = sizeof(out);
	if (!I2C_transfer(s_i2c, &t)) {
		return -1;
	}
	/* 8-bit data in the H byte; 1 LSB = 16 mg @ ±2g. */
	*x_mg = (int16_t)((int8_t)out[1] * 16);
	*y_mg = (int16_t)((int8_t)out[3] * 16);
	*z_mg = (int16_t)((int8_t)out[5] * 16);
	return 0;
}

void accel_set_shake(uint16_t threshold_mg, uint8_t count, uint8_t window_s)
{
	s_thr_mg = threshold_mg;
	s_need = count ? count : 1;
	s_win_s = window_s ? window_s : 1;
	if (s_ok) {
		uint8_t ths = (uint8_t)((s_thr_mg + 8) / 16);
		if (ths == 0) ths = 1;
		i2c_write_reg(REG_INT1_THS, ths);
	}
}

void accel_poll(void)
{
	if (!s_ok) {
		return;
	}
	static uint32_t last_seen;
	uint32_t n = s_int_count;
	if (n == last_seen) {
		/*
		 * No new edge. INT1 is latched (LIR_INT1) and the MCU interrupt is
		 * rising-edge only, so a line that is high here could never produce
		 * another edge: latched before GPIO_enableInt() (which discards
		 * pending edges, e.g. after an MCU-only reset), or a failed
		 * INT1_SRC read below. Release the latch; not counted as an event.
		 */
		if (GPIO_read(CONFIG_GPIO_ACCEL_INT1) != 0) {
			uint8_t src = 0;
			i2c_read_reg(REG_INT1_SRC, &src);
		}
		return;
	}
	last_seen = n;

	/* Clear latch. */
	uint8_t src = 0;
	i2c_read_reg(REG_INT1_SRC, &src);

	uint32_t now = xTaskGetTickCount() * portTICK_PERIOD_MS;
	if (s_evt_n < (uint8_t)(sizeof(s_evt_ms) / sizeof(s_evt_ms[0]))) {
		s_evt_ms[s_evt_n++] = now;
	} else {
		memmove(&s_evt_ms[0], &s_evt_ms[1], sizeof(s_evt_ms) - sizeof(s_evt_ms[0]));
		s_evt_ms[s_evt_n - 1] = now;
	}

	uint32_t win_ms = (uint32_t)s_win_s * 1000u;
	uint8_t in_win = 0;
	for (uint8_t i = 0; i < s_evt_n; i++) {
		if ((now - s_evt_ms[i]) <= win_ms) {
			in_win++;
		}
	}
	if (in_win >= s_need) {
		s_evt_n = 0;
		app_event_t ev = { .type = APP_EVT_SHAKE };
		app_post_event(&ev);
	}
}
