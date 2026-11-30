# oroc_v2 firmware — FreeRTOS + TI Arm Clang + SysConfig.
# Driven by build.sh (resolves TICLANG_ARMCOMPILER / TI_SDK_DIR / SYSCONFIG_TOOL).

TI_SDK_DIR           ?= $(HOME)/ti/simplelink-lowpower-f3-sdk
SYSCONFIG_TOOL       ?= $(HOME)/ti/sysconfig_1.26.3/sysconfig_cli.sh
TICLANG_ARMCOMPILER  ?= $(HOME)/ti/ti-cgt-armllvm_4.0.4.LTS
BUILD                ?= build
NAME                 ?= oroc_fw
APP_DEFS             ?=

CC      = "$(TICLANG_ARMCOMPILER)/bin/tiarmclang"
LNK     = "$(TICLANG_ARMCOMPILER)/bin/tiarmclang"
OBJCOPY = "$(TICLANG_ARMCOMPILER)/bin/tiarmobjcopy"
SIZE    = "$(TICLANG_ARMCOMPILER)/bin/tiarmsize"
CRC_TOOL = "$(TI_SDK_DIR)/tools/common/crc_tool/crc_tool"

SYSCFG_SRC  = oroc_fw.syscfg
SYSCFG_DIR  = $(BUILD)/syscfg
SYSCFG_CMD  = $(SYSCONFIG_TOOL) --compiler ticlang --product $(TI_SDK_DIR)/.metadata/product.json
SYSCFG_C    = $(SYSCFG_DIR)/ti_radio_config.c \
              $(SYSCFG_DIR)/ti_drivers_config.c \
              $(SYSCFG_DIR)/ti_devices_config.c \
              $(SYSCFG_DIR)/ti_freertos_config.c \
              $(SYSCFG_DIR)/ti_freertos_portable_config.c \
              $(SYSCFG_DIR)/ti_ble_config.c
SYSCFG_H    = $(SYSCFG_DIR)/ti_radio_config.h \
              $(SYSCFG_DIR)/ti_drivers_config.h \
              $(SYSCFG_DIR)/ti_ble_config.h \
              $(SYSCFG_DIR)/FreeRTOSConfig.h
SYSCFG_OPT  = $(SYSCFG_DIR)/ti_utils_build_compiler.opt
SYSCFG_LIBS = $(SYSCFG_DIR)/ti_utils_build_linker.cmd.genlibs
SYSCFG_MAP  = $(SYSCFG_DIR)/ti_utils_build_linker.cmd.genmap

APP_SRC = app/main.c \
          app/console.c \
          app/radio_srr.c \
          app/srr.c \
          app/buzzer.c \
          app/accel.c \
          app/hall.c \
          app/battery.c \
          app/uart_mux.c \
          app/modem.c \
          app/ext_flash.c \
          app/power.c \
          app/config.c \
          app/punch_store.c \
          app/app_state.c \
          app/rf/rf_srr_config.c \
          app/ble/ble_term.c \
          app/ble/osal_icall_ble.c \
          third_party/segger/SEGGER_RTT.c

