# Ordering OROC at JLCPCB

This guide covers ordering assembled boards at JLCPCB. Ready-to-upload
fabrication files for the verified **`oroc_v2`** revision are committed in
[`hardware/v2/fab/`](../hardware/v2/fab/). (`oroc_v3` is still completing PCB
routing — see [`rev-v3.md`](rev-v3.md) and the `v3` cost-optimization notes
below.)

## `oroc_v2` fabrication files

| Order step | File | Contents |
|---|---|---|
| PCB → Gerber | `hardware/v2/fab/oroc_v2-gerbers.zip` | 4-layer Gerbers (`F/In1/In2/B` Cu, masks, paste, silk, `Edge.Cuts`, Excellon drill + `G85` slots, `.gbrjob`) |
| PCBA → BOM | `hardware/v2/fab/oroc_v2-bom.csv` | 44 lines, 76 fitted parts with verified LCSC part numbers |
| PCBA → CPL | `hardware/v2/fab/oroc_v2-cpl.csv` | 76 `Top`-side placements with verified EasyEDA rotation offsets and centres |

If you modify `hardware/v2/`, regenerate and validate before uploading:

```bash
cd hardware/v2
python3 tools/pcbgen/generate.py --check
python3 tools/pcbgen/jlc_verify.py     # live LCSC stock, package, rotation check
python3 tools/pcbgen/generate.py --fab
```

## PCB order settings (`v2`)

| Form field | Value | Notes |
|---|---|---|
| Base material | FR-4 (**TG155**) | Matches JLCPCB's `JLC04161H-7628` impedance stackup (Nan Ya NP-155F) |
| Layers | **4** | `F.Cu` signals, `In1.Cu` solid GND, `In2.Cu` GND pour, `B.Cu` |
| Dimensions | 105.5 × 55.5 mm | Includes 5 mm right-edge antenna recess & six 2.5 mm mounting holes |
| Thickness | **1.6 mm** | Stackup sums to 1.606 mm |
| Layer stackup | **`JLC04161H-7628`** | 1 oz outer / 0.5 oz inner Cu, 0.2104 mm 7628 prepreg (εr 4.6) |
| Impedance control | **Yes** (`JLC04161H-7628`) | Locks the stackup for the 50 Ω RF microstrip (0.3244 mm) and 90 Ω USB pairs (0.185 / 0.127 mm gap); no test coupon required |
| Surface finish | **ENIG** (or Lead-Free HASL) | Flat pads help 0.4 mm pitch `U4`/`U9` and `LGA-12` `U10` |
| Via covering | **Tented** | All vias tented front & back |
| Mark on PCB | Order number, specify location | `JLCJLCJLCJLC` placeholder is on bottom silkscreen |
| Confirm production file | Yes | Sanity-check mask and paste apertures |

## PCBA order settings (`v2`)

| Form field | Value | Notes |
|---|---|---|
| PCBA type | Standard (or Economic if accepted for 4-layer + THT) | 18 Basic + 26 Extended SMT lines, 2 THT parts (`BT1`, `J2`) |
| Assembly side | **Top** | All populated parts are on the top side |
| Confirm parts placement | **Yes** | Spot-check SOT-23 polarity, `D1`/`D2` cathode bars, `U5` QFN pin 1, and `U6` overhanging antenna |

**Intentionally DNP (not assembled):** `J1` (external battery header), `J4`
(Tag-Connect TC2030 pads), `TP1`–`TP17` (test pins), `C13`/`C14` (antenna
pi-match shunts).

**Separate accessories needed after delivery:**
- 1× standard **2.54 mm jumper shunt** for `J2` (`I_MEAS`) — required before
  first power-up!
- 2× **CR123A** 3 V lithium cells (e.g., Panasonic CR17345)
- 1× **U.FL LTE cellular FPC antenna** (e.g., Taoglas FXP14)
- 1× **Nano-SIM** (e.g., Onomondo, 1NCE, or local IoT SIM)
- 1× **waterproof enclosure** matching the 2.5 mm mounting holes
- **For `v2` only:** rework **`R12` (0402) from `10 kΩ` → `1 kΩ`** if you want
  USB-C ROM bootloader flashing (otherwise flash over Tag-Connect `J4` SWD)

## First bring-up after delivery

1. Fit the **`J2` jumper shunt** (nothing downstream of the buck is powered
   without it).
2. Set `SW3` ON (`MCU_VCC`) and `SW2` to position **C** (MCU/bridge).
3. Flash the initial firmware over **`J4` (Tag-Connect TC2030 SWD)** using
   `JLINK=1 ./flash.sh` (fresh RF-star modules ship with factory firmware and
   no bootloader backdoor in CCFG).
4. Connect USB-C and run `./console.sh`, then `selftest` and `cfg set apn …` /
   `cfg save`.

## What gets cheaper in `oroc_v3`

`oroc_v3` is specifically designed to slash JLCPCB batch cost:

| Cost driver | `oroc_v2` | `oroc_v3` |
|---|---|---|
| Board size | 105.5 × 55.5 mm (> 100 mm tier, ~$29.70) | **100.0 × 55.5 mm** (≤ 100 mm tier, **$7 flat**) |
| Surface finish | ENIG | **Lead-Free HASL** (Economic PCBA eligible) |
| Paid Extended SMT lines | 26 | **12** (every passive/FET/BJT/TVS is Basic or Preferred) |
| Factory THT lines | 2 (`BT1`, `J2`) | **0** (`BT1` & `J2` hand-soldered after delivery) |
| Cellular modem | `SIM7080G` | **`A7683E`** (lower unit price, Cat-1 bis) |
