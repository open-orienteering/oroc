# Ordering OROC at JLCPCB

Ready-to-upload JLCPCB fabrication files are committed for both **`oroc_v3`**
(current production spin, ordered December 2026) in
[`hardware/v3/fab/`](../hardware/v3/fab/) and the verified **`oroc_v2`**
prototype in [`hardware/v2/fab/`](../hardware/v2/fab/).

---

## `oroc_v3` (current revision)

### Fabrication files

| Order step | File | Contents |
|---|---|---|
| PCB → Gerber | `hardware/v3/fab/oroc_v3-gerbers.zip` | 13 files: F/In1/In2/B copper, mask, paste and silk for both sides, `Edge.Cuts`, and split Excellon drill files (`-PTH.drl` plated, `-NPTH.drl` non-plated) |
| PCBA → BOM | `hardware/v3/fab/oroc_v3-bom.csv` | 39 lines, 97 parts (20 Basic, 4 Preferred Extended, 15 Extended; 1 through-hole `BT1`) |
| PCBA → CPL | `hardware/v3/fab/oroc_v3-cpl.csv` | 97 top-side placements (96 SMT + `BT1`) with verified EasyEDA rotation offsets |

If you modify `hardware/v3/`, regenerate and verify before uploading:

```bash
cd hardware/v3
python3 tools/schgen/generate.py --check
python3 tools/pcbgen/generate.py --route --check --fab
python3 tools/pcbgen/jlc_verify.py
```

*(Do **not** run `tools/import_easyeda.py` on `v3`: the local libraries include
datasheet corrections applied after the initial import. The script refuses
without `--force`.)*

### PCB & PCBA settings (`v3`)

The `v3` order uses **Standard PCBA** (`U6` `RF-BM-2340B1`, `U7` `A7683E`, and
`U10` `LIS2DH12TR` are Standard-PCBA-only parts at JLCPCB).

