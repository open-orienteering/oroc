#ifndef APP_CONFIG_H
#define APP_CONFIG_H

/* Compile-time defaults; build.sh overrides them via app_build_config.h. */
#include "app_build_config.h"

#ifndef SRR_ENABLE_ACK
#define SRR_ENABLE_ACK          0   /* 0 = observe retries; 1 = ACK within ~1 ms */
#endif

#ifndef SRR_IGNORE_CRC_ERRORS
#define SRR_IGNORE_CRC_ERRORS   1   /* 1 = keep frames that fail HW CRC (diag) */
#endif

#ifndef SRR_DUMP_RAW
#define SRR_DUMP_RAW            1
#endif

#ifndef SRR_TX_TEST
#define SRR_TX_TEST             0   /* 1 = emit synthetic 0xB7 every SRR_TX_PERIOD_MS */
#endif

#ifndef SRR_TX_PERIOD_MS
#define SRR_TX_PERIOD_MS        2000
#endif

#ifndef SRR_TX_ALTERNATE
#define SRR_TX_ALTERNATE        1   /* TX test: alternate red/blue like a real control */
#endif

#ifndef SRR_SCAN
#define SRR_SCAN                0   /* 1 = cycle RX PHY variant channels (radioconf ch 2..) every SRR_SCAN_MS */
#endif
#ifndef SRR_SCAN_MS
#define SRR_SCAN_MS             6000
#endif

#ifndef SRR_SW_CRC
#define SRR_SW_CRC              1   /* 1 = radio CRC engine off, CRC-16/CMS appended/checked in software
                                     * (radioconf: payload_crc_en=false, var_length_adjust=2) */
#endif

#ifndef SRR_BUSY_DBM
#define SRR_BUSY_DBM            (-85) /* RSSI above this counts as "RF present" in stats */
#endif

/* Channel selection: 0 = red (2461.5 MHz), 1 = blue (2471.5 MHz) */
#ifndef SRR_START_CHANNEL
#define SRR_START_CHANNEL       0
#endif

#ifndef SRR_ENABLE_HOPPING
#define SRR_ENABLE_HOPPING      0
#endif

/* Synthetic TX test identity */
#ifndef SRR_TX_CARD
#define SRR_TX_CARD             8506707u
#endif
#ifndef SRR_TX_MODE
#define SRR_TX_MODE             0xB2u   /* CONTROL */
#endif

/* Periodic RSSI + detection-event counters (diagnostic ladder) */
#ifndef SRR_DIAG_STATS
#define SRR_DIAG_STATS          1
#endif
#ifndef SRR_DIAG_STATS_MS
#define SRR_DIAG_STATS_MS       2000
#endif

#endif /* APP_CONFIG_H */
