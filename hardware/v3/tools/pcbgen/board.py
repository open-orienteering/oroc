"""Board-level design data for oroc_v3: 90.0 x 69.0 mm outline (Kradex ZP120.80.45SUB TM ASA), 4 mounting holes, 2 battery cable-tie holes, stackup, netclasses, zones, rules.

Everything here is design intent and is committed; generate.py turns it into the
.kicad_pcb / .kicad_pro / .kicad_dru files.
"""
from common import parse

BOARD_THICKNESS = 1.6
PAPER = 'A4'

# ---------------------------------------------------------------- outline + holes
# 90.0 x 69.0 mm rectangle at (80.0, 61.0) -> (170.0, 130.0): fits cleanly inside the
# Kradex ZP120.80.45SUB TM ASA IP67 waterproof enclosure (and ZP120.80.45* / ZP120.80.60*
# family) without corner cutouts, while staying <= 100 x 100 mm ($0 4-layer engineering fee
# at JLCPCB).
# - 4x Ø3.5 mm mounting holes on Kradex's 75.0 x 60.0 mm molded boss pitch, centered on
#   (125.0, 95.5).
# - 2x Ø4.5 mm battery cable-tie holes flanking BT1 on its top and bottom long sides so a
#   single nylon zip tie (up to 3.6 mm wide) can strap both CR123A cells down to the PCB.
# - U6's PCB antenna overhangs past x = 170.0 by 5.1 mm into Kradex's open end bay between
#   the corner screw posts (tip 6.4 mm from the end wall, measured on Kradex's model).
OUTLINE_SEXP = '''
(gr_line (start 170 61) (end 80 61) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "1c6d3b6e-c2e5-464a-9927-2efad16c31d6"))
(gr_line (start 80 61) (end 80 130) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "29683e47-d46f-413e-a703-03e52952d9b4"))
(gr_line (start 80 130) (end 170 130) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "4194adcc-b1d3-42ca-a186-22ba6c4f7aa6"))
(gr_line (start 170 130) (end 170 61) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "8af224e8-6dbf-43b5-bc41-093d46681de7"))
(gr_circle (center 87.5 65.5) (end 87.5 67.25) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts") (uuid "835fcf53-c1e4-4b75-b550-d14683c1ff95"))
(gr_circle (center 87.5 125.5) (end 87.5 127.25) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts") (uuid "ece9a793-654f-4150-b035-6978aae518c7"))
(gr_circle (center 162.5 65.5) (end 162.5 67.25) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts") (uuid "a2dcc20f-7b95-40a4-8ab6-2c85ebd4fdaf"))
(gr_circle (center 162.5 125.5) (end 162.5 127.25) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts") (uuid "75d63301-50a6-448b-a3d8-b57afa669853"))
(gr_circle (center 102.2 77.2) (end 102.2 79.45) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts") (uuid "b8f4e2a1-9c31-4f88-a4c2-1e7d509a2301"))
(gr_circle (center 102.2 122.8) (end 102.2 125.05) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts") (uuid "c9a71d34-2e65-4b19-8f03-7a4c621e8402"))
'''

BBOX = (80.0, 61.0, 170.0, 130.0)
HOLES = [(87.5, 65.5), (87.5, 125.5), (162.5, 65.5), (162.5, 125.5)]
HOLE_R = 1.75                 # drawn radius (Ø3.5 mm mounting hole per Kradex ZP120.80 datasheet)
HOLE_KEEPOUT_R = 3.75         # stitch/via keepout outside Ø6.5 mm boss & M3/M3.5 screw head
HOLE_CHECK_R = 3.25           # checks.py: courtyards must stay outside Ø6.5 mm boss & screw head
TIE_HOLES = [(102.2, 77.2), (102.2, 122.8)]
TIE_HOLE_R = 2.25             # drawn radius (Ø4.5 mm cable-tie hole, fits up to 3.6 mm zip tie)
TIE_HOLE_KEEPOUT_R = 3.05     # stitch/via keepout around cable-tie hole
TIE_HOLE_CHECK_R = 2.85       # checks.py: courtyards stay clear of cable-tie hole rim
ALL_HOLES = ([(x, y, HOLE_R, HOLE_CHECK_R, HOLE_KEEPOUT_R, 'mounting hole') for x, y in HOLES]
             + [(x, y, TIE_HOLE_R, TIE_HOLE_CHECK_R, TIE_HOLE_KEEPOUT_R, 'cable-tie hole') for x, y in TIE_HOLES])
