# SPDX-License-Identifier: Apache-2.0
#
# Minimal nRF9160 (Zephyr / nRF Connect SDK) sample: UART banner, then SYSTEM OFF.
#
# Build (from machine with NCS + Zephyr SDK):
#   export ZEPHYR_SDK_INSTALL_DIR=/path/to/zephyr-sdk
#   cd $NCS_ROOT
#   source zephyr/zephyr-env.sh
#   west build -b nrf9160dk/nrf9160/ns -p always -d /path/to/oroc_v1/code/nrf/build /path/to/oroc_v1/code/nrf
#
# Flash (examples; merged.hex is under the -d build dir):
#   west flash -d /path/to/oroc_v1/code/nrf/build
#   nrfjprog -f NRF91 --program .../code/nrf/build/merged.hex --chiperase --verify --reset

cmake_minimum_required(VERSION 3.20.0)
find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})
project(oroc_sleep LANGUAGES C)

target_sources(app PRIVATE src/main.c)