| Form field | Value | Notes |
|---|---|---|
| Base material | FR-4 Standard TG 135-140 | |
| Layers | **4** | `F.Cu`, `In1.Cu` solid GND, `In2.Cu` GND pour, `B.Cu` |
| Dimensions | **90.0 × 69.0 mm** | Fits Kradex `ZP120.80.45SUb TM ASA`; ≤ 100 × 100 mm tier (**$8.00** for 5 pcs in OSP) |
| Thickness | **1.6 mm** | 1 oz outer / 0.5 oz inner copper |
| Stackup | **`JLC04161H-7628`** | Do not declare controlled-impedance test traces (~52 Ω RF, ~94 Ω USB, both within ±10 %) |
| PCB colour | Green | |
| Surface finish | **OSP** | Flat like ENIG for fine-pitch `U1`/`U7`/`U10`/`J3` with $0 surcharge ($5.20 less than LF-HASL). Vacuum-seal bare spares; if `J4` Tag-Connect pads are intermittent after reflow, lightly dress with a fiberglass pen or pencil eraser. ENIG (+$17.30) avoids both |
| Via covering | **Tented** | |
| Mark on PCB | Default | JLCPCB retired the `JLCJLCJLCJLC` placeholder in May 2026 |
| PCBA type / side | **Standard**, **Top** | Single-sided; `BT1` (`C48687357`) assembled by JLCPCB |
| Edge rails / fiducials | Added by JLCPCB | Add order remark asking for **top/bottom 5 mm rails with a routed cutout for `J3`** (keeps right edge clear for `U6`'s 5.1 mm overhang without a carrier fixture). Trim rails with flush nippers (avoid flexing near `R7`/`R8`) |
| Confirm parts placement | **Yes** ($0.45) | Verify orientations below |

### Typical batch cost (December 2026)

- **5 PCBs + 2 assembled (Standard PCBA, OSP):** ~$158.60 (~€146, under the
  €150 EU merchandise threshold; choose DDP shipping such as DHL Express DDP or
  EuroPacket DDP for EU destinations to cover VAT + the post-July-2026 €3/HS
  EU duty up front).
- **5 PCBs + 5 assembled (Standard PCBA, OSP):** ~$228 (~€210).

### Order-page verification (`v3`)

1. **All 39 BOM lines matched & ticked**, 97 top-side placements.
2. **`U5` must be `C968586` (`CH340K`).** JLCPCB sometimes auto-substitutes an
   out-of-stock part number; select `C968586` manually if needed.
3. **Spot-check placement preview** (JLC coordinates: X right, Y up, origin
   bottom-left):
   - **`J5` (60.15, 10.35):** narrow centre-contact tail pointing **up** toward
     `C15` and `U7`.
   - **`D1` (17.90, 53.10):** cathode bar down; **`D2` (47.50, 42.80):**
     cathode bar right.
   - **`U12` (83.00, 47.00):** single lead right; **`U2` (38.20, 54.20):**
     single lead up; **`Q13` (68.20, 14.40):** single lead down; **`Q11`
     (67.60, 31.80):** single lead right.
   - **`U5`:** pin 1 upper left; **`U1`:** pin 1 top edge; **`U10`:** pin 1
     lower right; **`U13`:** pin 1 lower left; **`U7`:** pin 1 upper right
     (antenna pad aligned with `J5`); **`U6`:** antenna overhanging right edge.
   - **`BZ1`:** `+` pad upper left; **`J3`/`J6`:** openings toward top edge;
     **`BT1`:** `+` lower right, `GND` upper right; **`C30`, `R44`, `R45`:**
     present.
4. **Gerber viewer:** verify the `JP1` copper bridge between pads, 90 × 69 mm
   outline, 4× Ø3.5 mm + 2× Ø4.5 mm holes.

### First power-up & bench bring-up (`v3`)

> **Important:** Fresh `RF-BM-2340B1` modules ship with factory firmware that
> drives `DIO15` (`MODEM_EN`), `DIO14` (`BUZZER` — safely AC-coupled by `C30`
> to a single brief pulse), `DIO18` (`MODEM_PWRKEY`), and `DIO1` (`ACCEL_INT1`).
> Start with **no cells and no SIM** and flash our firmware immediately over
> `J4` (Tag-Connect TC2030 SWD).

1. **Unpowered continuity:** `TP1`, `TP2` (bottom), `TP4`, `C10` pad 1 to `GND`
   > 1 kΩ once charged; `JP1` < 0.2 Ω.
2. **Held in reset (6.0 V on `J1`, 50 mA limit, `J4` pads 3–5 shorted):**
   < 1 mA; `TP1 = 6.0 V`, `TP2 = 3.90 V`, `TP4 = 3.30 V ± 2 %`, `TP10`/`C10`/
   `TP14` < 50 mV. *(Keep hot-plugging on `J1` ≤ **7.0 V** so inductive
   ringing stays below `Q1`/`Q2`'s ±12 V `V_GS` limit.)*
3. **SWD flash:** connect Tag-Connect on `J4` + J-Link, power via USB-C (hold
   `U6` castellations 13–14 shorted while plugging in to skip factory firmware
   altogether), and run `JLINK=1 ./flash.sh`. Boot chirp (~1 s after reset)
   confirms our firmware and CCFG (`DIO23` backdoor) are installed.
4. **USB console & bootloader:** `./console.sh` → `selftest` (expect
   accelerometer `0x19` PASS, flash ID `85 60 15`, `vbat` within 5 % of meter).
   Verify USB-C flashing works with `./flash.sh` (if no sync, try
   `HOLD_MS=600 ./flash.sh`).
5. **Battery & USB switchover:** verify < 0.2 mA idle on 6.0 V `J1`, clean USB
   plug/unplug without reboot (never test cold 4.5 V USB with depleted primary
   CR123A cells — only fresh cells or `J1` bench supply).
6. **Modem & discharge:** fit SIM + U.FL antenna, run `modem on`, `modem at
   ATI`, `modem test`, and `modem off` (scope `VBAT_MODEM` 5–20 ms soft-start
   ramp and `MODEM_DISCH` active discharge < 100 mV within 90 ms).
7. **Enclosure notes:** do **not** fit header pins at `TP13`, `TP20`, or `TP21`
   and keep bottom solder flush there and at the SIM locating hole (they sit
   over enclosure floor ribs/bosses). `JP1` is closed as manufactured; cut
   `JP1` and fit a 1×2 header at `J2` only when measuring rail current.

### Accessories needed after delivery (`v3`)

- **2× CR123A** 3 V primary lithium cells (e.g. Panasonic CR17345) + cable tie
  through the 2× Ø4.5 mm holes flanking `BT1`
- **1× U.FL LTE FPC antenna** (e.g. Taoglas FXP14)
- **1× Nano-SIM** (e.g. Onomondo, 1NCE, or local IoT SIM)
- **1× IP67 enclosure:** [Kradex `ZP120.80.45SUb TM ASA`](https://www.tme.eu/en/details/zp1208045sub-asa/multipurpose-enclosures/kradex/zp120-80-45sub-tm-asa/) + 4× Ø3.5 mm thread-forming plastic screws (e.g. ST3.5 × 6.5)

---

## `oroc_v2` (previous verified prototype)

| Order step | File | Contents |
|---|---|---|
| PCB → Gerber | `hardware/v2/fab/oroc_v2-gerbers.zip` | 4-layer Gerbers (`F/In1/In2/B` Cu, masks, paste, silk, `Edge.Cuts`, Excellon drill + `G85` slots, `.gbrjob`) |
| PCBA → BOM | `hardware/v2/fab/oroc_v2-bom.csv` | 44 lines, 76 fitted parts with verified LCSC part numbers |
| PCBA → CPL | `hardware/v2/fab/oroc_v2-cpl.csv` | 76 `Top`-side placements with verified EasyEDA rotation offsets |

- **PCB settings (`v2`):** 4-layer FR-4 TG155, 105.5 × 55.5 mm, 1.6 mm,
  `JLC04161H-7628`, ENIG, tented vias, Standard PCBA Top (2 THT parts: `BT1`,
  `J2`).
- **Bring-up (`v2`):** Fit a 2.54 mm jumper shunt on `J2` (`I_MEAS`), set `SW3`
  ON and `SW2` to position **C**, flash via `J4` Tag-Connect (`JLINK=1
  ./flash.sh`), and rework `R12` (0402) from `10 kΩ` → `1 kΩ` if USB-C ROM
  bootloader flashing is desired.