EDGE_MARGIN = 0.5
# U6: the CC2340 module's PCB antenna overhangs the right edge (x = 170.0).
# J3: the USB-C shell is 0.49 mm proud of the top edge, as its datasheet layout requires.
OVERHANG_OK = {'U6', 'J3'}


def outline_items():
    return parse('(items' + OUTLINE_SEXP + ')')[1:]


def inside_board(x, y, margin=0.0):
    x0, y0, x1, y1 = BBOX
    return (x0 + margin <= x <= x1 - margin) and (y0 + margin <= y <= y1 - margin)


def near_hole(x, y, r=None):
    return any((x - hx) ** 2 + (y - hy) ** 2 < (r if r is not None else kr) ** 2
               for hx, hy, _, _, kr, _ in ALL_HOLES)


# ---------------------------------------------------------------- layers + stackup
LAYERS_SEXP = '''
(layers
	(0 "F.Cu" signal)
	(4 "In1.Cu" signal)
	(6 "In2.Cu" signal)
	(2 "B.Cu" signal)
	(9 "F.Adhes" user "F.Adhesive")
	(11 "B.Adhes" user "B.Adhesive")
	(13 "F.Paste" user)
	(15 "B.Paste" user)
	(5 "F.SilkS" user "F.Silkscreen")
	(7 "B.SilkS" user "B.Silkscreen")
	(1 "F.Mask" user)
	(3 "B.Mask" user)
	(17 "Dwgs.User" user "User.Drawings")
	(19 "Cmts.User" user "User.Comments")
	(21 "Eco1.User" user "User.Eco1")
	(23 "Eco2.User" user "User.Eco2")
	(25 "Edge.Cuts" user)
	(27 "Margin" user)
	(31 "F.CrtYd" user "F.Courtyard")
	(29 "B.CrtYd" user "B.Courtyard")
	(35 "F.Fab" user)
	(33 "B.Fab" user)
	(39 "User.1" user)
	(41 "User.2" user)
	(43 "User.3" user)
	(45 "User.4" user)
	(47 "User.5" user)
	(49 "User.6" user)
	(51 "User.7" user)
	(53 "User.8" user)
	(55 "User.9" user)
)
'''

# JLCPCB JLC04161H-7628, 1.6 mm, 1 oz outer / 0.5 oz inner, OSP (the finish text only reaches the .gbrjob).
STACKUP_SEXP = '''
(stackup
	(layer "F.SilkS" (type "Top Silk Screen"))
	(layer "F.Paste" (type "Top Solder Paste"))
	(layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))
	(layer "F.Cu" (type "copper") (thickness 0.035))
	(layer "dielectric 1" (type "prepreg") (thickness 0.2104) (material "FR4") (epsilon_r 4.6) (loss_tangent 0.02))
	(layer "In1.Cu" (type "copper") (thickness 0.0152))
	(layer "dielectric 2" (type "core") (thickness 1.065) (material "FR4") (epsilon_r 4.6) (loss_tangent 0.02))
	(layer "In2.Cu" (type "copper") (thickness 0.0152))
	(layer "dielectric 3" (type "prepreg") (thickness 0.2104) (material "FR4") (epsilon_r 4.6) (loss_tangent 0.02))
	(layer "B.Cu" (type "copper") (thickness 0.035))
	(layer "B.Mask" (type "Bottom Solder Mask") (thickness 0.01))
	(layer "B.Paste" (type "Bottom Solder Paste"))
	(layer "B.SilkS" (type "Bottom Silk Screen"))
	(copper_finish "OSP")
	(dielectric_constraints no)
)
'''

