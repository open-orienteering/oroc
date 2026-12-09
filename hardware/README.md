# Hardware designs

This directory holds the KiCad projects, schematic/PCB generators, PDF
schematics, and JLCPCB fabrication outputs for each OROC revision.

| Directory | Revision | Status | Notes |
|---|---|---|---|
| [`v1/`](v1/) | `oroc_v1` | Archived eval | Hand-drawn KiCad schematic & PCB, `schematic.pdf`, JLCPCB Gerbers/BOM/CPL (`fab/`) |
| [`v2/`](v2/) | `oroc_v2` | **Verified** | Code-generated KiCad 10 schematic & PCB (`tools/schgen/`, `tools/pcbgen/`), `schematic.pdf`, verified JLCPCB `fab/` outputs |
| [`v3/`](v3/) | `oroc_v3` | **Ordered** | Code-generated KiCad 10 schematic & PCB (`0` DRC errors, `0` unrouted), `schematic.pdf`, verified JLCPCB `fab/` outputs, 3D STEP model (`3d/oroc_v3.step`), and Kradex enclosure fit-check suite (`tools/enclosure/`) |

## Lightweight repository conventions

To keep the repository fast to clone, two categories of large regenerable
binary assets are excluded via `.gitignore`:

1. **Per-part EasyEDA 3D models (`*.3dshapes/`)** — STEP/WRL files imported
   from EasyEDA (~24 MB per revision). Schematics and 2D PCBs open cleanly in
   KiCad without them, and `v3` also commits the complete assembled board STEP
   (`v3/3d/oroc_v3.step`) and Kradex enclosure STEP
   (`v3/tools/enclosure/models/ZP120_80_45.step`). For `v2`, you can restore
   local KiCad 3D viewer models with:

   ```bash
   cd hardware/v2
   python3 tools/import_easyeda.py
   ```

   *(Note: do **not** run `import_easyeda.py` on `hardware/v3/` — its local
   libraries contain datasheet corrections applied after the initial import, and
   the script refuses to overwrite them without `--force`.)*

2. **Freerouting binary (`tools/pcbgen/bin/`)** — the autorouter executable
   (~53 MB) used by `tools/pcbgen/autoroute.py`. The locked hand-routed tracks
   (`routes/locked.kicad_tracks`) and cached autoroute output
   (`routes/auto.kicad_tracks`) are committed so `generate.py` can rebuild the
   `.kicad_pcb` without re-running Freerouting.

See [`../docs/pcb-as-code.md`](../docs/pcb-as-code.md) for the full workflow
and [`../docs/ordering.md`](../docs/ordering.md) for JLCPCB ordering settings.
