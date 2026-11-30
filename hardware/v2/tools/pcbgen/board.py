"""Board-level design data for oroc_v2: outline, holes, stackup, netclasses, zones, rules.

Everything here is design intent and is committed; generate.py turns it into the
.kicad_pcb / .kicad_pro / .kicad_dru files.
"""
from common import parse

BOARD_THICKNESS = 1.6
PAPER = 'A4'

# ---------------------------------------------------------------- outline + holes
# The 16 Edge.Cuts items of the v1 board, verbatim (uuids included so the items are
# stable across regenerations): 105.5 x 55.5 mm rectangle at (75, 67.5), the right
# edge has a 5 mm deep recess between y = 77.5 and 113 with four R2.5 corner arcs,
# and six 2.5 mm mounting holes drawn as Edge.Cuts circles.
OUTLINE_SEXP = '''
(gr_line (start 180.5 67.5) (end 75 67.5) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "1c6d3b6e-c2e5-464a-9927-2efad16c31d6"))
(gr_line (start 75 67.5) (end 75 123) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "29683e47-d46f-413e-a703-03e52952d9b4"))
(gr_line (start 75 123) (end 180.5 123) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "4194adcc-b1d3-42ca-a186-22ba6c4f7aa6"))
(gr_line (start 175.5 113) (end 175.5 77.5) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "8af224e8-6dbf-43b5-bc41-093d46681de7"))
(gr_line (start 180.5 72.5) (end 180.5 67.5) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "98d39379-b2a2-490f-a3b4-f0b0baea79b9"))
(gr_line (start 180.5 123) (end 180.5 118) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "a6b4bbde-129d-401a-b5ef-30b883f33142"))
(gr_arc (start 180.5 72.5) (mid 179.767767 74.267767) (end 178 75) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "519bbd9d-dcca-4c1b-be3d-c976fb69987a"))
(gr_arc (start 175.5 77.5) (mid 176.232233 75.732233) (end 178 75) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "c66808df-571f-4038-98d3-62a67621f62d"))
(gr_arc (start 178 115.5) (mid 176.232233 114.767767) (end 175.5 113) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "e7fda8ab-453e-458f-9b56-5a3ab1fdef6e"))
(gr_arc (start 178 115.5) (mid 179.767767 116.232233) (end 180.5 118) (stroke (width 0.05) (type default)) (layer "Edge.Cuts") (uuid "f28ec681-1029-4891-8b2f-d3040050d005"))
(gr_circle (center 177.75 120.25) (end 177.75 121.5) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts") (uuid "063f0231-e364-4d7d-a9f9-9b4e08a7c7d0"))
(gr_circle (center 127.75 120.25) (end 127.75 121.5) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts") (uuid "75d63301-50a6-448b-a3d8-b57afa669853"))
(gr_circle (center 77.75 70.25) (end 77.75 71.5) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts") (uuid "835fcf53-c1e4-4b75-b550-d14683c1ff95"))
(gr_circle (center 127.75 70.25) (end 127.75 71.5) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts") (uuid "a2dcc20f-7b95-40a4-8ab6-2c85ebd4fdaf"))
(gr_circle (center 177.75 70.25) (end 177.75 71.5) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts") (uuid "b484e286-f3b7-46da-8835-641b140ec9cb"))
(gr_circle (center 77.75 120.25) (end 77.75 121.5) (stroke (width 0.05) (type default)) (fill no) (layer "Edge.Cuts") (uuid "ece9a793-654f-4150-b035-6978aae518c7"))
'''

# Bounding box of the outline and the recess on the right edge (x > RECESS_X between
# RECESS_Y0..RECESS_Y1 is outside the board).
BBOX = (75.0, 67.5, 180.5, 123.0)
RECESS_X, RECESS_Y0, RECESS_Y1 = 175.5, 77.5, 113.0
HOLES = [(77.75, 70.25), (77.75, 120.25), (127.75, 70.25), (127.75, 120.25), (177.75, 70.25), (177.75, 120.25)]
HOLE_R = 1.25                 # drawn radius (2.5 mm hole)
HOLE_KEEPOUT_R = 3.25         # screw head / standoff: no new footprints inside this radius (seeding)
HOLE_CHECK_R = 2.25           # checks.py: courtyards must stay this far from a hole centre
EDGE_MARGIN = 0.5             # courtyard to board edge (seeding)
OVERHANG_OK = {'U6'}          # the CC2340 module's PCB antenna hangs over the right-edge recess


