"""Board-level design data for oroc_v3: 100.0 x 55.5 mm outline, 4 v1 holes, stackup, netclasses, zones, rules.

Everything here is design intent and is committed; generate.py turns it into the
.kicad_pcb / .kicad_pro / .kicad_dru files.
"""
from common import parse

BOARD_THICKNESS = 1.6
PAPER = 'A4'

# ---------------------------------------------------------------- outline + holes
# 100.0 x 55.5 mm rectangle at (75.0, 67.5) -> (175.0, 123.0): trims the two 5 mm right-edge
# corner ears of v1/v2 so the board stays <= 100 x 100 mm ($0 4-layer engineering fee at JLCPCB;
# $7 flat instead of $29.70). The 4 left/middle 2.5 mm mounting holes remain at the exact v1
# enclosure coordinates, and U6's PCB antenna overhangs past x = 175.0 into the same cavity.
OUTLINE_SEXP = '''
(gr_line (start 175 67.5) (end 75 67.5) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "1c6d3b6e-c2e5-464a-9927-2efad16c31d6"))
(gr_line (start 75 67.5) (end 75 123) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "29683e47-d46f-413e-a703-03e52952d9b4"))
(gr_line (start 75 123) (end 175 123) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "4194adcc-b1d3-42ca-a186-22ba6c4f7aa6"))
(gr_line (start 175 123) (end 175 67.5) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "8af224e8-6dbf-43b5-bc41-093d46681de7"))
(gr_circle (center 127.75 120.25) (end 127.75 121.5) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts") (uuid "75d63301-50a6-448b-a3d8-b57afa669853"))
(gr_circle (center 77.75 70.25) (end 77.75 71.5) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts") (uuid "835fcf53-c1e4-4b75-b550-d14683c1ff95"))
(gr_circle (center 127.75 70.25) (end 127.75 71.5) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts") (uuid "a2dcc20f-7b95-40a4-8ab6-2c85ebd4fdaf"))
(gr_circle (center 77.75 120.25) (end 77.75 121.5) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts") (uuid "ece9a793-654f-4150-b035-6978aae518c7"))
'''

BBOX = (75.0, 67.5, 175.0, 123.0)
HOLES = [(77.75, 70.25), (77.75, 120.25), (127.75, 70.25), (127.75, 120.25)]
HOLE_R = 1.25                 # drawn radius (2.5 mm hole)
HOLE_KEEPOUT_R = 3.25
HOLE_CHECK_R = 2.25           # checks.py: courtyards must stay this far from a hole centre
EDGE_MARGIN = 0.5
OVERHANG_OK = {'U6'}          # the CC2340 module's PCB antenna overhangs the right edge (x = 175.0)


def outline_items():
    return parse('(items' + OUTLINE_SEXP + ')')[1:]


def inside_board(x, y, margin=0.0):
    x0, y0, x1, y1 = BBOX
    return (x0 + margin <= x <= x1 - margin) and (y0 + margin <= y <= y1 - margin)


def near_hole(x, y, r=HOLE_KEEPOUT_R):
    return any((x - hx) ** 2 + (y - hy) ** 2 < r * r for hx, hy in HOLES)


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

# JLCPCB JLC04161H-7628, 1.6 mm, 1 oz outer / 0.5 oz inner, Lead-Free HASL (Economic PCBA).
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
	(copper_finish "HAL lead-free")
	(dielectric_constraints no)
)
'''

SETUP_TAIL_SEXP = '''
(pad_to_mask_clearance 0)
(allow_soldermask_bridges_in_footprints no)
(tenting front back)
(grid_origin 75 67.5)
(aux_axis_origin 75 123)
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
SILK_TEXTS = [
    ('oroc v3', 105.1, 120.95, 0, 'F.SilkS'),
    ('JLCJLCJLCJLC', 117.1, 120.8, 0, 'B.SilkS'),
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
HAND_ROUTED = set(USB_NETS) | set(RF_NETS) | set(BATTERY_NETS)

PRIORITY_NETS = [['SWDIO', 'FLASH_SCLK'], ['UART_TX', 'UART_RX']]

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

# Antenna keepouts for U6 (RF-BM-2340B1 placed at x = 165.25, y = 95.5, rot = -90):
# last pad column sits at x = 172.64, PCB antenna starts at x = 173.3 and overhangs past x = 175.0.
RULE_AREAS = [
    ('antenna_keepout_inner_bottom', ['In1.Cu', 'In2.Cu', 'B.Cu'], (169.6, 84.7, 175.0, 106.3),
     ('tracks', 'vias', 'copperpour')),
    ('antenna_keepout_top', ['F.Cu'], (173.3, 84.7, 175.0, 106.3), ('tracks', 'vias', 'copperpour')),
    ('antenna_keepout_top_body', ['F.Cu'], (169.6, 89.6, 175.0, 101.4), ('tracks', 'vias', 'copperpour')),
]
ZONE_CLEARANCE = 0.2
ZONE_MIN_THICKNESS = 0.2
ZONE_THERMAL_GAP = 0.25
ZONE_THERMAL_BRIDGE = 0.3
