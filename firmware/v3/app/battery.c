#include "battery.h"
#include "board.h"

#include <ti/drivers/ADC.h>
#include <ti/drivers/adc/ADCLPF3.h>
#include <ti/drivers/GPIO.h>
#include <ti/drivers/Power.h>
#include <ti/drivers/power/PowerCC23X0.h>
#include <ti/devices/DeviceFamily.h>
#include DeviceFamily_constructPath(driverlib/adc.h)
#include DeviceFamily_constructPath(inc/hw_memmap.h)
#include <stdio.h>

static ADC_Handle s_adc;

void battery_init(void)
{
	ADC_Params params;
	ADC_Params_init(&params);
	s_adc = ADC_open(CONFIG_ADC_VBAT, &params);
	if (s_adc == NULL) {
		printf("battery: ADC open failed\n");
	}
}

uint16_t battery_mv(void)
{
	if (s_adc == NULL) {
		return 0;
	}
	uint16_t raw = 0;
	if (ADC_convert(s_adc, &raw) != ADC_STATUS_SUCCESS) {
		return 0;
	}
	/* CC2340 ADC: 12-bit, VDDS reference ≈ 3300 mV. */
	uint32_t vadc_mv = ((uint32_t)raw * 3300u) / 4095u;
	/* Divider in kΩ: mV * 14700 fits in 32 bits (mV * 14 700 000 did not). */
	uint32_t vbat;
	if (OROC_VBAT_CAL_MV != 0u && OROC_VBAT_CAL_ADC_MV != 0u) {
		vbat = vadc_mv * OROC_VBAT_CAL_MV / OROC_VBAT_CAL_ADC_MV;
	} else {
		uint32_t top_k = OROC_VBAT_R_TOP_OHM / 1000u;
		uint32_t bot_k = OROC_VBAT_R_BOT_OHM / 1000u;
		vbat = vadc_mv * (top_k + bot_k) / bot_k;
	}
	return (uint16_t)vbat;
}

bool battery_vbus_present(void)
{
	return GPIO_read(CONFIG_GPIO_VBUS_DET) != 0;
}

bool battery_usb_sel_mcu(void)
{
	/* oroc_v3 has a single MCU-only USB-C port (no USB mux / SW2). */
	return true;
}

/*
 * Hardware-validation helper: raw 12-bit counts for every ADC input
 * (A0..A11 = external DIOs, 12..15 = internal), VDDS reference.
 * Mirrors ADCLPF3_convert() but with a selectable channel.
 */
void battery_adc_sweep(void)
{
	if (s_adc == NULL) {
		printf("adc: not open\n");
		return;
	}
	uint16_t raw = 0;
	int st = ADC_convert(s_adc, &raw);
	printf("adc: driver A2 raw=%u st=%d -> %u mV at pin\n", raw, st,
	       (unsigned)((uint32_t)raw * 3300u / 4095u));
	Power_setConstraint(PowerLPF3_DISALLOW_STANDBY);
	for (uint8_t ch = 0; ch < 16; ch++) {
		ADCDisableConversion();
		ADCSetMemctlRange(0, 0);
		ADCSetSampleDuration(ADCLPF3_CLKDIV_48, 1023);
		ADCSetSamplingMode(ADC_SAMPLE_MODE_AUTO);
		ADCSetResolution(ADCLPF3_RESOLUTION_12_BIT);
		ADCSetInput(ADC_VDDS_REFERENCE, ch, 0);
		ADCSetAdjustmentOffset(ADC_VDDS_REFERENCE);
		ADCSetSequence(ADC_SEQUENCE_SINGLE);
		ADCSetTriggerSource(ADC_TRIGGER_SOURCE_SOFTWARE);
		ADCClearInterrupt(0xFFFFFFFF);
		ADCEnableConversion();
		ADCStartConversion();
		/* Wait for the conversion-complete flag (not just !BUSY). */
		uint32_t spins = 0;
		while (!(ADCRawInterruptStatus() & ADC_INT_MEMRES_00) && ++spins < 2000000u) {}
		uint32_t v = ADCReadResult(0);
		ADCClearInterrupt(0xFFFFFFFF);
		printf("  ch%-2u raw=%4lu  %4lu mV%s\n", ch, (unsigned long)v,
		       (unsigned long)(v * 3300u / 4095u),
		       spins >= 2000000u ? "  (timeout)" : "");
	}
	ADCDisableConversion();
	Power_releaseConstraint(PowerLPF3_DISALLOW_STANDBY);
}

void battery_print(void)
{
	printf("vbat=%u mV  vbus=%d  usb_sel=%s\n",
	       battery_mv(),
	       (int)battery_vbus_present(),
	       battery_usb_sel_mcu() ? "MCU" : "modem");
}