def outline_items():
    """The Edge.Cuts items as parsed s-expression nodes."""
    return parse('(items' + OUTLINE_SEXP + ')')[1:]


def inside_board(x, y, margin=0.0):
    x0, y0, x1, y1 = BBOX
    if not (x0 + margin <= x <= x1 - margin and y0 + margin <= y <= y1 - margin):
        return False
    if x > RECESS_X - margin and RECESS_Y0 - margin < y < RECESS_Y1 + margin:
        return False
    return True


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

# JLCPCB JLC04161H-7628, 1.6 mm, 1 oz outer / 0.5 oz inner, ENIG.
# Numbers from JLCPCB's published stackup (7628 prepreg 0.2104 mm, core 1.065 mm, inner
# copper 0.0152 mm); JLC's impedance calculator uses H = 7.1 mil, Er = 4.6 for outer
# layers (solder mask included).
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
	(copper_finish "ENIG")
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
# (text, x, y, rot, layer); the JLC order-number placeholder goes on the back.
SILK_TEXTS = [
    ('oroc v2', 105.1, 120.95, 0, 'F.SilkS'),
    ('JLCJLCJLCJLC', 117.1, 120.8, 0, 'B.SilkS'),
]

# ---------------------------------------------------------------- design rules
# board.design_settings.rules in the .kicad_pro (JLCPCB 4-layer capabilities, with the
# v1 margins kept).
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

# USB class: 90 ohm edge-coupled microstrip on JLC04161H-7628 outer layers.  JLC's
# calculator gives W 0.1704 / S 0.1016 mm at its minimum spacing; we keep the pair gap
# at the board minimum clearance (0.127) and widen the trace accordingly (~0.185 mm).
# Confirm in the JLC impedance calculator before ordering an impedance-controlled run.
# RF class: 50 ohm single-ended microstrip on F.Cu over the solid In1 GND plane.  JLC's
# calculator for JLC04161H-7628 outer layers (H1 7.1 mil pressed prepreg, Er 4.6, T1 1.4 mil,
# solder mask 0.8/0.5 mil Er 3.8) gives 0.3244 mm.  That number assumes no copper beside the
# trace: the F.Cu GND pour at the 0.2 mm zone clearance would make it a coplanar line of
# ~42 ohm, so the "rf_pour_gap" rule below holds the pour 1.0 mm (~5 H) away.
NETCLASSES = [
    {'name': 'Default', 'clearance': 0.15, 'track_width': 0.2, 'via_diameter': 0.45, 'via_drill': 0.3,
     'diff_pair_width': 0.2, 'diff_pair_gap': 0.25, 'diff_pair_via_gap': 0.25,
     'microvia_diameter': 0.3, 'microvia_drill': 0.1, 'bus_width': 12, 'wire_width': 6, 'line_style': 0,
     'pcb_color': 'rgba(0, 0, 0, 0.000)', 'schematic_color': 'rgba(0, 0, 0, 0.000)', 'priority': 2147483647},
    {'name': 'Power', 'clearance': 0.15, 'track_width': 0.4, 'via_diameter': 0.6, 'via_drill': 0.3,
     'microvia_diameter': 0.3, 'microvia_drill': 0.1, 'pcb_color': 'rgb(255, 0, 0)',
     'schematic_color': 'rgba(0, 0, 0, 0.000)', 'priority': 2},
    # Modem rail: SIM7080G draws ~2 A bursts (ms, from the 100 uF at its pins); 0.8 mm
    # tracks (~1.6 A continuous on 1 oz outer copper for a 10 C rise, ~40 mohm over the
    # 50 mm run) and 0.8 mm vias from the buck through J2/U2 to U7 pins 34/35 and the bulk
    # caps.  1.0 mm made the top edge (hole at 127.75,70.25 + VBUS) unroutable for Freerouting;
    # if you want more, draw a +3V8 pour by hand over the J2 -> U7 run and lock it.
    {'name': 'PowerHi', 'clearance': 0.15, 'track_width': 0.8, 'via_diameter': 0.8, 'via_drill': 0.4,
     'microvia_diameter': 0.3, 'microvia_drill': 0.1, 'pcb_color': 'rgb(255, 80, 80)',
     'schematic_color': 'rgba(0, 0, 0, 0.000)', 'priority': 3},
    {'name': 'RF', 'clearance': 0.15, 'track_width': 0.3244, 'via_diameter': 0.45, 'via_drill': 0.3,
     'pcb_color': 'rgb(255, 153, 0)', 'schematic_color': 'rgba(0, 0, 0, 0.000)', 'priority': 0},
    {'name': 'USB', 'clearance': 0.127, 'track_width': 0.185, 'via_diameter': 0.45, 'via_drill': 0.3,
     'diff_pair_width': 0.185, 'diff_pair_gap': 0.127, 'diff_pair_via_gap': 0.25,
     'pcb_color': 'rgb(0, 153, 255)', 'schematic_color': 'rgba(0, 0, 0, 0.000)', 'priority': 1},
]

