#ifndef APP_CONFIG_H
#define APP_CONFIG_H

/* Compile-time defaults; build.sh overrides them with -D flags. */

#ifndef SRR_ENABLE_ACK
#define SRR_ENABLE_ACK          0   /* 0 = observe retries; 1 = answer punches with a 13-byte ACK */
#endif

#ifndef SRR_ACK_SWEEP_US
/* ACK TX command start time(s), in us after the punch's sync timestamp, used
 * round-robin per ACK (0 = as soon as the RX command ends, ~1320 us). The
 * punch ends at ~1056 us; TX start -> first preamble bit is ~170 us.
 *
 * Measured against a BSF8-SRR (2026-10-05): the station accepts the ACK only
 * if it starts >= ~0.9 ms and <= ~2.3 ms after the end of its own frame, i.e.
 * TX start 1800..3200 here; 1320..1650 and >= 4000 are ignored (1750 is
 * marginal). 2400 sits in the middle of that window. A list such as
 * {1650,1750,3200,4000} sweeps the window, one value per ACK. */
#define SRR_ACK_SWEEP_US        { 2400 }
#endif

#ifndef SRR_DUMP_RAW
#define SRR_DUMP_RAW            1   /* print the raw RX entry bytes */
#endif

#ifndef SRR_TX_TEST
#define SRR_TX_TEST             0   /* 1 = emit a synthetic 0xB7 punch every SRR_TX_PERIOD_MS */
#endif

#ifndef SRR_TX_PERIOD_MS
#define SRR_TX_PERIOD_MS        2000
#endif

#ifndef SRR_TX_ALTERNATE
#define SRR_TX_ALTERNATE        1   /* TX test: alternate red/blue like a real control */
#endif

#ifndef SRR_TX_DBM
#define SRR_TX_DBM              5   /* TX power in dBm (CC2340R5: -20..+8) */
#endif

/* Channel selection: 0 = red (2461.49 MHz), 1 = blue (2471.49 MHz) */
#ifndef SRR_START_CHANNEL
#define SRR_START_CHANNEL       1
#endif

#ifndef SRR_SCAN
#define SRR_SCAN                0   /* 1 = alternate red/blue every SRR_SCAN_MS while receiving */
#endif
#ifndef SRR_SCAN_MS
#define SRR_SCAN_MS             6000
#endif

#ifndef SRR_BUSY_DBM
#define SRR_BUSY_DBM            (-85) /* RSSI above this counts as "RF present" in stats */
#endif

/* Synthetic TX test identity */
#ifndef SRR_TX_CARD
#define SRR_TX_CARD             8506707u
#endif
#ifndef SRR_TX_SWEEP_HZ
/* TX test: carrier offsets (Hz) cycled frame by frame; {0} = plain TX test.
 * The card number encodes the offset: card = SRR_TX_CARD + 1000*(off/STEP + 100). */
#define SRR_TX_SWEEP_HZ         { 0 }
#endif
#ifndef SRR_TX_SWEEP_STEP_HZ
#define SRR_TX_SWEEP_STEP_HZ    250000
#endif
#ifndef SRR_TX_MODE
#define SRR_TX_MODE             0xB2u   /* CONTROL */
#endif

/* Periodic RSSI + radio counters */
#ifndef SRR_DIAG_STATS
#define SRR_DIAG_STATS          1
#endif
#ifndef SRR_DIAG_STATS_MS
#define SRR_DIAG_STATS_MS       2000
#endif

#endif /* APP_CONFIG_H */