SETUP_TAIL_SEXP = '''
(pad_to_mask_clearance 0)
(allow_soldermask_bridges_in_footprints no)
(tenting front back)
(grid_origin 80 61)
(aux_axis_origin 80 130)
(pcbplotparams
	(layerselection 0x00000000_00000000_55555555_5755f5ff)
	(plot_on_all_layers_selection 0x00000000_00000000_00000000_00000000)
	(disableapertmacros no)
	(usegerberextensions no)
	(usegerberattributes yes)
	(usegerberadvancedattributes yes)
	(creategerberjobfile yes)
	(dashed_line_dash_ratio 12.000000)
	(dashed_line_gap_ratio 3.000000)
	(svgprecision 4)
	(plotframeref no)
	(mode 1)
	(useauxorigin no)
	(hpglpennumber 1)
	(hpglpenspeed 20)
	(hpglpendiameter 15.000000)
	(pdf_front_fp_property_popups yes)
	(pdf_back_fp_property_popups yes)
	(pdf_metadata yes)
	(pdf_single_document no)
	(dxfpolygonmode yes)
	(dxfimperialunits yes)
	(dxfusepcbnewfont yes)
	(psnegative no)
	(psa4output no)
	(plot_black_and_white yes)
	(sketchpadsonfab no)
	(plotpadnumbers no)
	(hidednponfab no)
	(sketchdnponfab yes)
	(crossoutdnponfab yes)
	(subtractmaskfromsilk no)
	(outputformat 1)
	(mirror no)
	(drillshape 1)
	(scaleselection 1)
	(outputdirectory "fab/")
)
'''

# ---------------------------------------------------------------- silkscreen texts
# No "JLCJLCJLCJLC" placeholder: JLCPCB withdrew order-number marking in May 2026 and asks not to add it.
SILK_TEXTS = [
    ('oroc v3', 113.5, 126.5, 0, 'F.SilkS'),
]

# ---------------------------------------------------------------- design rules
DESIGN_RULES = {
    'max_error': 0.005,
    'min_clearance': 0.127,
    'min_connection': 0.0,
    'min_copper_edge_clearance': 0.3,
    'min_groove_width': 0.0,
    'min_hole_clearance': 0.25,
    'min_hole_to_hole': 0.25,
    'min_microvia_diameter': 0.2,
    'min_microvia_drill': 0.1,
    'min_resolved_spokes': 1,
    'min_silk_clearance': 0.0,
    'min_text_height': 0.8,
    'min_text_thickness': 0.08,
    'min_through_hole_diameter': 0.3,
    'min_track_width': 0.127,
    'min_via_annular_width': 0.075,
    'min_via_diameter': 0.45,
    'solder_mask_to_copper_clearance': 0.0,
    'use_height_for_length_calcs': True,
}

TRACK_WIDTHS = [0.0, 0.15, 0.185, 0.2, 0.3, 0.3244, 0.4, 0.6, 0.8, 1.0]
VIA_DIMENSIONS = [{'diameter': 0.0, 'drill': 0.0}, {'diameter': 0.45, 'drill': 0.3}, {'diameter': 0.6, 'drill': 0.3},
                  {'diameter': 0.8, 'drill': 0.4}]
DIFF_PAIR_DIMENSIONS = [{'gap': 0.0, 'via_gap': 0.0, 'width': 0.0}, {'gap': 0.127, 'via_gap': 0.25, 'width': 0.185}]