POWER_NETS = ['VBAT', '+3.3V', 'VBUS', '+3V3_USB', 'USB_VBUS',
              '/Power and USB/BAT+', '/Power and USB/BAT_MID',
              'MCU_VCC', 'VDD_EXT', 'Net-(U1-SW)']
POWER_HI_NETS = ['+3V8', '/Power and USB/+3V8_BUCK']
RF_NETS = ['Net-(U7-RF_ANT)', 'Net-(J5-In)']
USB_PAIRS = [('/Power and USB/USBC_D+', '/Power and USB/USBC_D-'),
             ('/Power and USB/USB0_D+', '/Power and USB/USB0_D-'),
             ('USB1_D+', 'USB1_D-'),
             ('USB2_D+', 'USB2_D-')]
USB_NETS = [n for pair in USB_PAIRS for n in pair]

# Explicit net names (no wildcards: KiCad treats '(' '+' in patterns as regex otherwise).
NETCLASS_PATTERNS = ([{'netclass': 'Power', 'pattern': n} for n in POWER_NETS]
                     + [{'netclass': 'PowerHi', 'pattern': n} for n in POWER_HI_NETS]
                     + [{'netclass': 'RF', 'pattern': n} for n in RF_NETS]
                     + [{'netclass': 'USB', 'pattern': n} for n in USB_NETS])

# Nets that are routed by hand in KiCad, locked, and read back into routes/locked.kicad_tracks.
# The autorouter never touches these; checks.py requires them to be fully routed.  USB
# pairs: Freerouting routes the two nets of a pair independently (no coupling/skew control).
# RF: two short 50 ohm microstrips (0.3244 mm, pour held off by rule) with GND vias either
# side.  Power rails are autorouted with the Power
# netclass (0.4 mm, 0.6 mm vias); route one by hand and lock it if you want it elsewhere.
# GND is not listed: the four GND pours plus stitch.py vias take care of it (locked GND
# copper is still read back).
# The battery nets are "hand routed" by power_copper.py: wide copper generated from the
# pad positions (BT1 pad 1 -> J1 pin 1 2 mm on B.Cu, the BT1 series link 3 mm on both
# outer layers, J1 -> Q1 0.8 mm on F.Cu).  No autorouter, no via in the battery path.
BATTERY_NETS = ['/Power and USB/BAT+', 'Net-(BT1-BT1-)']
HAND_ROUTED = set(USB_NETS) | set(RF_NETS) | set(BATTERY_NETS)

# Nets Freerouting routes first, before everything else (autoroute.py stage 1): a list of
# groups, each routed on top of the previous ones.  For nets whose pins it otherwise boxes
# in with its own tracks and then gives up on: UART_RTS (U8 pin 13 to the U6 top row, walled
# in by MCU_VCC if that is routed first; UART_TX on pin 14 sits between the priority pins 13
# and 15 and gets boxed in the same way), SWDIO at J4, MCU_VCC at U6 pad 12.  Do not add
# long nets (VBUS, HALL_OUT): routed first they take the straight corridors and leave a
# dozen signals unroutable.  Only used by a full `--reroute`; see docs/pcb-workflow.md for
# the cheaper option when a small change breaks the cached routing.
PRIORITY_NETS = [['UART_RTS', 'UART_TX'], ['SWDIO', 'MCU_VCC']]

