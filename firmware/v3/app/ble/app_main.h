/*
 * Shim for TI's BLE example header. SysConfig's generated ti_ble_config.c and
 * the SDK's data_stream_server.c both #include <app_main.h>; the only things
 * they need from it are the menu row enum (MenuModule is compiled out with
 * -DDisplay_DISABLE_ALL, so the values never matter).
 */
#ifndef OROC_BLE_APP_MAIN_H
#define OROC_BLE_APP_MAIN_H

#include "ti/ble/app_util/framework/bleapputil_api.h"

typedef enum {
	APP_MENU_GENERAL_STATUS_LINE,
	APP_MENU_DEVICE_ADDRESS,
	APP_MENU_DEVICE_RP_ADDRESS,
	APP_MENU_ADV_EVENT,
	APP_MENU_SCAN_EVENT,
	APP_MENU_NUM_CONNS,
	APP_MENU_CONN_EVENT,
	APP_MENU_PAIRING_EVENT,
	APP_MENU_PROFILE_STATUS_LINE,
	APP_MENU_PROFILE_STATUS_LINE1,
	APP_MENU_PROFILE_STATUS_LINE2,
	APP_MENU_PROFILE_STATUS_LINE3,
	APP_MENU_PROFILE_STATUS_LINE4
} AppMenu_rows;

#endif /* OROC_BLE_APP_MAIN_H */