NETCLASSES = [
    {'name': 'Default', 'clearance': 0.15, 'track_width': 0.2, 'via_diameter': 0.45, 'via_drill': 0.3,
     'diff_pair_width': 0.2, 'diff_pair_gap': 0.25, 'diff_pair_via_gap': 0.25,
     'microvia_diameter': 0.3, 'microvia_drill': 0.1, 'bus_width': 12, 'wire_width': 6, 'line_style': 0,
     'pcb_color': 'rgba(0, 0, 0, 0.000)', 'schematic_color': 'rgba(0, 0, 0, 0.000)', 'priority': 2147483647},
    {'name': 'Power', 'clearance': 0.15, 'track_width': 0.4, 'via_diameter': 0.6, 'via_drill': 0.3,
     'microvia_diameter': 0.3, 'microvia_drill': 0.1, 'pcb_color': 'rgb(255, 0, 0)',
     'schematic_color': 'rgba(0, 0, 0, 0.000)', 'priority': 2},
    {'name': 'PowerHi', 'clearance': 0.15, 'track_width': 0.8, 'via_diameter': 0.8, 'via_drill': 0.4,
     'microvia_diameter': 0.3, 'microvia_drill': 0.1, 'pcb_color': 'rgb(255, 80, 80)',
     'schematic_color': 'rgba(0, 0, 0, 0.000)', 'priority': 3},
    {'name': 'RF', 'clearance': 0.15, 'track_width': 0.3244, 'via_diameter': 0.45, 'via_drill': 0.3,
     'pcb_color': 'rgb(255, 153, 0)', 'schematic_color': 'rgba(0, 0, 0, 0.000)', 'priority': 0},
    {'name': 'USB', 'clearance': 0.127, 'track_width': 0.185, 'via_diameter': 0.45, 'via_drill': 0.3,
     'diff_pair_width': 0.185, 'diff_pair_gap': 0.127, 'diff_pair_via_gap': 0.25,
     'pcb_color': 'rgb(0, 153, 255)', 'schematic_color': 'rgba(0, 0, 0, 0.000)', 'priority': 1},
]

POWER_NETS = ['VBAT', '+3.3V', 'VBUS', '+3V3_USB',
              '/Power and USB/BAT+', '/Power and USB/BAT_MID',
              'VDD_EXT', 'Net-(U1-SW)']
POWER_HI_NETS = ['+3V8', '/Power and USB/+3V8_BUCK', 'VBAT_MODEM']
RF_NETS = ['Net-(U7-ANT_MAIN)', 'Net-(J5-In)']
USB_PAIRS = [('USB1_D+', 'USB1_D-')]
USB_NETS = [n for pair in USB_PAIRS for n in pair]

NETCLASS_PATTERNS = ([{'netclass': 'Power', 'pattern': n} for n in POWER_NETS]
                     + [{'netclass': 'PowerHi', 'pattern': n} for n in POWER_HI_NETS]
                     + [{'netclass': 'RF', 'pattern': n} for n in RF_NETS]
                     + [{'netclass': 'USB', 'pattern': n} for n in USB_NETS])

BATTERY_NETS = ['/Power and USB/BAT+', 'Net-(BT1-BT1-)']
# M_BOOT_CFG runs from the modem corner past the U.FL connector to its test pad; it is routed by hand
# so that it stays outside the ground-via ring around J5 (the autorouter cut through the ring).
HAND_ROUTED = set(USB_NETS) | set(RF_NETS) | set(BATTERY_NETS) | {'M_BOOT_CFG', 'M_RESET'}

PRIORITY_NETS = [['SWDIO', 'SWDCK'], ['FLASH_CS', 'SIM_RST', 'SIM_CLK'], ['UART_TX', 'UART_RX']]

# Custom DRC rules (oroc_v3.kicad_dru).
DRU_TEXT = '''(version 1)

# oroc_v3 custom rules -- generated by tools/pcbgen/generate.py, do not edit here.

(rule "usb_diff_pair_gap"
	(condition "A.NetClass == 'USB' && B.NetClass == 'USB' && A.inDiffPair('*')")
	(layer outer)
	(constraint diff_pair_gap (min 0.12mm) (opt 0.127mm) (max 0.15mm)))

(rule "usb_diff_pair_uncoupled"
	(condition "A.NetClass == 'USB'")
	(constraint diff_pair_uncoupled (max 6mm)))

(rule "usb_track_width"
	(condition "A.NetClass == 'USB'")
	(layer outer)
	(constraint track_width (min 0.17mm) (opt 0.185mm) (max 0.2mm)))

(rule "usb_skew"
	(condition "A.NetClass == 'USB'")
	(constraint skew (max 0.5mm) (within_diff_pairs)))

# The USB-C receptacle footprint has 0.1 mm between its ganged GND/VBUS pads (JLC
# minimum spacing on 4-layer boards is 0.09 mm).
(rule "usb_c_connector_pads"
	(condition "A.Reference == 'J3' && B.Reference == 'J3'")
	(constraint clearance (min 0.09mm)))

(rule "rf_no_inner_layers"
	(condition "A.NetClass == 'RF'")
	(layer inner)
	(constraint disallow track via))

(rule "rf_pour_gap"
	(condition "A.NetClass == 'RF' && B.Type == 'Zone'")
	(constraint clearance (min 1.0mm)))

(rule "rf_track_width"
	(condition "A.NetClass == 'RF'")
	(layer outer)
	(constraint track_width (min 0.32mm) (opt 0.3244mm) (max 0.33mm)))
'''

