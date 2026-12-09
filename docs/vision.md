# Vision and design goals

## The problem

Radio controls transform an orienteering event. Live intermediate split times
let speakers follow the race in the forest, let spectators watch leaders on
online screens, and let coaches see where runners gain or lose time.

SPORTident's **Short Range Radio (SRR)** makes the punch side straightforward:
SIAC cards and BSF8-SRR control units already broadcast punches over a short
2.4 GHz link. The bottleneck is the **receiver and uplink**: commercial
SPORTident GSM/LTE modems cost several hundred euros per unit. Big championship
organisers rent boxes by the dozen; ordinary clubs rarely own more than one or
two — if any — and club training sessions or local races go without live
controls.

## The goal

**OROC (Open Radio Online Control)** is an attempt to make a radio control
cheap enough, simple enough, and rugged enough that any orienteering club can
build and own a whole set:

- **Target assembled cost: ~€25–35 per board** (plus enclosure, two CR123A
  cells, an internal adhesive LTE antenna, and an IoT SIM).
- **Order-and-assemble manufacturability:** 4-layer single-sided JLCPCB PCBA
  under 100 × 100 mm with no BGA rework, no hand-tuned discrete RF matching
  networks, and ready-to-run assembly (`BT1` battery holder soldered by JLCPCB
  and `JP1` copper bridge closed out of the box in `v3`).
- **Zero proprietary radio chips:** instead of hunting down legacy CC2500
  breakouts and pairing them with a second MCU, OROC runs directly on a modern
  **TI CC2340R5** wireless SoC whose native 250 kbps MSK PHY speaks SPORTident
  SRR out of the box — discovered and verified during `v1` bring-up on top of
  [open-orienteering/srr-protocol](https://github.com/open-orienteering/srr-protocol).
- **Sealed, buttonless forest operation:** no exposed switches, connectors, or
  openings in the field enclosure. Drop the board into a waterproof box, wake
  it by shaking the box or holding a magnet against the lid, confirm its mode
  from the buzzer melody, and hang it next to a control.
- **Cold-weather primary lithium power:** powered by **2× CR123A** (3 V
  primary lithium-manganese-dioxide cells in series, 6 V nominal, ~1500 mAh).
  Unlike rechargeable Li-Ion cells, CR123As hold their shelf charge for years,
  tolerate freezing Nordic autumn/spring temperatures, need no charging
  logistics across a club's fleet, and can be swapped in seconds.
- **Phone-friendly wireless setup:** when idle, the CC2340R5 advertises over
  **Bluetooth Low Energy** as `oroc`, exposing the full interactive diagnostic
  and configuration console to a phone or laptop — no need to unseal the case
  to check battery voltage, cellular signal strength, APN, or channel settings.
- **Field-updatable firmware:** `v3` adds a 2 MB external SPI NOR flash for
  MCUboot image staging so units can be updated over BLE or LTE without opening
  the enclosure.

## How it fits in the Open Orienteering ecosystem

OROC is designed to be one building block alongside other open orienteering
tools under [open-orienteering](https://github.com/open-orienteering):

1. **[`srr-protocol`](https://github.com/open-orienteering/srr-protocol)** —
   documents the 2.4 GHz SPORTident SRR air interface (modulation, framing,
   CRC-16, ACK timing window, and red/blue retry schedule). Measurements from
   OROC's `v1` bring-up directly verified and refined the ACK window and
   6-frame retry schedule in `srr-protocol`.
2. **`oroc` (this repository)** — the hardware, firmware, and manufacturing
   pipeline for the autonomous SRR-to-LTE control box.
3. **Timing & results backends** — punches forwarded over UDP/HTTPS to
   ROC-compatible endpoints, MeOS, or club live-results servers (server
   protocol integration is the next firmware milestone).

## Design philosophy

A few engineering principles shape the project:

- **Prove the hard assumptions early.** `v1` existed purely to test two
  candidate 2.4 GHz SoCs (`EFR32BG22` vs. `CC2340R5`) against real SPORTident
  stations before committing to a standalone board. That single experiment
  saved months of dead-end debugging and eliminated an entire extra MCU
  (`nRF9160`).
- **Measure everything on real hardware.** Current budgets, ACK timing windows,
  ROM bootloader pull-ups, and LTE attach behaviour are all verified on the
  bench and recorded in the repository — errata included.
- **Hardware as reproducible code.** Starting with `v2`, both the KiCad
  schematics (`tools/schgen/`) and PCB layouts (`tools/pcbgen/`) are generated
  from Python and validated automatically against ERC, DRC, netlist assertions,
  and live LCSC/JLCPCB stock and orientation checks.
- **Respect the sport.** OROC is built for event organisers and clubs. Because
  SRR uses acknowledgements that silence retries, receivers must only be run at
  events you are organising or on your own bench.