# BLE5-Stack (OneLib) application-side sources, same list as TI's data_stream
# example project for LP_EM_CC2340R5 (ticlang/FreeRTOS), minus Display/menu.
BLE_SDK_SRC = ti/ble/app_util/framework/src/bleapputil_init.c \
              ti/ble/app_util/framework/src/bleapputil_process.c \
              ti/ble/app_util/framework/src/bleapputil_stack_callbacks.c \
              ti/ble/app_util/framework/src/bleapputil_task.c \
              ti/ble/app_util/framework/src/bleapputil_timers.c \
              ti/ble/app_util/config/src/ble_user_config.c \
              ti/ble/app_util/config/src/hci_supported_cmd.c \
              ti/ble/stack_util/icall/app/src/icall.c \
              ti/ble/stack_util/icall/app/src/icall_POSIX.c \
              ti/ble/stack_util/icall/app/src/icall_user_config.c \
              ti/ble/stack_util/health_toolkit/src/debugInfo.c \
              ti/ble/stack_util/health_toolkit/src/assert.c \
              ti/ble/stack_util/lib_opt/rom_init.c \
              $(patsubst $(TI_SDK_DIR)/source/%,%,$(wildcard $(TI_SDK_DIR)/source/ti/ble/stack_util/lib_opt/src/*.c)) \
              ti/ble/profiles/data_stream/src/data_stream_profile.c \
              ti/ble/services/data_stream/src/data_stream_server.c \
              ti/ble/stack_util/health_toolkit/src/ble_sys_stat.c

# compile the crypto drivers the BLE controller/host actually link against.
CRYPTO_SDK_SRC = ti/drivers/AESCCM.c ti/drivers/aesccm/AESCCMXXF3.c \
                 ti/drivers/AESECB.c ti/drivers/aesecb/AESECBXXF3.c \
                 ti/drivers/AESCTRDRBG.c ti/drivers/aesctrdrbg/AESCTRDRBGXX.c \
                 ti/drivers/AESCTR.c ti/drivers/aesctr/AESCTRXXF3.c \
                 ti/drivers/AESCMAC.c ti/drivers/aescmac/AESCMACXXF3.c \
                 ti/drivers/cryptoutils/aes/AESCommonXXF3.c \
                 ti/drivers/cryptoutils/cryptokey/CryptoKey.c \
                 ti/drivers/cryptoutils/cryptokey/CryptoKeyPlaintext.c \
                 ti/drivers/cryptoutils/ecc/ECCInitLPF3SW.c \
                 ti/drivers/cryptoutils/ecc/ECCParamsLPF3SW.c \
                 ti/drivers/cryptoutils/sharedresources/CryptoResourceXXF3.c \
                 ti/drivers/cryptoutils/utils/CryptoUtils.c \
                 ti/drivers/ECDH.c ti/drivers/ecdh/ECDHLPF3SW.c \
                 ti/drivers/RNG.c ti/drivers/rng/RNGLPF3RF.c \
                 ti/drivers/utils/Random.c
BLE_SDK_SRC += $(CRYPTO_SDK_SRC)

OBJS = $(patsubst %.c,$(BUILD)/%.o,$(APP_SRC)) \
       $(patsubst %.c,$(BUILD)/sdk/%.o,$(BLE_SDK_SRC)) \
       $(patsubst $(SYSCFG_DIR)/%.c,$(BUILD)/syscfg/%.o,$(SYSCFG_C))

BLE_DEFS = -DOROC_BLE=1 \
           -DCC23X0 -DFREERTOS -DICALL_NO_APP_EVENTS -DDisplay_DISABLE_ALL \
           -DNVOCMP_NWSAMEITEM=1 -DNVOCMP_NVPAGES=6 -DNVOCMP_POSIX_MUTEX \
           @"$(TI_SDK_DIR)/source/ti/ble/stack_util/config/build_components.opt" \
           @"$(TI_SDK_DIR)/source/ti/ble/stack_util/config/factory_config.opt"

CFLAGS = -Iapp -Iapp/rf -Iapp/ble -Ithird_party/segger -I$(SYSCFG_DIR) \
         $(addprefix @,$(wildcard $(SYSCFG_OPT))) \
         -I"$(TI_SDK_DIR)/source" \
         -I"$(TI_SDK_DIR)/source/ti" \
         -I"$(TI_SDK_DIR)/kernel/freertos" \
         -I"$(TI_SDK_DIR)/source/ti/posix/ticlang" \
         -I"$(TI_SDK_DIR)/source/third_party/freertos/include" \
         -I"$(TI_SDK_DIR)/source/third_party/freertos/portable/GCC/ARM_CM0" \
         -mcpu=cortex-m0plus -march=thumbv6m -mfloat-abi=soft -mthumb \
         -Oz -gdwarf-3 -Wall -ffunction-sections \
         -DSEGGER_RTT_MAX_NUM_UP_BUFFERS=2 -DSEGGER_RTT_MAX_NUM_DOWN_BUFFERS=2 \
         -DBUFFER_SIZE_UP=768 -DBUFFER_SIZE_DOWN=64 \
         $(BLE_DEFS) \
         $(APP_DEFS)

# tiarmlnk uses -i/--search_path (not -L) and -l/--library for .a and .cmd files.
# Explicit libs (SysConfig genlibs also pulls SPIFFS which has no ticlang build).
LFLAGS = -Wl,-i,. \
         -Wl,-i,$(SYSCFG_DIR) \
         -Wl,-i,"$(TI_SDK_DIR)/source" \
         -Wl,-l,ti/ble/lib/CC2340R5/OneLib/lib/ticlang/m0p/OneLib.a \
         -Wl,-l,ti/ble/lib/CC2340R5/StackWrapper/lib/ticlang/m0p/StackWrapper.a \
         -Wl,-l,ti/drivers/rcl/lib/ticlang/m0p/rcl_cc23x0r5.a \
         -Wl,-l,ti/devices/cc23x0r5/rf_patches/lib/ticlang/m0p/lrf_cc23x0r5.a \
         -Wl,-l,third_party/ecc/lib/ticlang/m0p/ecc.a \
         -Wl,-l,ti/drivers/lib/ticlang/m0p/drivers_cc23x0r5.a \
         -Wl,-l,ti/devices/cc23x0r5/driverlib/lib/ticlang/driverlib.a \
         -Wl,-l,lpf3_freertos.cmd \
         -Wl,-m,$(BUILD)/$(NAME).map \
         -Wl,--rom_model \
         -Wl,--warn_sections \
         -Wl,-i,"$(TICLANG_ARMCOMPILER)/lib" \
         -Wl,-l,libc.a

.PHONY: all clean syscfg
all: $(BUILD)/$(NAME).hex

syscfg: $(SYSCFG_H)

$(SYSCFG_H) $(SYSCFG_C) $(SYSCFG_OPT) $(SYSCFG_LIBS) $(SYSCFG_MAP) &: $(SYSCFG_SRC)
	@mkdir -p $(SYSCFG_DIR)
	$(SYSCFG_CMD) --output $(SYSCFG_DIR) $<
	# LP_EM_CC2340R5 Board_init always bit-bangs LaunchPad SPI flash on
	# DIO6/12/13/18 — those are modem/hall pins on oroc_v2. Drop the call.
	@sed -i 's/[[:space:]]*Board_shutDownExtFlash();/    \/* Board_shutDownExtFlash(); omitted (custom board) *\//' \
		$(SYSCFG_DIR)/ti_drivers_config.c
	# Stack high-water marks for the 'mem' console command (not exposed in syscfg).
	@sed -i 's/#define INCLUDE_uxTaskGetStackHighWaterMark 0/#define INCLUDE_uxTaskGetStackHighWaterMark 1/; s/#define configUSE_MALLOC_FAILED_HOOK 0/#define configUSE_MALLOC_FAILED_HOOK 1/' \
		$(SYSCFG_DIR)/FreeRTOSConfig.h

DEFS_STAMP = $(BUILD)/app_defs.stamp
$(shell mkdir -p $(BUILD); \
        if [ ! -f "$(DEFS_STAMP)" ] || [ "$$(cat $(DEFS_STAMP) 2>/dev/null)" != "$(APP_DEFS)" ]; then \
                printf '%s\n' "$(APP_DEFS)" > $(DEFS_STAMP); \
        fi)

$(BUILD)/%.o: %.c $(SYSCFG_H) $(DEFS_STAMP)
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -MMD -MP -c $< -o $@

$(BUILD)/syscfg/%.o: $(SYSCFG_DIR)/%.c $(SYSCFG_H) $(DEFS_STAMP)
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -MMD -MP -c $< -o $@

$(BUILD)/sdk/%.o: $(TI_SDK_DIR)/source/%.c $(SYSCFG_H) $(DEFS_STAMP)
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -Wno-unused-function -Wno-unused-variable -MMD -MP -c $< -o $@

# Header dependencies (board.h etc.) — without these a header edit left
# stale objects in the link.
-include $(OBJS:.o=.d)

$(BUILD)/$(NAME).out: $(OBJS) lpf3_freertos.cmd $(SYSCFG_LIBS) $(SYSCFG_MAP)
	$(LNK) -Wl,-u,_c_int00 $(OBJS) $(LFLAGS) -o $@
	$(CRC_TOOL) patch-image --elf $@ --symbol-prefix ti_utils_build_GenMap_sym_CRC --output $@
	$(SIZE) $@

$(BUILD)/$(NAME).hex: $(BUILD)/$(NAME).out
	$(OBJCOPY) -O ihex $< $@

clean:
	rm -rf $(BUILD)