# ---------------------------------------------------------------- zones
ZONES = [
    ('GND', ['In1.Cu'], 0, 'GND_In1'),
    ('GND', ['In2.Cu'], 0, 'GND_In2'),
    ('GND', ['F.Cu'], 0, 'GND_top'),
    ('GND', ['B.Cu'], 0, 'GND_bottom'),
]

# Antenna keepouts for U6 (RF-BM-2340B1 placed at x = 160.25, y = 95.5, rot = -90):
# last pad column sits at x = 167.64, PCB antenna starts at x = 168.3 and overhangs past x = 170.0.
RULE_AREAS = [
    ('antenna_keepout_inner_bottom', ['In1.Cu', 'In2.Cu', 'B.Cu'], (164.6, 84.7, 170.0, 106.3),
     ('tracks', 'vias', 'copperpour')),
    ('antenna_keepout_top', ['F.Cu'], (168.3, 84.7, 170.0, 106.3), ('tracks', 'vias', 'copperpour')),
    ('antenna_keepout_top_body', ['F.Cu'], (164.6, 89.6, 170.0, 101.4), ('tracks', 'vias', 'copperpour')),
    # SIM holder J6 (SMN-303 at (132.0, 70.0), rot 180): the XUNPU drawing marks two rows of three areas
    # under the contact springs "NO PATTERN AND VIA HOLE IN THIS AREA".  Footprint-local they span
    # x -4.36..2.02 / y -1.41..1.38 and x -4.65..2.21 / y 3.96..7.46; these are the same areas in board
    # coordinates plus 0.1 mm.  They move with J6.
    ('sim_contact_keepout_inner_row', ['F.Cu'], (129.88, 68.52, 136.46, 71.80), ('tracks', 'vias', 'copperpour')),
    ('sim_contact_keepout_mouth_row', ['F.Cu'], (129.69, 62.44, 136.75, 66.60), ('tracks', 'vias', 'copperpour')),
    # SIMCom A7683E Hardware Design V1.04 Fig. 33 marks two 'Keep out of Area' regions under the module
    # (the module has exposed pads there): 2.15 x 5.30 mm behind the antenna pins 30-33 and a 1 x 1 mm
    # square at the pin-1 corner.  Board coordinates for U7 at (135.2, 102.5), rot -90.  No track, via or
    # pour on the top layer.  They move with U7.
    ('simcom_keepout_antenna', ['F.Cu'], (137.5, 107.15, 142.8, 109.3), ('tracks', 'vias', 'copperpour')),
    ('simcom_keepout_pin1', ['F.Cu'], (141.2, 95.65, 142.4, 96.85), ('tracks', 'vias', 'copperpour')),   # 1 x 1 mm + 0.1 mm
    # Keep vias from punching In1.Cu along the LTE RF microstrip down to J5.  It starts below the modem
    # pad row so that the ground pads beside the antenna pad (U7.31, U7.33) keep their vias at y = 110.475.
    ('j5_rf_corridor_keepout', ['In1.Cu'], (139.0, 111.0, 141.2, 121.4), ('vias',)),
]
ZONE_CLEARANCE = 0.2
ZONE_MIN_THICKNESS = 0.2
ZONE_THERMAL_GAP = 0.25
ZONE_THERMAL_BRIDGE = 0.3
