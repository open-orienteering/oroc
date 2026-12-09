"""Per-pad GUI settings: "REF.PAD" -> [s-expression nodes] (teardrops, clearance overrides, ...).

Rewritten by `python3 tools/pcbgen/readback.py` from the board file.  Only nodes that
differ from the library footprint pad are listed; they replace the library node of the
same kind when the board is generated.

BT1.1 / BT1.3 / BT1.4: the battery holder is hand-soldered and the cells are unfused, so the
ground pour stays 0.5 mm (not 0.2 mm) away from the three pads that are not ground.
"""

PAD_OPTIONS = {
    'BT1.1': [
        '(clearance 0.5)',
    ],
    'BT1.3': [
        '(clearance 0.5)',
    ],
    'BT1.4': [
        '(clearance 0.5)',
    ],
}