# Custom DRC rules (oroc_v2.kicad_dru).
DRU_TEXT = '''(version 1)

# oroc_v2 custom rules -- generated by tools/pcbgen/generate.py, do not edit here.

(rule "usb_diff_pair_gap"
	(condition "A.NetClass == 'USB' && B.NetClass == 'USB' && A.inDiffPair('*')")
	(layer outer)
	(constraint diff_pair_gap (min 0.12mm) (opt 0.127mm) (max 0.15mm)))

(rule "usb_diff_pair_uncoupled"
	(condition "A.NetClass == 'USB'")
	(constraint diff_pair_uncoupled (max 5mm)))

# J3 -> U3: the USB-C receptacle's interleaved A6/B6/A7/B7 pads force one crossing, which
# costs 5.3 mm of uncoupled length on that pair alone (later rules take precedence).
(rule "usb_c_diff_pair_uncoupled"
	(condition "A.NetName == '/Power and USB/USBC_D+' || A.NetName == '/Power and USB/USBC_D-'")
	(constraint diff_pair_uncoupled (max 5.5mm)))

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

# The RF trace width (0.3244 mm) is JLC's 50 ohm microstrip for this stackup, which assumes
# no copper beside the trace.  Keep the GND pours 1.0 mm (~5 dielectric heights) away so the
# line is not turned into a ~42 ohm coplanar waveguide; pads and vias keep the normal clearance.
(rule "rf_pour_gap"
	(condition "A.NetClass == 'RF' && B.Type == 'Zone'")
	(constraint clearance (min 1.0mm)))

(rule "rf_track_width"
	(condition "A.NetClass == 'RF'")
	(layer outer)
	(constraint track_width (min 0.32mm) (opt 0.3244mm) (max 0.33mm)))
'''

# ---------------------------------------------------------------- zones
# (net, layers, priority, name); polygon = full board bbox (KiCad clips to the outline).
ZONES = [
    ('GND', ['In1.Cu'], 0, 'GND_In1'),
    ('GND', ['In2.Cu'], 0, 'GND_In2'),
    ('GND', ['F.Cu'], 0, 'GND_top'),
    ('GND', ['B.Cu'], 0, 'GND_bottom'),
]

# Rule areas (keepouts).  (name, layers, (x0, y0, x1, y1), what is NOT allowed).
# The RF-BM-2340B1 (U6) module is 22.5 x 15.6 mm; its last pad column is at x = 173.14 and
# the PCB antenna is the pad-free end beyond it: x 173.8..180.6, y 87.7..103.3, of which
# only 173.8..175.5 is over the board (the rest hangs over the right-edge recess).  Per the
# module datasheet: no copper on any layer under the antenna plus ~3 mm around it on the
# board side.  Inner/bottom: everything right of x = 170.1.  F.Cu carries the module's own
# pads 1..3 / 28..30 at x 170.6..173.1, so the top keepout is the antenna strip itself plus
# the pad-free area between those pad rows; the pad escapes (USB_SEL, CC_USB_RX) leave the
# rows outwards, away from the antenna.
RULE_AREAS = [
    ('antenna_keepout_inner_bottom', ['In1.Cu', 'In2.Cu', 'B.Cu'], (170.1, 84.7, 175.5, 106.3),
     ('tracks', 'vias', 'copperpour')),
    ('antenna_keepout_top', ['F.Cu'], (173.8, 84.7, 175.5, 106.3), ('tracks', 'vias', 'copperpour')),
    ('antenna_keepout_top_body', ['F.Cu'], (170.1, 89.6, 175.5, 101.4), ('tracks', 'vias', 'copperpour')),
]
ZONE_CLEARANCE = 0.2
ZONE_MIN_THICKNESS = 0.2
ZONE_THERMAL_GAP = 0.25
ZONE_THERMAL_BRIDGE = 0.3
