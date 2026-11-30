# CC2340R5 SRR bring-up firmware - GNU make + arm-none-eabi-gcc + SysConfig.
# Normally driven by build.sh (which resolves TI_SDK_DIR / SYSCONFIG_TOOL /
# GCC_ARMCOMPILER via tools/env.sh and passes feature -D flags in APP_DEFS).

TI_SDK_DIR      ?= $(HOME)/ti/simplelink-lowpower-f3-sdk
SYSCONFIG_TOOL  ?= $(HOME)/ti/sysconfig_1.26.3/sysconfig_cli.sh
GCC_ARMCOMPILER ?= $(dir $(shell command -v arm-none-eabi-gcc))..
BUILD           ?= build
NAME            ?= srr_cc2340
APP_DEFS        ?=

CC      = "$(GCC_ARMCOMPILER)/bin/arm-none-eabi-gcc"
OBJCOPY = "$(GCC_ARMCOMPILER)/bin/arm-none-eabi-objcopy"
SIZE    = "$(GCC_ARMCOMPILER)/bin/arm-none-eabi-size"
CRC_TOOL = "$(TI_SDK_DIR)/tools/common/crc_tool/crc_tool"

SYSCFG_SRC  = srr_cc2340.syscfg
SYSCFG_DIR  = $(BUILD)/syscfg
SYSCFG_CMD  = $(SYSCONFIG_TOOL) --compiler gcc --product $(TI_SDK_DIR)/.metadata/product.json
SYSCFG_C    = $(SYSCFG_DIR)/ti_radio_config.c $(SYSCFG_DIR)/ti_drivers_config.c $(SYSCFG_DIR)/ti_devices_config.c
SYSCFG_H    = $(SYSCFG_DIR)/ti_radio_config.h $(SYSCFG_DIR)/ti_drivers_config.h
SYSCFG_OPT  = $(SYSCFG_DIR)/ti_utils_build_compiler.opt
SYSCFG_LIBS = $(SYSCFG_DIR)/ti_utils_build_linker.cmd.genlibs
SYSCFG_MAP  = $(SYSCFG_DIR)/ti_utils_build_linker.cmd.genmap

APP_SRC  = app/main.c app/app_radio.c app/srr.c third_party/segger/SEGGER_RTT.c
OBJS     = $(patsubst %.c,$(BUILD)/%.o,$(APP_SRC)) $(patsubst $(SYSCFG_DIR)/%.c,$(BUILD)/syscfg/%.o,$(SYSCFG_C))

CFLAGS  = -Iapp -Ithird_party/segger -I$(SYSCFG_DIR) @$(SYSCFG_OPT) \
          -I"$(TI_SDK_DIR)/source" \
          -I"$(TI_SDK_DIR)/kernel/nortos" \
          -I"$(TI_SDK_DIR)/kernel/nortos/posix" \
          -I"$(GCC_ARMCOMPILER)/arm-none-eabi/include/newlib-nano" \
          -mcpu=cortex-m0plus -march=armv6-m -mthumb -mfloat-abi=soft \
          -std=gnu11 -Os -g -ffunction-sections -fdata-sections -Wall -Wextra -Wno-unused-parameter \
          -DSEGGER_RTT_MAX_NUM_UP_BUFFERS=2 -DSEGGER_RTT_MAX_NUM_DOWN_BUFFERS=2 \
          -DBUFFER_SIZE_UP=2048 -DBUFFER_SIZE_DOWN=64 \
          $(APP_DEFS)

LDFLAGS = -Wl,-L$(SYSCFG_DIR) -Wl,-T,lpf3_cc23xx_nortos.lds \
          -Wl,-Map,$(BUILD)/$(NAME).map -mcpu=cortex-m0plus -march=armv6-m -mthumb \
          -L"$(TI_SDK_DIR)/source" -L"$(TI_SDK_DIR)/kernel/nortos" \
          $(SYSCFG_LIBS) \
          -eresetISR -nostartfiles -static -Wl,--gc-sections -fno-lto \
          -L"$(GCC_ARMCOMPILER)/arm-none-eabi/lib/thumb/v6-m/nofp" \
          --specs=nano.specs --specs=nosys.specs -lgcc -lc -lm

.PHONY: all clean syscfg
all: $(BUILD)/$(NAME).hex

syscfg: $(SYSCFG_H)

$(SYSCFG_H) $(SYSCFG_C) $(SYSCFG_OPT) $(SYSCFG_LIBS) $(SYSCFG_MAP) &: $(SYSCFG_SRC)
	@mkdir -p $(SYSCFG_DIR)
	$(SYSCFG_CMD) --output $(SYSCFG_DIR) $<

# Recompile everything when the feature -D flags change.
DEFS_STAMP = $(BUILD)/app_defs.stamp
$(shell mkdir -p $(BUILD); \
        if [ "$$(cat $(DEFS_STAMP) 2>/dev/null)" != "$(APP_DEFS)" ]; then echo "$(APP_DEFS)" > $(DEFS_STAMP); fi)

$(BUILD)/%.o: %.c $(SYSCFG_H) $(DEFS_STAMP)
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD)/syscfg/%.o: $(SYSCFG_DIR)/%.c $(SYSCFG_H) $(DEFS_STAMP)
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -Wno-unused-variable -c $< -o $@

$(BUILD)/$(NAME).out: $(OBJS) lpf3_cc23xx_nortos.lds $(SYSCFG_LIBS) $(SYSCFG_MAP)
	$(CC) $(OBJS) $(LDFLAGS) -o $@
	$(CRC_TOOL) patch-image --elf $@ --symbol-prefix ti_utils_build_GenMap_sym_CRC --output $@
	$(SIZE) $@

$(BUILD)/$(NAME).hex: $(BUILD)/$(NAME).out
	$(OBJCOPY) -O ihex $< $@

clean:
	rm -rf $(BUILD)
