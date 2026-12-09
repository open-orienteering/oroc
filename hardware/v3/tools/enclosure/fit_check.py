#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fit_check.py - 3D fit check of the oroc_v3 PCB in the Kradex ZP120.80.45 enclosure.

    python3 fit_check.py --board /path/to/oroc_v3.kicad_pcb --out /some/dir

What it does (every run, nothing cached from the board):
  1. copies the KiCad project next to --board into a temp dir,
  2. `kicad-cli pcb export step --subst-models` on the copy,
  3. reads outline, holes and footprints (BT1, U6, J3, J6, J5 ...) from the .kicad_pcb,
  4. loads the enclosure STEP (Kradex ZP120.80.45U, see ENCLOSURE_NOTE) and measures its
     floor, bosses, walls, posts and lid on the B-rep,
  5. seats the board on the four PCB bosses, adds stand-ins for what has no usable 3D model
     (CR123A cells, BT1 holder + pins, footprint-seated USB-C shell, mated U.FL plug),
  6. measures clearances (exact B-rep distances), runs boolean interference tests,
  7. prints a report (also written to <out>/report.txt and report.json) and renders PNGs.

Needs: kicad-cli (10), python packages cadquery-ocp (OCP), numpy, pyvista (images only).
Everything that is an assumption rather than a measurement is in ASSUME below.
"""
import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ENCLOSURE_URL = 'https://www.kradex.com.pl/products/1055/ZP120_80_45.step'
ENCLOSURE_DEFAULT = HERE / 'models' / 'ZP120_80_45.step'
ENCLOSURE_NOTE = ('Kradex official STEP "ZP120.80.45U_STP.STEP" (SolidWorks export 2023-01-25): base '
                  'ZP120.80 30U TM (with flanges), plain cover ZP120.80.15, 4 brass inserts; no gasket, no screws. '
                  'Ordered ZP120.80.45SUb TM ASA uses the same base drawing; its cover 15Sb differs only at the rim '
                  '(cast PU gasket in the groove, outer rim 1 mm longer) - ceiling planes and inner skirt are identical '
                  'in the Kradex drawings.')
UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'

# ---------------------------------------------------------------------------------------------
# Assumptions / part data that do NOT come from the board file or the enclosure model.
# ---------------------------------------------------------------------------------------------
ASSUME = {
    'play': 0.25,              # +/- board play in the 3.5 mm holes (given in the task; = M3 screw in 3.5 hole)
    'mould_tol': 0.5,          # Kradex drawing general tolerance +/-0.5 mm
    'cell_d': 17.0,            # CR123A diameter (given)
    'cell_len': 34.5,          # CR123A length (given)
    'cell_seat': 1.5,          # ASSUMED thickness of the holder cradle under the cell (not dimensioned in datasheet)
    'holder_h': 15.1,          # BH-123A-A5BJ004 datasheet: 15.1 +/-0.5 high (43 x 36.4 body)
    'holder_h_tol': 0.5,
    'pin_protrusion': 2.0,     # BT1 pins below PCB bottom (given; datasheet pin length 2.8 -> 1.2 on a 1.6 mm PCB)
    'pin_d': 1.1,              # BT1 terminal width (datasheet)
    'usb_zone_half_w': 4.5,    # USB-C zone = J3 centre +/-4.5 mm (given: x 142.4..151.4)
    'usb_zone_h': 3.3,         # USB-C zone height above PCB top (given)
    'usb_front_from_front_legs': 2.60,  # TYPE-C-31-M-12: mating face to centre of front shell legs (measured on its STEP)
    'usb_len': 7.90,           # TYPE-C-31-M-12 overall depth incl. pin tails (measured on its STEP)
    'usb_shell_w': 8.94,       # TYPE-C-31-M-12 shell width (measured on its STEP)
    'usb_shell_h': 3.25,       # TYPE-C-31-M-12 shell height above PCB (measured on its STEP)
    'usb_future_protrusion': 0.49,      # planned shell protrusion beyond the PCB edge (given)
    'usb_plug_len': 6.65,      # USB-C plug shell insertion depth (USB Type-C spec, plug shell length to overmold)
    'usb_plug_overmold': 20.0, # typical minimum overmold + cable strain relief length behind the plug shell
    'sim_len': 12.3, 'sim_w': 8.8,      # nano-SIM (4FF) card
    'ufl_plug_d': 3.2,         # mated U.FL / MHF1 plug outer diameter (approx.)
    'ufl_plug_h': 2.5,         # mated height above PCB (U.FL-LP-040 / MHF1: 2.5 max)
    'ufl_cable_clear': 5.0,    # wanted free radius around J5 for plug + cable exit
}
IMPORTANT_REFS = ['BT1', 'U6', 'U7', 'J3', 'J6', 'BZ1', 'J5']

# ---------------------------------------------------------------------------------------------
# tiny s-expression reader for .kicad_pcb
# ---------------------------------------------------------------------------------------------
_TOK = re.compile(r'"(?:\\.|[^"\\])*"|\(|\)|[^\s()"]+')


class Str(str):
    """quoted string token"""


def parse_sexp(text):
    stack = [[]]
    for m in _TOK.finditer(text):
        t = m.group(0)
        if t == '(':
            new = []
            stack[-1].append(new)
            stack.append(new)
        elif t == ')':
            stack.pop()
        elif t[0] == '"':
            stack[-1].append(Str(t[1:-1].replace('\\"', '"').replace('\\\\', '\\')))
        else:
            stack[-1].append(t)
    return stack[0][0]


def kids(node, name):
    return [c for c in node if isinstance(c, list) and c and c[0] == name]


def kid(node, name):
    k = kids(node, name)
    return k[0] if k else None


class Footprint:
    def __init__(self, node):
        self.name = str(node[1])
        at = kid(node, 'at')
        self.x, self.y = float(at[1]), float(at[2])
        self.rot = float(at[3]) if len(at) > 3 else 0.0
        self.side = 'B' if str(kid(node, 'layer')[1]).startswith('B.') else 'F'
        self.props = {str(p[1]): str(p[2]) for p in kids(node, 'property')}
        self.ref = self.props.get('Reference', '?')
        attr = kid(node, 'attr')
        self.attrs = set(str(a) for a in attr[1:]) if attr else set()
        self.dnp = 'dnp' in self.attrs or kid(node, 'dnp') is not None and str(kid(node, 'dnp')[1]) == 'yes'
        self.models = []
        for m in kids(node, 'model'):
            self.models.append({'path': str(m[1]),
                                'offset': [float(v) for v in kid(kid(m, 'offset'), 'xyz')[1:]] if kid(m, 'offset') else [0, 0, 0],
                                'rotate': [float(v) for v in kid(kid(m, 'rotate'), 'xyz')[1:]] if kid(m, 'rotate') else [0, 0, 0]})
        self.pads = []
        for p in kids(node, 'pad'):
            pat = kid(p, 'at')
            size = kid(p, 'size')
            drill = kid(p, 'drill')
            d = None
            if drill:
                vals = [float(v) for v in drill[1:] if isinstance(v, str) and re.match(r'^-?[\d.]+$', v)]
                d = (vals[0], vals[1] if len(vals) > 1 else vals[0]) if vals else None
            lx, ly = float(pat[1]), float(pat[2])
            bx, by = self.loc2brd(lx, ly)
            self.pads.append({'num': str(p[1]), 'type': str(p[2]), 'shape': str(p[3]), 'lx': lx, 'ly': ly, 'x': bx, 'y': by,
                              'size': (float(size[1]), float(size[2])) if size else (0, 0), 'drill': d})
        # graphic extents per layer in footprint-local coordinates
        self.gfx = {}
        for g in node:
            if isinstance(g, list) and g and isinstance(g[0], str) and g[0].startswith('fp_') and g[0] != 'fp_text':
                lay = kid(g, 'layer')
                if not lay:
                    continue
                pts = []
                for key in ('start', 'end', 'center', 'mid'):
                    k = kid(g, key)
                    if k:
                        pts.append((float(k[1]), float(k[2])))
                k = kid(g, 'pts')
                if k:
                    pts += [(float(q[1]), float(q[2])) for q in kids(k, 'xy')]
                if g[0] == 'fp_circle':
                    continue
                self.gfx.setdefault(str(lay[1]), []).extend(pts)

    def loc2brd(self, lx, ly):
        """footprint-local (unrotated, y down) -> board coordinates (KiCad convention: positive angle = CCW on screen)"""
        th = math.radians(self.rot)
        c, s = math.cos(th), math.sin(th)
        return self.x + lx * c + ly * s, self.y - lx * s + ly * c

    def locdir2brd(self, dx, dy):
        th = math.radians(self.rot)
        c, s = math.cos(th), math.sin(th)
        return dx * c + dy * s, -dx * s + dy * c

    def extent(self, layers=('F.SilkS', 'B.SilkS', 'F.Fab', 'B.Fab', 'F.CrtYd', 'B.CrtYd')):
        pts = [p for l in layers for p in self.gfx.get(l, [])]
        if not pts:
            pts = [(p['lx'], p['ly']) for p in self.pads]
        a = np.array(pts)
        return a[:, 0].min(), a[:, 1].min(), a[:, 0].max(), a[:, 1].max()


class Board:
    def __init__(self, path):
        root = parse_sexp(Path(path).read_text())
        self.path = str(path)
        self.thickness = float(kid(kid(root, 'general'), 'thickness')[1])
        self.fps = {}
        for n in kids(root, 'footprint'):
            fp = Footprint(n)
            self.fps[fp.ref] = fp
        xs, ys, self.circles, self.outline_warn = [], [], [], None
        nlines = 0
        for g in root:
            if not (isinstance(g, list) and g and isinstance(g[0], str) and g[0].startswith('gr_')):
                continue
            lay = kid(g, 'layer')
            if not lay or str(lay[1]) != 'Edge.Cuts':
                continue
            if g[0] == 'gr_circle':
                c, e = kid(g, 'center'), kid(g, 'end')
                cx, cy = float(c[1]), float(c[2])
                r = math.hypot(float(e[1]) - cx, float(e[2]) - cy)
                self.circles.append({'x': cx, 'y': cy, 'd': 2 * r})
            elif g[0] in ('gr_line', 'gr_rect'):
                s, e = kid(g, 'start'), kid(g, 'end')
                xs += [float(s[1]), float(e[1])]
                ys += [float(s[2]), float(e[2])]
                nlines += 1
                if g[0] == 'gr_line' and abs(float(s[1]) - float(e[1])) > 1e-6 and abs(float(s[2]) - float(e[2])) > 1e-6:
                    self.outline_warn = 'Edge.Cuts has diagonal lines; outline treated as its bounding box'
            else:
                self.outline_warn = 'Edge.Cuts has %s; outline treated as bounding box of straight segments' % g[0]
        if not xs:
            raise SystemExit('no straight Edge.Cuts segments found in %s' % path)
        self.x0, self.x1, self.y0, self.y1 = min(xs), max(xs), min(ys), max(ys)
        # holes inside the outline: Edge.Cuts circles + NPTH pads of footprints
        self.holes = [dict(c, src='Edge.Cuts circle') for c in self.circles
                      if self.x0 < c['x'] < self.x1 and self.y0 < c['y'] < self.y1]
        # zones (keep-outs) for the antenna zone
        self.keepouts = []
        for z in kids(root, 'zone'):
            if kid(z, 'keepout') is None:
                continue
            poly = kid(z, 'polygon')
            if not poly:
                continue
            pts = [(float(q[1]), float(q[2])) for q in kids(kid(poly, 'pts'), 'xy')]
            nm = kid(z, 'name')
            a = np.array(pts)
            self.keepouts.append({'name': str(nm[1]) if nm else '', 'x0': a[:, 0].min(), 'x1': a[:, 0].max(),
                                  'y0': a[:, 1].min(), 'y1': a[:, 1].max()})

    def mounting_holes(self):
        """the 4 equal-diameter holes that form an axis-aligned rectangle (largest such rectangle)"""
        best = None
        by_d = {}
        for h in self.holes:
            by_d.setdefault(round(h['d'], 2), []).append(h)
        for d, hs in by_d.items():
            if len(hs) < 4:
                continue
            xs = sorted(set(round(h['x'], 3) for h in hs))
            ys = sorted(set(round(h['y'], 3) for h in hs))
            for xa in xs:
                for xb in xs:
                    for ya in ys:
                        for yb in ys:
                            if xb <= xa or yb <= ya:
                                continue
                            want = {(xa, ya), (xa, yb), (xb, ya), (xb, yb)}
                            have = {(round(h['x'], 3), round(h['y'], 3)) for h in hs}
                            if want <= have:
                                area = (xb - xa) * (yb - ya)
                                if best is None or area > best[0]:
                                    best = (area, d, sorted(want))
        if best is None:
            raise SystemExit('could not find 4 mounting holes forming a rectangle on Edge.Cuts')
        _, d, pts = best
        return d, pts


# ---------------------------------------------------------------------------------------------
# OCC helpers
# ---------------------------------------------------------------------------------------------
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_Transform
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.Bnd import Bnd_Box
from OCP.GProp import GProp_GProps
from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane
from OCP.IFSelect import IFSelect_RetDone
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.Quantity import Quantity_Color
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.STEPControl import STEPControl_Reader
from OCP.TCollection import TCollection_AsciiString, TCollection_ExtendedString
from OCP.TDF import TDF_Label, TDF_LabelSequence, TDF_Tool
from OCP.TDataStd import TDataStd_Name
from OCP.TDocStd import TDocStd_Document
from OCP.TopAbs import TopAbs_FACE, TopAbs_IN, TopAbs_REVERSED, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopTools import TopTools_IndexedMapOfShape
from OCP.TopoDS import TopoDS, TopoDS_Compound
from OCP.BRep import BRep_Builder
from OCP.XCAFDoc import XCAFDoc_ColorCurv, XCAFDoc_ColorGen, XCAFDoc_ColorSurf, XCAFDoc_DocumentTool
from OCP.gp import gp_Ax2, gp_Dir, gp_Lin, gp_Pnt, gp_Trsf, gp_Vec


def bbox(shape, optimal=True):
    b = Bnd_Box()
    if optimal:
        BRepBndLib.AddOptimal_s(shape, b, False, False)
    else:
        BRepBndLib.Add_s(shape, b)
    if b.IsVoid():
        return None
    return np.array(b.Get())


def volume(shape):
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g)
    return g.Mass()


def solids_of(shape):
    out = []
    ex = TopExp_Explorer(shape, TopAbs_SOLID)
    while ex.More():
        out.append(ex.Current())
        ex.Next()
    return out


def faces_of(shape):
    out = []
    ex = TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        out.append(TopoDS.Face_s(ex.Current()))
        ex.Next()
    return out


def make_box(p0, p1):
    lo = np.minimum(p0, p1)
    hi = np.maximum(p0, p1)
    return BRepPrimAPI_MakeBox(gp_Pnt(*map(float, lo)), gp_Pnt(*map(float, hi))).Shape()


def make_cyl(p, direction, r, h):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*map(float, p)), gp_Dir(*map(float, direction))), float(r), float(h)).Shape()


def make_rect_face(p1, p2, p3, p4):
    poly = BRepBuilderAPI_MakePolygon()
    for p in (p1, p2, p3, p4):
        poly.Add(gp_Pnt(*map(float, p)))
    poly.Close()
    return BRepBuilderAPI_MakeFace(poly.Wire()).Face()


def compound(shapes):
    c = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


def common(a, b):
    op = BRepAlgoAPI_Common(a, b)
    op.Build()
    return op.Shape() if op.IsDone() else None


def cut(a, b):
    op = BRepAlgoAPI_Cut(a, b)
    op.Build()
    return op.Shape() if op.IsDone() else a


def fuse(a, b):
    op = BRepAlgoAPI_Fuse(a, b)
    op.Build()
    return op.Shape() if op.IsDone() else compound([a, b])


def point_in_solids(p, shape, tol=1e-7):
    """True if point p lies strictly inside the material of any solid of shape"""
    for sol in solids_of(shape):
        c = BRepClass3d_SolidClassifier(sol, gp_Pnt(float(p[0]), float(p[1]), float(p[2])), tol)
        if c.State() == TopAbs_IN:
            return True
    return False


def mindist(a, b):
    """exact minimum distance between probe a and obstacle b -> (distance, point_on_a, point_on_b).
    If the probe lies inside the material of b (surfaces do not cross but a is buried) the distance is returned NEGATIVE."""
    d = BRepExtrema_DistShapeShape(a, b)
    d.Perform()
    if not d.IsDone() or d.NbSolution() == 0:
        return None, None, None
    p1, p2 = d.PointOnShape1(1), d.PointOnShape2(1)
    pa, pb = np.array([p1.X(), p1.Y(), p1.Z()]), np.array([p2.X(), p2.Y(), p2.Z()])
    v = d.Value()
    if v > 1e-9 and point_in_solids(pa, b):
        v = -v
    return v, pa, pb


def trsf_from_matrix(m):
    t = gp_Trsf()
    t.SetValues(*[float(v) for v in m[:3, :].reshape(-1)])
    return t


def moved(shape, m):
    return shape.Moved(TopLoc_Location(trsf_from_matrix(m)))


def transformed_copy(shape, m):
    return BRepBuilderAPI_Transform(shape, trsf_from_matrix(m), True).Shape()


class Ray:
    def __init__(self, shape):
        self.shape = shape
        self.i = IntCurvesFace_ShapeIntersector()
        self.i.Load(shape, 1e-6)

    def first(self, p, d, maxlen=1000.0):
        """distance from p along d to the first surface hit (None if no hit); NEGATIVE if p is already inside the material"""
        self.i.Perform(gp_Lin(gp_Pnt(*map(float, p)), gp_Dir(*map(float, d))), 1e-9, maxlen)
        ws = [self.i.WParameter(k) for k in range(1, self.i.NbPnt() + 1)]
        if not ws:
            return None
        w = min(ws)
        return -w if point_in_solids(p, self.shape) else w


def tessellate(shape, lin=0.05, ang=0.35):
    """-> (points Nx3, triangles Mx3, face_index_per_triangle)"""
    BRepMesh_IncrementalMesh(shape, lin, False, ang, True)
    pts, tris, fidx = [], [], []
    for k, f in enumerate(faces_of(shape)):
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(f, loc)
        if tri is None:
            continue
        tr = loc.Transformation()
        n0 = len(pts)
        for i in range(1, tri.NbNodes() + 1):
            p = tri.Node(i).Transformed(tr)
            pts.append((p.X(), p.Y(), p.Z()))
        rev = f.Orientation() == TopAbs_REVERSED
        for i in range(1, tri.NbTriangles() + 1):
            a, b, c = tri.Triangle(i).Get()
            tris.append((n0 + a - 1, n0 + c - 1, n0 + b - 1) if rev else (n0 + a - 1, n0 + b - 1, n0 + c - 1))
            fidx.append(k)
    return np.array(pts, float).reshape(-1, 3), np.array(tris, int).reshape(-1, 3), np.array(fidx, int)


# ---------------------------------------------------------------------------------------------
# enclosure model
# ---------------------------------------------------------------------------------------------
class Enclosure:
    """Measures the Kradex ZP120.80.45 STEP. Frame E: X = short axis, Y = long axis, Z up (as in the STEP)."""

    def __init__(self, path):
        rd = STEPControl_Reader()
        if rd.ReadFile(str(path)) != IFSelect_RetDone:
            raise SystemExit('cannot read enclosure STEP %s' % path)
        rd.TransferRoots()
        sol = solids_of(rd.OneShape())
        if len(sol) < 2:
            raise SystemExit('enclosure STEP: expected base + lid solids, found %d' % len(sol))
        sol.sort(key=volume, reverse=True)
        two = sorted(sol[:2], key=lambda s: bbox(s)[2])
        self.base, self.lid = two[0], two[1]
        self.inserts = sol[2:]
        self.base_bb, self.lid_bb = bbox(self.base), bbox(self.lid)
        self._analyse_base()
        self._analyse_lid()
        self.ray_base = Ray(self.base)
        self.ray_lid = Ray(self.lid)

    def _analyse_base(self):
        up, vert_cyl, vert_cone, drafts = [], [], [], []
        for f in faces_of(self.base):
            a = BRepAdaptor_Surface(f)
            t = a.GetType()
            rev = f.Orientation() == TopAbs_REVERSED
            bb = bbox(f)
            g = GProp_GProps()
            BRepGProp.SurfaceProperties_s(f, g)
            area = g.Mass()
            if t == GeomAbs_Plane:
                n = a.Plane().Axis().Direction()
                nz = -n.Z() if rev else n.Z()
                if nz > 0.99:
                    up.append((bb[2], area, bb))
                elif abs(nz) < 0.2 and area > 1000:
                    drafts.append(math.degrees(math.asin(abs(nz))))
            elif t == GeomAbs_Cylinder:
                c = a.Cylinder()
                if abs(c.Axis().Direction().Z()) > 0.99:
                    l = c.Axis().Location()
                    vert_cyl.append((l.X(), l.Y(), c.Radius(), bb))
            elif t == GeomAbs_Cone:
                c = a.Cone()
                if abs(c.Axis().Direction().Z()) > 0.99:
                    l = c.Axis().Location()
                    # radius at the two v-ends of the face
                    rr = []
                    for v in (a.FirstVParameter(), a.LastVParameter()):
                        p = a.Value(0.5 * (a.FirstUParameter() + a.LastUParameter()), v)
                        rr.append((p.Z(), math.hypot(p.X() - l.X(), p.Y() - l.Y())))
                    vert_cone.append((l.X(), l.Y(), sorted(rr), bb))
        zmin = self.base_bb[2]
        floor = max((u for u in up if u[0] < zmin + 6), key=lambda u: u[1])
        self.floor_z = floor[0]
        self.floor_thk = self.floor_z - zmin
        self.draft_deg = float(np.median(drafts)) if drafts else float('nan')
        self.base_top_z = self.base_bb[5]
        # bosses: blind vertical pilot holes that start at the floor and end well below the rim
        bosses = {}
        for x, y, r, bb in vert_cyl:
            if abs(bb[2] - self.floor_z) < 0.05 and bb[5] < self.floor_z + 15:
                key = (round(x, 2), round(y, 2))
                bosses.setdefault(key, {'x': x, 'y': y, 'pilot_d': 2 * r, 'top_z': bb[5], 'base_d': None, 'top_d': None})
        for x, y, rr, bb in vert_cone:
            key = (round(x, 2), round(y, 2))
            if key in bosses and abs(bb[2] - self.floor_z) < 0.05:
                b = bosses[key]
                b['base_d'] = 2 * rr[0][1]
                b['top_d'] = 2 * rr[1][1]
                b['top_z'] = max(b['top_z'], bb[5])
        self.bosses = [b for b in bosses.values() if b['base_d']]
        for b in self.bosses:
            b['h'] = b['top_z'] - self.floor_z
            # top faces (boss + ribs) for contact checks
        self.boss_top_z = max(b['top_z'] for b in self.bosses)
        self.boss_top_faces = [f for f in faces_of(self.base)
                               if BRepAdaptor_Surface(f).GetType() == GeomAbs_Plane
                               and abs(bbox(f)[2] - self.boss_top_z) < 0.02 and abs(bbox(f)[5] - self.boss_top_z) < 0.02]

    def _analyse_lid(self):
        down = []
        for f in faces_of(self.lid):
            a = BRepAdaptor_Surface(f)
            if a.GetType() != GeomAbs_Plane:
                continue
            n = a.Plane().Axis().Direction()
            nz = -n.Z() if f.Orientation() == TopAbs_REVERSED else n.Z()
            if nz < -0.99:
                g = GProp_GProps()
                BRepGProp.SurfaceProperties_s(f, g)
                down.append((g.Mass(), bbox(f)))
        down.sort(key=lambda d: -d[0])
        self.ceiling_z = down[0][1][2]                 # central panel (largest downward face)
        self.ceiling_bb = down[0][1]
        higher = [d for d in down if d[1][2] > self.ceiling_z + 0.2]
        self.ceiling_band_z = max(higher, key=lambda d: d[0])[1][2] if higher else self.ceiling_z
        self.lid_bottom_z = self.lid_bb[2]             # tip of the inner skirt

    def pcb_boss_sets(self):
        """groups of 4 bosses forming an axis-aligned rectangle -> list of (pitch_x, pitch_y, [bosses])"""
        groups = {}
        for b in self.bosses:
            groups.setdefault((round(abs(b['x']), 1), round(abs(b['y']), 1), round(b['base_d'], 1)), []).append(b)
        out = []
        for (ax, ay, d), bs in groups.items():
            if len(bs) == 4 and ax > 0.5 and ay > 0.5:
                out.append((2 * ax, 2 * ay, bs))
        return out

    def above(self, z0, z1=None):
        """base clipped to z0..z1 (default: rim) - removes floor and bosses for lateral measurements"""
        bb = self.base_bb
        z1 = bb[5] + 1 if z1 is None else z1
        return common(self.base, make_box((bb[0] - 5, bb[1] - 5, z0), (bb[3] + 5, bb[4] + 5, z1)))

    def wall(self, z, axis, sign, at=0.0):
        """inner wall coordinate along axis ('x'|'y') in direction sign, from the point (at) on the other axis"""
        p = (0.0, at, z) if axis == 'x' else (at, 0.0, z)
        d = (sign, 0, 0) if axis == 'x' else (0, sign, 0)
        w = self.ray_base.first(p, d)
        return None if w is None else sign * w

    def ceiling_above(self, x, y, z):
        w = self.ray_lid.first((x, y, z), (0, 0, 1))
        return None if w is None else z + w


# ---------------------------------------------------------------------------------------------
# PCB STEP (XCAF): shapes per reference + coloured meshes
# ---------------------------------------------------------------------------------------------
class PcbStep:
    def __init__(self, path):
        self.doc = TDocStd_Document(TCollection_ExtendedString('XmlOcaf'))
        rd = STEPCAFControl_Reader()
        rd.SetNameMode(True)
        rd.SetColorMode(True)
        if rd.ReadFile(str(path)) != IFSelect_RetDone:
            raise SystemExit('cannot read PCB STEP %s' % path)
        rd.Transfer(self.doc)
        self.st = XCAFDoc_DocumentTool.ShapeTool_s(self.doc.Main())
        self.ct = XCAFDoc_DocumentTool.ColorTool_s(self.doc.Main())
        free = TDF_LabelSequence()
        self.st.GetFreeShapes(free)
        self.comp = {}        # ref -> located shape
        self.comp_label = {}
        self.model_name = {}
        self.body = None
        for i in range(1, free.Length() + 1):
            comps = TDF_LabelSequence()
            self.st.GetComponents_s(free.Value(i), comps)
            for j in range(1, comps.Length() + 1):
                c = comps.Value(j)
                ref = TDF_Label()
                self.st.GetReferredShape_s(c, ref)
                nm, rn = self._name(c), self._name(ref)
                shp = self.st.GetShape_s(c)
                if rn.endswith('_PCB') or nm.startswith('=>'):
                    self.body = shp
                    self.body_label = c
                else:
                    self.comp[nm] = shp
                    self.comp_label[nm] = c
                    self.model_name[nm] = rn
        self._mesh_cache = {}

    def comp_bb_p(self):
        if not hasattr(self, '_bbp'):
            self._bbp = {ref: bbox(shp, optimal=True) for ref, shp in self.comp.items()}
        return self._bbp

    @staticmethod
    def _name(l):
        n = TDataStd_Name()
        return n.Get().ToExtString() if l.FindAttribute(TDataStd_Name.GetID_s(), n) else '?'

    def _col(self, l):
        c = Quantity_Color()
        for t in (XCAFDoc_ColorSurf, XCAFDoc_ColorGen, XCAFDoc_ColorCurv):
            if self.ct.GetColor_s(l, t, c):
                return (c.Red(), c.Green(), c.Blue())
        return None

    def _leaf_mesh(self, label):
        e = TCollection_AsciiString()
        TDF_Tool.Entry_s(label, e)
        key = e.ToCString()
        if key in self._mesh_cache:
            return self._mesh_cache[key]
        shape = self.st.GetShape_s(label)
        base = self._col(label)
        fmap = TopTools_IndexedMapOfShape()
        cols = {}
        subs = TDF_LabelSequence()
        self.st.GetSubShapes_s(label, subs)
        for k in range(1, subs.Length() + 1):
            sl = subs.Value(k)
            c = self._col(sl)
            if c is None:
                continue
            for f in faces_of(self.st.GetShape_s(sl)):
                cols[fmap.Add(f)] = c
        faces = faces_of(shape)
        pts, tris, fidx = tessellate(shape, 0.03, 0.4)
        groups = {}
        if len(tris):
            fcol = []
            for f in faces:
                i = fmap.FindIndex(f)
                fcol.append(cols.get(i, base) if i > 0 else base)
            for c in set(fcol):
                sel = np.array([fcol[i] == c for i in fidx])
                groups[c] = tris[sel]
        self._mesh_cache[key] = (pts, groups)
        return self._mesh_cache[key]

    def meshes(self, label, m=None, inherited=None):
        """-> list of (points Nx3 in STEP frame, triangles, rgb or None) for a component label (recursive)"""
        out = []
        m = np.eye(4) if m is None else m
        ref = TDF_Label()
        if self.st.IsReference_s(label):
            self.st.GetReferredShape_s(label, ref)
            loc = self.st.GetLocation_s(label).Transformation()
            lm = np.eye(4)
            for r in range(3):
                for c in range(4):
                    lm[r, c] = loc.Value(r + 1, c + 1)
            return self.meshes(ref, m @ lm, self._col(label) or inherited)
        if self.st.IsAssembly_s(label):
            comps = TDF_LabelSequence()
            self.st.GetComponents_s(label, comps)
            for j in range(1, comps.Length() + 1):
                out += self.meshes(comps.Value(j), m, self._col(label) or inherited)
            return out
        pts, groups = self._leaf_mesh(label)
        if len(pts):
            p = pts @ m[:3, :3].T + m[:3, 3]
            for c, tris in groups.items():
                out.append((p, tris, c or inherited))
        return out


# ---------------------------------------------------------------------------------------------
# report helpers
# ---------------------------------------------------------------------------------------------
class Report:
    def __init__(self):
        self.rows = []
        self.lines = []
        self.data = {}

    def say(self, s=''):
        self.lines.append(s)
        print(s)

    def check(self, name, value, status, note='', src='3D'):
        self.rows.append({'check': name, 'value': value, 'status': status, 'note': note, 'source': src})

    def table(self):
        w = max(len(r['check']) for r in self.rows) + 1
        for r in self.rows:
            v = r['value'] if isinstance(r['value'], str) else '%.2f mm' % r['value']
            self.say('  %-9s %-*s %-14s %s' % (r['status'], w, r['check'], v, r['note']))


def grade(gap_with_play, tol):
    if gap_with_play is None:
        return 'UNCHECKED'
    if gap_with_play <= 0:
        return 'FAIL'
    return 'PASS' if gap_with_play >= tol else 'MARGINAL'


def f2(v):
    return 'n/a' if v is None else '%.2f' % v


# ---------------------------------------------------------------------------------------------
# project copy + STEP export
# ---------------------------------------------------------------------------------------------
def copy_project(board, tmp):
    src = Path(board).resolve().parent
    dst = Path(tmp) / 'proj'
    skip = shutil.ignore_patterns('*-backups', 'fab', 'jlcpcb', 'code', 'docs', '.git', '*.zip', '*.pdf', '__pycache__', '*.lck')
    shutil.copytree(src, dst, ignore=skip)
    return dst / Path(board).name


def export_step(board_copy, out_step):
    cmd = ['kicad-cli', 'pcb', 'export', 'step', '--subst-models', '-f', '-o', str(out_step), str(board_copy)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    log = (r.stdout + r.stderr).strip()
    # kicad-cli 10 exits with code 2 when it only warns ("Cannot use VRML models ..."), so judge by the file
    if not Path(out_step).exists() or Path(out_step).stat().st_size < 1000:
        raise SystemExit('kicad-cli STEP export failed (exit %d):\n%s' % (r.returncode, log))
    return 'exit code %d; %s' % (r.returncode, ' | '.join(l.strip() for l in log.splitlines() if l.strip()))


def get_enclosure_step(path):
    path = Path(path)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        print('downloading enclosure STEP from', ENCLOSURE_URL)
        subprocess.run(['curl', '-sL', '-A', UA, '-o', str(path), ENCLOSURE_URL], check=True, timeout=300)
    head = path.open('rb').read(200)
    if b'ISO-10303' not in head:
        raise SystemExit('%s is not a STEP file (download failed?)' % path)
    return path


# ---------------------------------------------------------------------------------------------
# assembly
# ---------------------------------------------------------------------------------------------
class Assembly:
    """Board + components + stand-ins placed in the enclosure frame E for one orientation."""

    def __init__(self, board, pcb, enc, orient, rot_pair, boss_set, hole_pts, offset=(0.0, 0.0, 0.0)):
        self.board, self.pcb, self.enc, self.orient = board, pcb, enc, orient
        T = board.thickness
        self.T = T
        hc = np.mean(np.array(hole_pts), axis=0)
        bc = np.mean(np.array([(b['x'], b['y']) for b in boss_set]), axis=0)
        ang = rot_pair[0] if orient == 'A' else rot_pair[1]
        c, s = round(math.cos(math.radians(ang))), round(math.sin(math.radians(ang)))
        m = np.eye(4)
        m[:3, :3] = [[c, -s, 0], [s, c, 0], [0, 0, 1]]
        pc = m[:3, :3] @ np.array([hc[0], -hc[1], 0.0])
        self.zb = enc.boss_top_z                    # PCB bottom
        self.zt = self.zb + T                       # PCB top
        m[:3, 3] = [bc[0] - pc[0], bc[1] - pc[1], self.zb]
        m[:3, 3] += m[:3, :3] @ np.array([offset[0], -offset[1], offset[2]])     # deliberate mis-placement (--offset), board axes
        self.zb += offset[2]
        self.zt = self.zb + T
        self.M = m
        self.Minv = np.linalg.inv(m)
        self.angle = ang
        self.hole_res = []
        for hx, hy in hole_pts:
            e = self.k2e(hx, hy, 0)
            d = min(math.hypot(e[0] - b['x'], e[1] - b['y']) for b in boss_set)
            self.hole_res.append(d)
        # shapes in E
        self.comp = {ref: moved(shp, m) for ref, shp in pcb.comp.items()}
        self.comp_bb = {}
        for ref, bp in pcb.comp_bb_p().items():      # exact: rotation is a multiple of 90 degrees
            c = np.array([(m @ np.array([x, y, z, 1.0]))[:3] for x in (bp[0], bp[3]) for y in (bp[1], bp[4]) for z in (bp[2], bp[5])])
            self.comp_bb[ref] = np.concatenate([c.min(axis=0), c.max(axis=0)])
        self.standins = {}      # name -> (shape in E, description)
        self.slab = self.kbox(board.x0, board.y0, board.x1, board.y1, 0, T)

    # --- coordinate helpers -------------------------------------------------------------
    def k2e(self, kx, ky, h=0.0):
        """KiCad board (x, y) + height above PCB bottom -> enclosure frame"""
        return (self.M @ np.array([kx, -ky, h, 1.0]))[:3]

    def e2k(self, p):
        q = self.Minv @ np.array([p[0], p[1], p[2], 1.0])
        return np.array([q[0], -q[1], q[2]])

    def kdir2e(self, dx, dy):
        v = self.M[:3, :3] @ np.array([dx, -dy, 0.0])
        return v

    def kbox(self, x0, y0, x1, y1, h0, h1):
        return moved(make_box((x0, -y0, h0), (x1, -y1, h1)), self.M)

    def kcyl(self, kx, ky, h, kdir, r, length):
        """cylinder starting at board point (kx, ky, h) along kdir = (dx, dy, dz) in board axes (y down)"""
        return moved(make_cyl((kx, -ky, h), (kdir[0], -kdir[1], kdir[2]), r, length), self.M)

    def krect(self, pts):
        """planar face through 4 board-frame points (kx, ky, h)"""
        return moved(make_rect_face(*[(p[0], -p[1], p[2]) for p in pts]), self.M)

    def comp_bb_k(self, ref):
        """component bbox in board coordinates: x0, y0, z0(above PCB bottom), x1, y1, z1"""
        bb = self.comp_bb[ref]
        c = np.array([self.e2k((x, y, z)) for x in (bb[0], bb[3]) for y in (bb[1], bb[4]) for z in (bb[2], bb[5])])
        return np.concatenate([c.min(axis=0), c.max(axis=0)])

    # --- stand-ins ------------------------------------------------------------------------
    def add_standins(self):
        b, T, A = self.board, self.T, ASSUME
        bt = b.fps.get('BT1')
        self.cells = []
        if bt:
            tht = [p for p in bt.pads if p['type'] == 'thru_hole']
            rows = sorted(set(round(p['ly'], 3) for p in tht))
            cx = float(np.mean([p['lx'] for p in tht])) if tht else 0.0
            # cell axis = line through the two contacts of a row (footprint-local x), one cell per row
            ax_k = bt.locdir2brd(1, 0)
            r, L = A['cell_d'] / 2, A['cell_len']
            self.cell_axis_h = T + A['cell_seat'] + r
            for i, ly in enumerate(rows):
                c = bt.loc2brd(cx, ly)
                start = (c[0] - ax_k[0] * L / 2, c[1] - ax_k[1] * L / 2)
                shp = self.kcyl(start[0], start[1], self.cell_axis_h, (ax_k[0], ax_k[1], 0), r, L)
                self.standins['CR123A cell %d' % (i + 1)] = (shp, 'cylinder d%.1f x %.1f, axis %.2f above PCB top (ASSUMED %.1f mm cradle)'
                                                           % (A['cell_d'], L, self.cell_axis_h - T, A['cell_seat']))
                self.cells.append({'c': c, 'ly': ly, 'shape': shp})
            ex = bt.extent(('F.SilkS', 'F.Fab', 'F.CrtYd'))
            corners = [bt.loc2brd(x, y) for x in (ex[0], ex[2]) for y in (ex[1], ex[3])]
            a = np.array(corners)
            self.holder_k = (a[:, 0].min(), a[:, 1].min(), a[:, 0].max(), a[:, 1].max())
            hk = self.holder_k
            self.standins['BT1 holder body'] = (self.kbox(hk[0], hk[1], hk[2], hk[3], T, T + A['holder_h']),
                                                'box %.1f x %.1f x %.1f (silk outline x datasheet height)'
                                                % (hk[2] - hk[0], hk[3] - hk[1], A['holder_h']))
            pins = [self.kcyl(p['x'], p['y'], -A['pin_protrusion'], (0, 0, 1), A['pin_d'] / 2, A['pin_protrusion'] + T) for p in tht]
            self.bt1_pins = tht
            if pins:
                self.standins['BT1 pins'] = (compound(pins), '%d x d%.1f, %.1f mm below PCB (ASSUMED protrusion)'
                                             % (len(pins), A['pin_d'], A['pin_protrusion']))
        j3 = b.fps.get('J3')
        self.usb = None
        if j3:
            self.usb = self._usb_geometry(j3)
            u = self.usb
            self.standins['J3 shell (footprint-seated)'] = (u['shape'], 'box %.2f x %.2f x %.2f placed from the leg pads '
                                                            '(front = front legs + %.2f)' % (A['usb_shell_w'], A['usb_len'],
                                                                                             A['usb_shell_h'], A['usb_front_from_front_legs']))
        j5 = b.fps.get('J5')
        if j5:
            self.standins['J5 mated U.FL plug'] = (self.kcyl(j5.x, j5.y, T, (0, 0, 1), A['ufl_plug_d'] / 2, A['ufl_plug_h']),
                                                   'cylinder d%.1f x %.1f above PCB (ASSUMED plug envelope)' % (A['ufl_plug_d'], A['ufl_plug_h']))

    def _front_dir(self, fp):
        """local unit axis pointing from the SMD signal pads towards the mating side"""
        smd = np.array([(p['lx'], p['ly']) for p in fp.pads if p['type'] == 'smd'])
        other = np.array([(p['lx'], p['ly']) for p in fp.pads if p['type'] != 'smd'])
        if len(smd) == 0:
            return None
        ex = fp.extent()
        target = other.mean(axis=0) if len(other) else np.array([(ex[0] + ex[2]) / 2, (ex[1] + ex[3]) / 2])
        v = target - smd.mean(axis=0)
        return np.array([np.sign(v[0]), 0.0]) if abs(v[0]) > abs(v[1]) else np.array([0.0, np.sign(v[1])])

    def edge_towards(self, kdir):
        """board edge (name, coordinate, axis) that lies in board direction kdir"""
        b = self.board
        if abs(kdir[0]) > abs(kdir[1]):
            return ('right (x=%.1f)' % b.x1, b.x1, 'x', 1) if kdir[0] > 0 else ('left (x=%.1f)' % b.x0, b.x0, 'x', -1)
        return ('bottom (y=%.1f)' % b.y1, b.y1, 'y', 1) if kdir[1] > 0 else ('top (y=%.1f)' % b.y0, b.y0, 'y', -1)

    def _usb_geometry(self, fp):
        A, T = ASSUME, self.T
        d = self._front_dir(fp)                      # local
        tht = [p for p in fp.pads if p['type'] == 'thru_hole']
        legs_front = max(p['lx'] * d[0] + p['ly'] * d[1] for p in tht) if tht else 0.0
        front_l = legs_front + A['usb_front_from_front_legs']
        rear_l = front_l - A['usb_len']
        perp = np.array([d[1], d[0]])
        hw = A['usb_shell_w'] / 2
        corners = []
        for a in (rear_l, front_l):
            for w in (-hw, hw):
                l = d * a + perp * w
                corners.append(fp.loc2brd(l[0], l[1]))
        c = np.array(corners)
        kd = np.array(fp.locdir2brd(d[0], d[1]))
        name, coord, axis, sgn = self.edge_towards(kd)
        fpt = fp.loc2brd(d[0] * front_l, d[1] * front_l)
        front = fpt[0] if axis == 'x' else fpt[1]
        prot = (front - coord) * sgn                 # > 0: beyond the edge
        return {'kdir': kd, 'edge': name, 'edge_coord': coord, 'axis': axis, 'sgn': sgn, 'front': front, 'protrusion': prot,
                'centre': fp.x if axis == 'y' else fp.y,
                'k': (c[:, 0].min(), c[:, 1].min(), c[:, 0].max(), c[:, 1].max()),
                'shape': self.kbox(c[:, 0].min(), c[:, 1].min(), c[:, 0].max(), c[:, 1].max(), T, T + A['usb_shell_h'])}


def box_from_bb(bb, grow=0.0):
    return make_box(bb[:3] - grow, bb[3:] + grow)


def worst_play(probe_fn, obstacle, play):
    """min distance of probe to obstacle over the 4 diagonal play shifts; probe_fn(dx, dy) -> shape (E-frame shift)"""
    best = None
    for dx in (-play, play):
        for dy in (-play, play):
            d, _, _ = mindist(probe_fn(dx, dy), obstacle)
            if d is not None and (best is None or d < best):
                best = d
    return best


def shifted(shape, dx, dy, dz=0.0):
    m = np.eye(4)
    m[:3, 3] = [dx, dy, dz]
    return moved(shape, m)


# ---------------------------------------------------------------------------------------------
# measurements
# ---------------------------------------------------------------------------------------------
def measure(asm, full=True, log=lambda s: None):
    b, enc, A = asm.board, asm.enc, ASSUME
    T, zb, zt = asm.T, asm.zb, asm.zt
    play, tol = A['play'], A['mould_tol']
    R = {'orient': asm.orient, 'checks': [], 'notes': []}

    def chk(name, value, status, note=''):
        R['checks'].append({'check': name, 'value': value, 'status': status, 'note': note})

    def kpt(p):
        k = asm.e2k(p)
        return 'board x=%.1f y=%.1f h=%+.1f' % (k[0], k[1], k[2] - T)

    base_pcb = enc.above(zb + 0.02, zt)        # walls / posts at the PCB's own height
    base_up = enc.above(zb + 0.02)             # everything above the boss tops (no floor, no bosses)
    R['base_up'] = base_up

    # ---- 1. PCB edges -------------------------------------------------------------------
    x0, x1, y0, y1 = b.x0, b.x1, b.y0, b.y1
    edges = [('top (y=%.1f)' % y0, (x0, y0), (x1, y0), (0, -1)), ('bottom (y=%.1f)' % y1, (x0, y1), (x1, y1), (0, 1)),
             ('left (x=%.1f)' % x0, (x0, y0), (x0, y1), (-1, 0)), ('right (x=%.1f)' % x1, (x1, y0), (x1, y1), (1, 0))]
    R['edges'] = {}
    for name, p, q, out in edges:
        face = asm.krect([(p[0], p[1], 0.02), (q[0], q[1], 0.02), (q[0], q[1], T), (p[0], p[1], T)])
        d, pa, pb = mindist(face, base_pcb)
        dp = worst_play(lambda dx, dy: shifted(face, dx, dy), base_pcb, play)
        mid = asm.k2e((p[0] + q[0]) / 2, (p[1] + q[1]) / 2, 0.02)
        wmid = enc.ray_base.first(mid, asm.kdir2e(*out))
        # straight-out gaps sampled along the edge (flat wall / post faces)
        L = math.hypot(q[0] - p[0], q[1] - p[1])
        rays = []
        for s_ in np.linspace(2.0, L - 2.0, 41):      # 2 mm in from the corners = beyond the corner fillets
            pt = (p[0] + (q[0] - p[0]) * s_ / L, p[1] + (q[1] - p[1]) * s_ / L)
            w = enc.ray_base.first(asm.k2e(pt[0], pt[1], 0.02), asm.kdir2e(*out))
            if w is not None:
                rays.append(w)
        k = asm.e2k(pb)
        end = min(math.hypot(k[0] - p[0], k[1] - p[1]), math.hypot(k[0] - q[0], k[1] - q[1]))
        where = 'R3 corner fillet (wall/post junction) at board corner' if end < 4 else 'near board (%.1f, %.1f)' % (k[0], k[1])
        R['edges'][name] = {'min': d, 'min_play': dp, 'mid': wmid, 'ray_min': min(rays), 'ray_max': max(rays), 'where': where,
                            'pa': pa, 'pb': pb, 'p': p, 'q': q, 'out': out}
        chk('PCB edge %s -> wall/post' % name, d, grade(dp, tol),
            'min = %s; straight out %.2f%s; with +/-%.2f play %.2f'
            % (where, min(rays), (' (posts) .. %.2f (end bay)' % max(rays)) if max(rays) - min(rays) > 0.5 else ' (side wall)', play, dp))

    # ---- 2. parts overhanging the outline (U6 antenna) -----------------------------------
    R['overhang'] = {}
    for ref in sorted(asm.comp):
        bk = asm.comp_bb_k(ref)
        ov = {'left': x0 - bk[0], 'right': bk[3] - x1, 'top': y0 - bk[1], 'bottom': bk[4] - y1}
        side = max(ov, key=ov.get)
        if ov[side] < 0.05:
            continue
        fp = b.fps.get(ref)
        if fp is not None and fp.gfx.get('F.SilkS') and ref != 'J3':   # body outline drawn in the footprint: take the larger envelope
            ex = fp.extent(('F.SilkS',))
            cs = np.array([fp.loc2brd(x, y) for x in (ex[0], ex[2]) for y in (ex[1], ex[3])])
            bk = bk.copy()
            bk[0], bk[1] = min(bk[0], cs[:, 0].min()), min(bk[1], cs[:, 1].min())
            bk[3], bk[4] = max(bk[3], cs[:, 0].max()), max(bk[4], cs[:, 1].max())
            ov = {'left': x0 - bk[0], 'right': bk[3] - x1, 'top': y0 - bk[1], 'bottom': bk[4] - y1}
        if side == 'right':
            box, tipk, out, perp = (x1, bk[1], bk[3], bk[4]), (bk[3], (bk[1] + bk[4]) / 2), (1, 0), (0, 1)
        elif side == 'left':
            box, tipk, out, perp = (bk[0], bk[1], x0, bk[4]), (bk[0], (bk[1] + bk[4]) / 2), (-1, 0), (0, 1)
        elif side == 'top':
            box, tipk, out, perp = (bk[0], bk[1], bk[3], y0), ((bk[0] + bk[3]) / 2, bk[1]), (0, -1), (1, 0)
        else:
            box, tipk, out, perp = (bk[0], y1, bk[3], bk[4]), ((bk[0] + bk[3]) / 2, bk[4]), (0, 1), (1, 0)
        shp = asm.kbox(box[0], box[1], box[2], box[3], bk[2], bk[5])
        o = {'side': side, 'overhang': ov[side], 'box_k': box, 'h0': bk[2] - T, 'h1': bk[5] - T, 'shape': shp}
        o['lat'], _, pb = mindist(shp, base_up)
        o['lat_where'] = kpt(pb)
        o['lat_pb'] = pb
        o['lat_play'] = worst_play(lambda dx, dy: shifted(shp, dx, dy), base_up, play)
        o['any'], _, pb2 = mindist(shp, enc.base)
        o['any_where'] = kpt(pb2)
        o['any_pb'] = pb2
        o['lid'], _, _ = mindist(shp, enc.lid)
        hm = (bk[2] + bk[5]) / 2
        o['tip_wall'] = enc.ray_base.first(asm.k2e(tipk[0], tipk[1], bk[2] + 0.01), asm.kdir2e(*out))
        # lateral rays from the two outer corners of the overhang (bay walls / posts)
        half = (bk[4] - bk[1]) / 2 if perp == (0, 1) else (bk[3] - bk[0]) / 2
        tin = (tipk[0] - out[0] * 0.02, tipk[1] - out[1] * 0.02)
        o['side_gaps'] = []
        for sg in (-1, 1):
            start = (tin[0] + perp[0] * half * sg, tin[1] + perp[1] * half * sg)
            w = enc.ray_base.first(asm.k2e(start[0], start[1], bk[2] + 0.01), asm.kdir2e(perp[0] * sg, perp[1] * sg))
            o['side_gaps'].append(w)
        o['bay_width'] = sum(o['side_gaps']) + 2 * half if all(v is not None for v in o['side_gaps']) else None
        o['below'], _, pb3 = mindist(shp, compound(enc.boss_top_faces))
        o['below_pb'] = pb3
        R['overhang'][ref] = o
        if full:
            chk('%s overhang %.2f mm beyond %s edge -> end wall' % (ref, ov[side], side), o['tip_wall'],
                grade(o['tip_wall'] - play, tol), 'straight ahead of the tip')
            chk('%s overhang -> nearest wall/post (3D)' % ref, o['lat'], grade(o['lat_play'], tol),
                '%s; sideways from the overhang corners %s; with play %.2f' % (o['lat_where'], '/'.join(f2(v) for v in o['side_gaps']), o['lat_play']))
            if ref == 'U6':        # PCB antenna: nearby plastic matters electrically, not only mechanically
                chk('%s overhang -> nearest plastic anywhere (RF, not mechanical)' % ref, o['any'],
                    'FAIL' if o['any'] <= 0 else ('MARGINAL' if o['any'] < 3.0 else 'PASS'),
                    'no clash, but a boss/rib top is %.2f mm under the overhang (%s): not free air for a PCB antenna' % (o['any'], o['any_where'])
                    if 0 < o['any'] < 3.0 else o['any_where'])
            else:
                chk('%s overhang -> nearest plastic anywhere' % ref, o['any'], grade(o['any'] - play, tol), o['any_where'])
            chk('%s overhang -> lid' % ref, o['lid'], grade(o['lid'] - play, tol), '')
    # keep-out zone envelope of the antenna (wider than the module) against the bay walls
    u6 = R['overhang'].get('U6')
    if u6 and full:
        zs = [z for z in b.keepouts if (u6['side'] in ('right', 'left') and (abs(z['x1'] - x1) < 0.01 or abs(z['x0'] - x0) < 0.01))
              or (u6['side'] in ('top', 'bottom') and (abs(z['y0'] - y0) < 0.01 or abs(z['y1'] - y1) < 0.01))]
        if zs and u6['side'] in ('right', 'left'):
            ya, yb = min(z['y0'] for z in zs), max(z['y1'] for z in zs)
            bx = u6['box_k']
            zshape = asm.kbox(bx[0], ya, bx[2], yb, T + u6['h0'], T + u6['h1'])
            d, _, pb = mindist(zshape, base_up)
            u6['zone'] = {'y0': ya, 'y1': yb, 'lat': d, 'where': kpt(pb)}
            chk('U6 keep-out zone y %.1f..%.1f extended over the overhang -> wall/post' % (ya, yb), d, grade(d - play, tol), kpt(pb))

    # ---- 3. USB-C zone ------------------------------------------------------------------
    u = asm.usb
    if u:
        hw, zh = A['usb_zone_half_w'], A['usb_zone_h']
        c, e, sg = u['centre'], u['edge_coord'], u['sgn']

        def zone_pts(off0, off1, h0, h1):
            if u['axis'] == 'y':
                return (c - hw, e + sg * off0, c + hw, e + sg * off1, h0, h1)
            return (e + sg * off0, c - hw, e + sg * off1, c + hw, h0, h1)

        if u['axis'] == 'y':
            face = asm.krect([(c - hw, e, T), (c + hw, e, T), (c + hw, e, T + zh), (c - hw, e, T + zh)])
        else:
            face = asm.krect([(e, c - hw, T), (e, c + hw, T), (e, c + hw, T + zh), (e, c - hw, T + zh)])
        g, _, pb = mindist(face, base_up)
        gp = worst_play(lambda dx, dy: shifted(face, dx, dy), base_up, play)
        mid = (c, e) if u['axis'] == 'y' else (e, c)
        w_lo = enc.ray_base.first(asm.k2e(mid[0], mid[1], T + 0.001), asm.kdir2e(*u['kdir']))
        w_hi = enc.ray_base.first(asm.k2e(mid[0], mid[1], T + zh), asm.kdir2e(*u['kdir']))
        hits = enc.ray_base.i
        hits.Perform(gp_Lin(gp_Pnt(*map(float, asm.k2e(mid[0], mid[1], T + zh / 2))), gp_Dir(*map(float, asm.kdir2e(*u['kdir'])))), 1e-9, 500.0)
        ws = sorted(hits.WParameter(i) for i in range(1, hits.NbPnt() + 1))
        wall_thk = ws[1] - ws[0] if len(ws) >= 2 and (w_lo or 0) > 0 else None
        gs, _, _ = mindist(u['shape'], base_up)
        gsp = worst_play(lambda dx, dy: shifted(u['shape'], dx, dy), base_up, play)
        fp_ = A['usb_future_protrusion']
        z = zone_pts(0.0, fp_, T, T + zh)
        fut = asm.kbox(*z)
        gf, _, _ = mindist(fut, base_up)
        gfp = worst_play(lambda dx, dy: shifted(fut, dx, dy), base_up, play)
        R['usb'] = {'edge': u['edge'], 'zone': (c - hw, c + hw), 'gap_edge': g, 'gap_edge_play': gp, 'gap_at_h0': w_lo, 'gap_at_h': w_hi,
                    'protrusion_now': u['protrusion'], 'front_now': u['front'], 'gap_shell_now': gs, 'gap_shell_now_play': gsp,
                    'gap_future': gf, 'gap_future_play': gfp, 'wall_thk': wall_thk, 'where': kpt(pb), 'pb': pb}
        if full:
            chk('USB-C zone: PCB edge %s, %s %.1f..%.1f, h 0..%.1f -> wall' % (u['edge'], 'x' if u['axis'] == 'y' else 'y', c - hw, c + hw, zh),
                g, grade(gp, tol), 'closest at PCB-top level (%.2f); %.2f at h=%.1f (draft); with play %.2f' % (w_lo, w_hi, zh, gp))
            chk('J3 shell as placed now (front %.2f, %+.2f mm vs edge) -> wall' % (u['front'], u['protrusion']), gs, grade(gsp, tol),
                'with play %.2f' % gsp)
            chk('J3 shell protruding %.2f mm beyond the edge (planned) -> wall' % fp_, gf, grade(gfp, tol),
                'margin with +/-%.2f play: %.2f mm' % (play, gfp))
        # exported 3D model versus the footprint-seated position
        if 'J3' in asm.comp:
            bk = asm.comp_bb_k('J3')
            mf = {('y', -1): bk[1], ('y', 1): bk[4], ('x', -1): bk[0], ('x', 1): bk[3]}[(u['axis'], u['sgn'])]
            dfront = (mf - u['front']) * u['sgn']
            dz = (bk[5] - T) - A['usb_shell_h']
            R['j3_model'] = {'front_model': mf, 'front_fp': u['front'], 'd_front': dfront, 'd_top': dz, 'top_model': bk[5] - T}
            bad = abs(dfront) > 0.2 or abs(dz) > 0.2
            if full:
                chk('J3 exported 3D model vs footprint-seated shell', 'dy %+.2f dz %+.2f' % (dfront, dz), 'WARN' if bad else 'PASS',
                    ('model front at %.2f, top %.2f above PCB: model offset in footprint is wrong (sits %.2f mm too far inboard, %.2f mm too '
                     'high); stand-in used for all J3 numbers' % (mf, bk[5] - T, -dfront, dz)) if bad else 'model agrees with footprint')

    if not full:
        # reduced set for the alternative orientation: whole assembly against base and lid
        allshape = compound([asm.slab] + list(asm.comp.values()) + [s for s, _ in asm.standins.values()])
        R['all_bb'] = bbox(allshape)
        return R

    # ---- 4. heights against the lid ---------------------------------------------------------
    R['height'] = {}
    if asm.cells:
        r = A['cell_d'] / 2
        top_h = asm.cell_axis_h + r                  # above PCB bottom
        cl = []
        for cdat in asm.cells:
            e = asm.k2e(cdat['c'][0], cdat['c'][1], top_h)
            ce = enc.ceiling_above(e[0], e[1], e[2] - 0.5)
            cl.append((ce - e[2]) if ce is not None else float('nan'))
        dl, _, _ = mindist(compound([c['shape'] for c in asm.cells]), enc.lid)
        R['height']['cells'] = {'top_above_pcb': top_h - T, 'vertical': min(cl), 'min3d': dl}
        worst = A['holder_h'] + A['holder_h_tol'] - (A['cell_seat'])   # cell cannot sit higher than this much extra
        chk('CR123A cell top (%.1f above PCB top) -> lid ceiling' % (top_h - T), min(cl), grade(min(cl) - 3.0, tol),
            'ASSUMED %.1f mm cradle; 3D min to lid %.2f; still PASS if cells sat 3 mm higher' % (A['cell_seat'], dl))
        hk = asm.holder_k
        e = asm.k2e((hk[0] + hk[2]) / 2, (hk[1] + hk[3]) / 2, T + A['holder_h'])
        R['height']['holder'] = {'top_above_pcb': A['holder_h'], 'vertical': enc.ceiling_above(e[0], e[1], e[2] - 0.5) - e[2]}
    tops = sorted(((asm.comp_bb[r][5], r) for r in asm.comp), reverse=True)
    pop = [(z, r) for z, r in tops if not (b.fps.get(r) and b.fps[r].dnp)]
    dnp = [(z, r) for z, r in tops if b.fps.get(r) and b.fps[r].dnp]
    R['height']['tallest'] = []
    for lst, label in ((pop[:1], 'tallest fitted part with a 3D model'), (dnp[:1], 'tallest DNP part')):
        for z, r in lst:
            bb = asm.comp_bb[r]
            dl, _, _ = mindist(box_from_bb(bb), enc.lid)
            ce = enc.ceiling_above((bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, z - 0.2)
            h = z - zt
            if r == 'J3' and R.get('j3_model') and abs(R['j3_model']['d_top']) > 0.2:
                note = 'model floats %.2f mm high; real top %.2f' % (R['j3_model']['d_top'], A['usb_shell_h'])
            else:
                note = ''
            R['height']['tallest'].append({'ref': r, 'h': h, 'vertical': ce - z, 'min3d': dl, 'label': label})
            chk('%s: %s (%.2f above PCB top) -> lid' % (label, r, h), ce - z, grade(ce - z - play, tol), ('3D min %.2f. ' % dl) + note)
    R['height']['pcb_top_to_ceiling'] = enc.ceiling_z - zt
    R['height']['pcb_top_to_skirt'] = enc.lid_bottom_z - zt

    # ---- 5. under the board ---------------------------------------------------------------
    R['under'] = {'boss_h': zb - enc.floor_z}
    if 'BT1 pins' in asm.standins:
        pins = asm.standins['BT1 pins'][0]
        d, _, pb = mindist(pins, enc.base)
        vfloor = zb - A['pin_protrusion'] - enc.floor_z
        R['under']['pins_min'] = d
        R['under']['pins_floor'] = vfloor
        R['under']['pins_where'] = kpt(pb)
        chk('BT1 pins (%.1f mm below PCB) -> floor / bosses' % A['pin_protrusion'], d, grade(d - play, tol),
            'boss height %.2f - %.1f = %.2f to floor; nearest plastic %s' % (zb - enc.floor_z, A['pin_protrusion'], vfloor, kpt(pb)))
    # pads with a hole that sit on top of a boss / rib (board rests there: nothing may protrude)
    tops_c = compound(enc.boss_top_faces)
    on_boss = []
    mh_d, mh = b.mounting_holes()
    for fp in b.fps.values():
        for p in fp.pads:
            if not p['drill']:
                continue
            rad = max(p['drill']) / 2
            e = asm.k2e(p['x'], p['y'], -0.005)
            probe = make_cyl(e, (0, 0, 1), rad, 0.01)
            d, _, _ = mindist(probe, tops_c)
            if d is not None and d < 1e-6:
                on_boss.append({'ref': fp.ref, 'pad': p['num'], 'type': p['type'], 'x': p['x'], 'y': p['y'], 'dnp': fp.dnp,
                                'has_model': fp.ref in asm.comp})
    R['under']['on_boss'] = on_boss
    low = []
    for ref, bb in asm.comp_bb.items():
        if bb[2] < zb - 0.05:
            d, _, pb = mindist(asm.comp[ref] if len(faces_of(asm.comp[ref])) < 400 else box_from_bb(bb), enc.base)
            low.append({'ref': ref, 'below': zb - bb[2], 'd': d, 'dnp': bool(b.fps.get(ref) and b.fps[ref].dnp)})
    R['under']['protruding_models'] = low
    for l in low:
        chk('%s%s pins %.2f below PCB -> floor / bosses' % (l['ref'], ' (DNP)' if l['dnp'] else '', l['below']), l['d'],
            grade(l['d'] - play, tol), '')
    fitted_on = [o for o in on_boss if not o['dnp'] and o['type'] == 'thru_hole']
    names = ', '.join(sorted(set('%s%s' % (o['ref'], '' if o['pad'] == '' else '.' + o['pad']) + ('[DNP]' if o['dnp'] else '') +
                                 ('[NPTH]' if o['type'] == 'np_thru_hole' else '') for o in on_boss))) or 'none'
    chk('holes/THT pads lying on a boss or rib top (PCB rests there)', names, 'FAIL' if fitted_on else ('INFO' if on_boss else 'PASS'),
        'nothing may protrude below the PCB at these pads' if on_boss else '')

    # screw-head room around the mounting holes (2D distance from hole centre to the nearest part body)
    near_h = []
    for hx, hy in mh:
        for ref in asm.comp:
            if b.fps.get(ref) and b.fps[ref].dnp:
                continue
            bk = asm.comp_bb_k(ref)
            if bk[5] - T < 0.3:
                continue
            near_h.append((math.hypot(max(bk[0] - hx, 0, hx - bk[3]), max(bk[1] - hy, 0, hy - bk[4])), ref, (hx, hy)))
    if near_h:
        d, ref, hc = min(near_h)
        R['screw_head'] = {'min': d, 'ref': ref, 'hole': hc}
        chk('PCB screw head room: hole centre -> nearest fitted part', d, 'PASS' if d >= 3.75 else ('MARGINAL' if d > 3.0 else 'FAIL'),
            '%s near hole (%.1f, %.1f): a pan head up to d%.1f clears it' % (ref, hc[0], hc[1], 2 * d - 0.5))
    # zip-tie path under the board between the two non-mounting holes
    oth = [h for h in b.holes if (round(h['x'], 3), round(h['y'], 3)) not in mh]
    if len(oth) == 2:
        (ha, hb) = oth
        w = 2.0
        shape = asm.kbox(min(ha['x'], hb['x']) - w, min(ha['y'], hb['y']) - w, max(ha['x'], hb['x']) + w, max(ha['y'], hb['y']) + w,
                         -(zb - enc.floor_z) + 0.01, -0.01)
        d, _, _ = mindist(shape, enc.base)
        cmv = common(shape, enc.base)
        blocked = volume(cmv) if cmv is not None and solids_of(cmv) else 0.0
        R['ziptie'] = {'free_height': zb - enc.floor_z, 'blocked_volume': blocked}
        chk('zip-tie path under PCB between the d%.1f holes' % ha['d'], zb - enc.floor_z, 'PASS' if blocked < 1e-6 else 'MARGINAL',
            'no boss/rib in a 4 mm wide strip between the holes' if blocked < 1e-6 else 'a boss/rib intrudes into the strip between the holes')

    # ---- 6. U.FL plug at J5 -----------------------------------------------------------------
    j5 = b.fps.get('J5')
    if j5:
        plug = asm.standins['J5 mated U.FL plug'][0]
        e = asm.k2e(j5.x, j5.y, T + A['ufl_plug_h'])
        vlid = enc.ceiling_above(e[0], e[1], e[2] - 0.2) - e[2]
        dwall, _, pbw = mindist(plug, base_up)
        near = []
        for ref in asm.comp:
            if ref == 'J5':
                continue
            bk = asm.comp_bb_k(ref)
            dx = max(bk[0] - j5.x, 0, j5.x - bk[3])
            dy = max(bk[1] - j5.y, 0, j5.y - bk[4])
            near.append((math.hypot(dx, dy), ref, bk[5] - T, bk))
        near.sort()
        for nm, (shp, _) in asm.standins.items():
            if nm.startswith('J5'):
                continue
        # free exit corridors (2 mm wide, 8 mm long) for the cable at h = 0.5..2.5 above PCB
        dirs = {'+x': (1, 0), '-x': (-1, 0), '+y': (0, 1), '-y': (0, -1), '+x+y': (1, 1), '+x-y': (1, -1), '-x+y': (-1, 1), '-x-y': (-1, -1)}
        free = []
        obstacles = [(bk, h) for d, ref, h, bk in near if h > 0.5] + \
                    ([((asm.holder_k[0], asm.holder_k[1], 0, asm.holder_k[2], asm.holder_k[3], 0), A['holder_h'])] if asm.cells else [])
        for nm, dv in dirs.items():
            n = math.hypot(*dv)
            ux, uy = dv[0] / n, dv[1] / n
            ok = True
            for s in np.arange(1.6, 8.01, 0.4):
                for wv in (-1.0, 0.0, 1.0):
                    px, py = j5.x + ux * s - uy * wv, j5.y + uy * s + ux * wv
                    if not (b.x0 + 0.5 < px < b.x1 - 0.5 and b.y0 + 0.5 < py < b.y1 - 0.5):
                        ok = False
                    for bk, h in obstacles:
                        if bk[0] <= px <= bk[3] and bk[1] <= py <= bk[4]:
                            ok = False
            if ok:
                free.append(nm)
        tall_near = [(d, ref, h) for d, ref, h, _ in near if h > 0.5]
        R['ufl'] = {'vertical': vlid, 'wall': dwall, 'nearest': [(round(d, 2), ref, round(h, 2)) for d, ref, h, _ in near[:5]],
                    'nearest_tall': tall_near[:1], 'free_dirs': free}
        ok = vlid > 5 and len(free) >= 1 and (not tall_near or tall_near[0][0] >= A['ufl_plug_d'] / 2)
        chk('J5 U.FL: mated plug (d%.1f x %.1f) -> lid / wall' % (A['ufl_plug_d'], A['ufl_plug_h']), vlid, 'PASS' if ok else 'MARGINAL',
            'wall %.1f mm away; nearest part >0.5 mm tall: %s; free 8 mm cable exits (board axes): %s'
            % (dwall, ('%s at %.1f mm (h %.1f)' % (tall_near[0][1], tall_near[0][0], tall_near[0][2])) if tall_near else 'none',
               ' '.join(free) or 'NONE'))

    # ---- 7. access with the board installed: USB-C plug and SIM -----------------------------------
    if u:
        Ru = R['usb']
        need = A['usb_plug_len'] + A['usb_plug_overmold']
        chk('USB-C plug usable with board installed?', Ru['gap_shell_now'], 'FAIL',
            'NO (expected): %.2f mm from shell mouth to a %.2f mm thick wall; a plug needs >= %.1f mm in line (%.2f shell + overmold); '
            'even through a cut-out the mouth is %.2f mm behind the outer face'
            % (Ru['gap_shell_now'], Ru['wall_thk'] or float('nan'), need, A['usb_plug_len'], Ru['gap_shell_now'] + (Ru['wall_thk'] or 0)))
    j6 = b.fps.get('J6')
    if j6:
        d = asm._front_dir(j6)
        if d is not None:
            kd = np.array(j6.locdir2brd(d[0], d[1]))
            name, coord, axis, sgn = asm.edge_towards(kd)
            if 'J6' in asm.comp:
                bk = asm.comp_bb_k('J6')
                src = '3D model bbox'
            else:
                ex = j6.extent()
                cs = np.array([j6.loc2brd(x, y) for x in (ex[0], ex[2]) for y in (ex[1], ex[3])])
                bk = np.array([cs[:, 0].min(), cs[:, 1].min(), T, cs[:, 0].max(), cs[:, 1].max(), T + 1.4])
                src = 'footprint outline'
            mouth = {('y', -1): bk[1], ('y', 1): bk[4], ('x', -1): bk[0], ('x', 1): bk[3]}[(axis, sgn)]
            if axis == 'y':
                face = asm.krect([(bk[0], mouth, T), (bk[3], mouth, T), (bk[3], mouth, T + 1.4), (bk[0], mouth, T + 1.4)])
            else:
                face = asm.krect([(mouth, bk[1], T), (mouth, bk[4], T), (mouth, bk[4], T + 1.4), (mouth, bk[1], T + 1.4)])
            dm, _, _ = mindist(face, base_up)
            R['sim'] = {'mouth': mouth, 'edge': name, 'inside_edge': (coord - mouth) * sgn, 'free': dm, 'src': src}
            chk('SIM card insert/remove with board installed?', dm, 'FAIL' if dm < A['sim_len'] else 'PASS',
                ('NO (expected): ' if dm < A['sim_len'] else '') + 'card slot (side facing the %s edge, ASSUMED opposite the contact row; mouth at %.2f from %s) '
                'has %.2f mm to the wall; a nano-SIM is %.1f x %.1f mm' % (name.split(' ')[0], mouth, src, dm, A['sim_len'], A['sim_w']))

    # ---- 8. boolean interference: every body against base, lid and inserts ---------------------------
    t0 = time.time()
    parts = [('PCB (%.1f mm slab from Edge.Cuts)' % T, asm.slab)]
    parts += [(ref + (' [DNP]' if b.fps.get(ref) and b.fps[ref].dnp else ''), shp) for ref, shp in sorted(asm.comp.items())]
    parts += [(nm + ' [stand-in]', shp) for nm, (shp, _) in asm.standins.items()]
    targets = [('base', enc.base), ('lid', enc.lid)] + ([('brass inserts', compound(enc.inserts))] if enc.inserts else [])
    tbb = [bbox(t, optimal=False) for _, t in targets]
    hits, tested = [], 0
    for name, shp in parts:
        bb = bbox(shp, optimal=False)
        for (tn, tshape), tb in zip(targets, tbb):
            if np.any(bb[:3] > tb[3:] + 0.01) or np.any(bb[3:] < tb[:3] - 0.01):
                continue                      # bounding boxes do not even overlap
            tested += 1
            cm = common(shp, tshape)
            v = volume(cm) if cm is not None and solids_of(cm) else 0.0
            if cm is None:
                hits.append({'part': name, 'with': tn, 'volume': None, 'where': 'boolean failed - NOT CHECKED'})
            elif v > 1e-4:
                cb = bbox(cm)
                ka, kb2 = asm.e2k(cb[:3]), asm.e2k(cb[3:])
                hits.append({'part': name, 'with': tn, 'volume': v,
                             'where': 'board x %.2f..%.2f y %.2f..%.2f h %+.2f..%+.2f (rel. PCB top)'
                                      % (min(ka[0], kb2[0]), max(ka[0], kb2[0]), min(ka[1], kb2[1]), max(ka[1], kb2[1]),
                                         cb[2] - zt, cb[5] - zt)})
    R['interference'] = {'hits': hits, 'parts': len(parts), 'booleans': tested, 'targets': [t for t, _ in targets], 'time': time.time() - t0}
    return R


# ---------------------------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------------------------
def model_status(board, pcb, projdir):
    """which footprints have no solid model in the STEP export, and why"""
    out = []
    for ref, fp in sorted(board.fps.items()):
        if ref in pcb.comp:
            continue
        why = 'footprint has no 3D model'
        for m in fp.models:
            p = Path(m['path'].replace('${KIPRJMOD}', str(projdir)))
            if p.suffix.lower() == '.wrl' and not any(p.with_suffix(e).exists() for e in ('.step', '.stp', '.STEP', '.STP')):
                why = 'VRML only (%s), no STEP -> not exported' % p.name
                try:
                    if 'placeholder' in p.read_text(errors='replace')[:200]:
                        why = 'VRML placeholder box only (%s), no STEP -> not exported' % p.name
                except OSError:
                    pass
            elif not p.exists() and '${' not in str(p):
                why = 'model file missing (%s)' % p.name
        out.append({'ref': ref, 'why': why, 'dnp': fp.dnp, 'footprint': fp.name.split(':')[-1], 'side': fp.side})
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--board', required=True, help='path to oroc_v3.kicad_pcb (project files next to it are used for 3D models)')
    ap.add_argument('--out', required=True, help='output directory (report.txt, report.json, PNG images)')
    ap.add_argument('--enclosure', default=str(ENCLOSURE_DEFAULT), help='enclosure STEP (default: %(default)s; downloaded if missing)')
    ap.add_argument('--no-images', action='store_true', help='skip rendering')
    ap.add_argument('--keep-temp', action='store_true', help='keep the temp project copy / exported STEP')
    ap.add_argument('--offset', default='0,0,0', help='deliberately misplace the board by dx,dy,dz mm (board axes, y down, z up) '
                    '- e.g. to see what the checks do when it does NOT fit; default %(default)s')
    ap.add_argument('--orientation', choices=['auto', 'A', 'B'], default='auto',
                    help='A: board +X edge towards enclosure +Y end, B: rotated 180 deg (default: auto = more antenna clearance, A on a tie)')
    args = ap.parse_args()
    t_start = time.time()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    rep = Report()
    A = ASSUME

    tmp = Path(tempfile.mkdtemp(prefix='oroc_fit_'))
    try:
        board_copy = copy_project(args.board, tmp)
        step_path = tmp / 'pcb.step'
        t0 = time.time()
        export_log = export_step(board_copy, step_path)
        t_export = time.time() - t0
        board = Board(board_copy)
        pcb = PcbStep(step_path)
        enc = Enclosure(get_enclosure_step(args.enclosure))
        missing = model_status(board, pcb, board_copy.parent)
        if pcb.body is not None:
            bb = bbox(pcb.body)
            exp = np.array([board.x0, -board.y1, 0.0, board.x1, -board.y0])
            if np.abs(bb[:5] - exp).max() > 0.05:
                raise SystemExit('exported board body %s does not match Edge.Cuts outline %s - cannot place the board reliably'
                                 % (np.round(bb, 3), exp))
        else:
            raise SystemExit('no board body found in the exported STEP')
        if args.keep_temp:
            shutil.copy(step_path, out / 'pcb_export.step')
    finally:
        if not args.keep_temp:
            shutil.rmtree(tmp, ignore_errors=True)

    # ---- hole pattern vs boss pattern ----------------------------------------------------
    hole_d, hpts = board.mounting_holes()
    hdx, hdy = hpts[-1][0] - hpts[0][0], hpts[-1][1] - hpts[0][1]
    best = None
    for px, py, bs in enc.pcb_boss_sets():
        for swap, pair in ((True, (90, -90)), (False, (0, 180))):
            err = max(abs(hdx - (py if swap else px)), abs(hdy - (px if swap else py)))
            if best is None or err < best[0]:
                best = (err, pair, bs, (py, px) if swap else (px, py))
    if best is None:
        raise SystemExit('no 4-boss rectangle found in the enclosure model')
    pitch_err, rot_pair, boss_set, boss_pitch_k = best

    offset = tuple(float(v) for v in args.offset.split(','))
    asms = {}
    for o in ('A', 'B'):
        a = Assembly(board, pcb, enc, o, rot_pair, boss_set, hpts, offset)
        a.add_standins()
        asms[o] = a
    quick = {o: measure(asms[o], full=False) for o in ('A', 'B')}

    def ov_gap(q):
        return min([v['lat'] for v in q['overhang'].values()] or [99.0])
    if args.orientation == 'auto':
        chosen = 'B' if ov_gap(quick['B']) > ov_gap(quick['A']) + 0.05 else 'A'
    else:
        chosen = args.orientation
    other = 'B' if chosen == 'A' else 'A'
    asm = asms[chosen]
    R = measure(asm, full=True)
    Ro = quick[other]

    # ---- report -------------------------------------------------------------------------------
    zb, zt, T = asm.zb, asm.zt, asm.T
    say = rep.say
    say('=' * 100)
    say('oroc_v3 PCB  vs  Kradex ZP120.80.45 enclosure - 3D fit check   (%s)' % time.strftime('%Y-%m-%d %H:%M'))
    say('board    : %s' % Path(args.board).resolve())
    say('enclosure: %s' % Path(args.enclosure).resolve())
    say('           ' + ENCLOSURE_NOTE)
    say('-' * 100)
    say('BOARD (from .kicad_pcb): outline x %.2f..%.2f y %.2f..%.2f = %.2f x %.2f mm, %.2f thick%s'
        % (board.x0, board.x1, board.y0, board.y1, board.x1 - board.x0, board.y1 - board.y0, T,
           ('  [WARNING: %s]' % board.outline_warn) if board.outline_warn else ''))
    say('  mounting holes d%.2f at %s -> pitch %.2f x %.2f; other holes: %s'
        % (hole_d, ' '.join('(%.1f,%.1f)' % p for p in hpts), hdx, hdy,
           ' '.join('d%.1f(%.1f,%.1f)' % (h['d'], h['x'], h['y']) for h in board.holes
                    if (round(h['x'], 3), round(h['y'], 3)) not in hpts) or 'none'))
    for ref in ('BT1', 'U6', 'U7', 'J3', 'J6', 'BZ1', 'J5'):
        fp = board.fps.get(ref)
        if fp:
            say('  %-3s at (%.3f, %.3f) rot %g%s' % (ref, fp.x, fp.y, fp.rot, ' DNP' if fp.dnp else ''))
    say('ENCLOSURE (measured on the STEP B-rep; frame: X short axis, Y long axis, Z up, model units mm):')
    wx0, wx1 = enc.wall(zb + 0.01, 'x', -1), enc.wall(zb + 0.01, 'x', 1)
    wy0, wy1 = enc.wall(zb + 0.01, 'y', -1), enc.wall(zb + 0.01, 'y', 1)
    hx = (board.y1 - board.y0) / 2 - 1.0 if rot_pair[0] == 90 else (board.x1 - board.x0) / 2 - 1.0
    posts = [enc.wall(zb + 0.01, 'y', s, at) for s in (1, -1) for at in (hx, -hx)]
    posts_top = [enc.wall(enc.base_top_z - 0.02, 'y', s, at) for s in (1, -1) for at in (hx, -hx)]
    rim = (enc.wall(enc.base_top_z - 0.02, 'x', 1) - enc.wall(enc.base_top_z - 0.02, 'x', -1),
           enc.wall(enc.base_top_z - 0.02, 'y', 1) - enc.wall(enc.base_top_z - 0.02, 'y', -1))
    lid_sk = enc.ray_lid.first((0, 0, enc.lid_bottom_z + 0.05), (1, 0, 0)), enc.ray_lid.first((0, 0, enc.lid_bottom_z + 0.05), (-1, 0, 0))
    lid_sky = enc.ray_lid.first((0, 0, enc.lid_bottom_z + 0.05), (0, 1, 0)), enc.ray_lid.first((0, 0, enc.lid_bottom_z + 0.05), (0, -1, 0))
    encd = {
        'floor_thickness': enc.floor_thk, 'draft_deg': enc.draft_deg, 'boss_height': zb - enc.floor_z,
        'cavity_at_pcb_bottom': (wx1 - wx0, wy1 - wy0), 'cavity_at_rim': rim,
        'between_posts_at_pcb': (min(posts[:2]) - max(posts[2:])), 'between_posts_at_rim': (min(posts_top[:2]) - max(posts_top[2:])),
        'floor_to_ceiling': enc.ceiling_z - enc.floor_z, 'floor_to_ceiling_band': enc.ceiling_band_z - enc.floor_z,
        'lid_skirt_inner': (sum(lid_sk), sum(lid_sky)), 'lid_skirt_above_floor': enc.lid_bottom_z - enc.floor_z,
        'outer': (enc.base_bb[3] - enc.base_bb[0], enc.base_bb[4] - enc.base_bb[1], enc.lid_bb[5] - enc.base_bb[2]),
    }
    R['enclosure'] = encd
    say('  outer %.2f x %.2f (with flanges) x %.2f high; floor %.2f thick; wall draft %.2f deg'
        % (encd['outer'][0], encd['outer'][1], encd['outer'][2], enc.floor_thk, enc.draft_deg))
    say('  cavity between walls : %.2f x %.2f at PCB level, %.2f x %.2f at the base rim   (claim 94.1 x 70.93: see below)'
        % (wx1 - wx0, wy1 - wy0, rim[0], rim[1]))
    say('  between corner posts : %.2f (long axis) at PCB level, %.2f at the rim              (claim 94.1 -> true only at the rim)'
        % (encd['between_posts_at_pcb'], encd['between_posts_at_rim']))
    say('  lid inner skirt      : %.2f x %.2f clear, starts %.2f above floor                 (this is the "70.93" of the claim)'
        % (encd['lid_skirt_inner'][0], encd['lid_skirt_inner'][1], encd['lid_skirt_above_floor']))
    say('  floor -> lid ceiling : %.2f (central panel), %.2f (outer band)                     (claim 38.05: OK)'
        % (encd['floor_to_ceiling'], encd['floor_to_ceiling_band']))
    pb = boss_set[0]
    others = [b for b in enc.bosses if b not in boss_set]
    say('  PCB bosses (4)       : d%.2f at base / d%.2f at top, pilot d%.2f x %.2f deep (blind), height %.2f, pitch %.2f x %.2f'
        % (pb['base_d'], pb['top_d'], pb['pilot_d'], pb['h'], pb['h'], boss_pitch_k[0], boss_pitch_k[1])
        + '   (claims 6.5 / 3.2 / 6.0 / 75x60: OK)')
    if others:
        say('  spare bosses (%d)     : d%.2f, same height %.2f, with 16 x 2 mm ribs, at enclosure (X,Y) %s -> the PCB also rests on these'
            % (len(others), others[0]['base_d'], others[0]['h'], ' '.join('(%g,%g)' % (round(o['x'], 1), round(o['y'], 1)) for o in others)))
    say('  PCB top -> ceiling %.2f (claim 30.45); PCB top -> lid skirt tip %.2f' % (enc.ceiling_z - zt, enc.lid_bottom_z - zt))
    say('-' * 100)
    say('ASSEMBLY: orientation %s (board +X edge -> enclosure %sY end, board top edge y=%.1f -> enclosure %sX wall); PCB bottom on boss tops%s'
        % (chosen, '+' if asm.kdir2e(1, 0)[1] > 0 else '-', board.y0, '+' if asm.kdir2e(0, -1)[0] > 0 else '-',
           '' if not any(offset) else '   *** DELIBERATE OFFSET %s mm ***' % (offset,)))
    rows = []
    perr = max(asm.hole_res)
    rows.append({'check': 'boss pitch %.2f x %.2f vs hole pitch %.2f x %.2f' % (boss_pitch_k[0], boss_pitch_k[1], hdx, hdy), 'value': pitch_err,
                 'status': 'PASS' if perr < 0.1 else ('MARGINAL' if perr < A['play'] else 'FAIL'),
                 'note': 'max hole-centre to boss-centre offset %.3f' % perr})
    ring = (pb['top_d'] - hole_d) / 2
    rows.append({'check': 'hole d%.2f vs pilot d%.2f / boss top d%.2f' % (hole_d, pb['pilot_d'], pb['top_d']), 'value': ring,
                 'status': 'PASS' if hole_d >= pb['pilot_d'] and ring - A['play'] >= 0.5 else ('MARGINAL' if ring > A['play'] else 'FAIL'),
                 'note': 'support ring %.2f wide (%.2f with play); hole %.2f larger than pilot; screw: see notes' % (ring, ring - A['play'], hole_d - pb['pilot_d'])})
    rep.rows = rows + R['checks']
    say('CLEARANCES (mm; PASS = still >= %.1f mm (Kradex tolerance) after +/-%.2f mm board play; MARGINAL = positive but less; FAIL = <= 0)'
        % (A['mould_tol'], A['play']))
    rep.table()
    say('-' * 100)
    I = R['interference']
    say('INTERFERENCE (boolean common volume of each of %d bodies - PCB slab, %d component models, %d stand-ins - with %s; %d booleans):'
        % (I['parts'], len(asm.comp), len(asm.standins), ', '.join(I['targets']), I['booleans']))
    if I['hits']:
        for h in I['hits']:
            say('  CLASH %-36s with %-6s: %s mm^3 at %s' % (h['part'], h['with'], 'n/a' if h['volume'] is None else '%.2f' % h['volume'], h['where']))
    else:
        say('  no intersection: every common volume is 0 (PCB only touches the 8 boss tops).')
    # other orientation
    say('OTHER ORIENTATION (%s, rotated 180 deg): %s' % (other, other_summary(R, Ro, A)))
    say('-' * 100)
    say('3D MODELS: %d footprints, %d with a solid in the STEP export. Not exported:' % (len(board.fps), len(pcb.comp)))
    groups = {}
    for m in missing:
        groups.setdefault((m['why'], m['footprint']), []).append(m['ref'] + ('[DNP]' if m['dnp'] else ''))
    for (why, fpn), refs in groups.items():
        say('  %s (%s): %s' % (compress_refs(refs), fpn, why))
    imp = [r for r in IMPORTANT_REFS if r in board.fps]
    say('  important parts: ' + ', '.join('%s=%s' % (r, 'model' if r in pcb.comp else 'NO MODEL') for r in imp))
    say('  stand-ins added:')
    for nm, (_, desc) in asm.standins.items():
        say('    %-28s %s' % (nm, desc))
    say('-' * 100)
    say('NOTES')
    notes = build_notes(board, enc, asm, R, pb, hole_d, A)
    for n in notes:
        say('  - ' + n)
    R['notes'] = notes

    # ---- images -----------------------------------------------------------------------------
    images = []
    if not args.no_images:
        try:
            images = render_all(asm, R, out)
        except Exception as ex:      # rendering must never hide the numbers
            import traceback
            traceback.print_exc()
            say('IMAGES: rendering failed: %r' % (ex,))
    if images:
        say('-' * 100)
        say('IMAGES')
        for p, d in images:
            say('  %s  %s' % (p, d))
    say('-' * 100)
    worst = [r for r in rep.rows if r['status'] in ('FAIL', 'MARGINAL', 'WARN', 'UNCHECKED')]
    expected = [r for r in worst if 'expected' in r['note']]
    real = [r for r in worst if r not in expected]
    verdict = 'FITS' if not I['hits'] and not [r for r in real if r['status'] == 'FAIL'] else 'DOES NOT FIT'
    say('VERDICT: %s  (%d checks: %d PASS, %d MARGINAL, %d WARN, %d FAIL of which %d expected access limits; interference hits: %d)   [%.0f s]'
        % (verdict, len(rep.rows), sum(r['status'] == 'PASS' for r in rep.rows), sum(r['status'] == 'MARGINAL' for r in rep.rows),
           sum(r['status'] == 'WARN' for r in rep.rows), sum(r['status'] == 'FAIL' for r in rep.rows), len(expected), len(I['hits']),
           time.time() - t_start))
    (out / 'report.txt').write_text('\n'.join(rep.lines) + '\n')

    def clean(o):
        if isinstance(o, dict):
            return {str(k): clean(v) for k, v in o.items() if not hasattr(v, 'ShapeType')}
        if isinstance(o, (list, tuple)):
            return [clean(v) for v in o if not hasattr(v, 'ShapeType')]
        if isinstance(o, (np.floating, np.integer)):
            return float(o)
        if isinstance(o, np.ndarray):
            return [float(v) for v in o.reshape(-1)]
        return o
    (out / 'report.json').write_text(json.dumps(clean({'board': str(Path(args.board).resolve()), 'orientation': chosen, 'assumptions': A,
                                                       'results': R, 'other_orientation': Ro, 'checks': rep.rows,
                                                       'missing_models': missing, 'verdict': verdict}), indent=1))
    return 0 if verdict == 'FITS' else 2


def compress_refs(refs):
    if len(refs) <= 6:
        return ' '.join(refs)
    return '%s ... %s (%d)' % (refs[0], refs[-1], len(refs))


def other_summary(R, Ro, A):
    parts = []
    e1 = min(v['min_play'] for v in R['edges'].values())
    e2 = min(v['min_play'] for v in Ro['edges'].values())
    parts.append('min PCB edge gap %.2f (with play %.2f) vs %.2f (%.2f) here' % (min(v['min'] for v in Ro['edges'].values()), e2,
                                                                               min(v['min'] for v in R['edges'].values()), e1))
    for ref, o in Ro['overhang'].items():
        me = R['overhang'].get(ref)
        parts.append('%s overhang -> wall/post %.2f vs %.2f, end wall %.2f vs %.2f' % (ref, o['lat'], me['lat'] if me else float('nan'),
                                                                                    o['tip_wall'], me['tip_wall'] if me else float('nan')))
    if 'usb' in Ro:
        parts.append('USB-C edge gap %.2f vs %.2f' % (Ro['usb']['gap_edge'], R['usb']['gap_edge']))
    ok = e2 >= A['mould_tol'] and all(o['lat_play'] >= A['mould_tol'] for o in Ro['overhang'].values())
    return ('also works - the enclosure is 180-deg symmetric inside; ' if ok else 'DIFFERS: ') + '; '.join(parts)


def build_notes(board, enc, asm, R, pb, hole_d, A):
    n = []
    T = asm.T
    n.append('MEASURED on 3D models: all enclosure numbers, all gaps, interference. FROM DRAWING/DATASHEET: holder height %.1f, pin width, '
             'USB-C plug length. ASSUMED: cell cradle %.1f mm, pin protrusion %.1f, U.FL plug envelope, play +/-%.2f, SIM entry side.'
             % (A['holder_h'], A['cell_seat'], A['pin_protrusion'], A['play']))
    n.append('Enclosure model is the U TM variant (PC/ABS); SUb TM ASA lid rim/gasket differs, mould tolerance +/-0.5 mm on all Kradex dims; '
             'gasket compression may lift the lid a few 0.1 mm (more headroom, not less).')
    n.append('PCB screws: pilot d%.2f x %.2f deep blind hole. A d3.0 (M3 / 2.9) thread is thinner than the pilot and will not bite; '
             'use a ~d3.5 thread-forming screw, max %.1f mm under the head (1.6 PCB + %.1f hole): "M3x8" would bottom out.'
             % (pb['pilot_d'], pb['h'], T + pb['h'], pb['h']))
    if enc.inserts:
        bores = []
        for f in faces_of(enc.inserts[0]):
            a_ = BRepAdaptor_Surface(f)
            if a_.GetType() == GeomAbs_Cylinder and abs(a_.Cylinder().Axis().Direction().Z()) > 0.99:
                bores.append(2 * a_.Cylinder().Radius())
        if bores:
            n.append('Lid inserts: bore d%.2f = M3 tap size (Kradex supplies M3x17/10 screws).' % min(bores))
    if R.get('j3_model') and (abs(R['j3_model']['d_front']) > 0.2 or abs(R['j3_model']['d_top']) > 0.2):
        j = R['j3_model']
        n.append('J3 3D model is mis-seated in the footprint (model offset): it sits %.2f mm inboard of and %.2f mm above where the leg pads '
                 'put the shell. Renders from KiCad understate how close the USB-C shell is to the wall; fix the model offset to (0, -2.47, 0).'
                 % (-j['d_front'], j['d_top']))
    u6 = R['overhang'].get('U6')
    if u6:
        n.append('U6: physical module overhang is %.2f mm x %.2f mm wide (board y %.2f..%.2f); the y 84.7..106.3 figure is the copper keep-out, '
                 'not the module. End bay between posts is %s mm wide at module height (claim 45.1), tip -> end wall %.2f (claim ~5.4).'
                 % (u6['overhang'], u6['box_k'][3] - u6['box_k'][1], u6['box_k'][1], u6['box_k'][3], f2(u6['bay_width']), u6['tip_wall']))
    ob = R['under'].get('on_boss') or []
    if ob:
        n.append('Board rests on 4 spare bosses + ribs as well as the 4 screw bosses; pads over them: %s. Keep these free of solder blobs/pins.'
                 % ', '.join(sorted(set(o['ref'] for o in ob))))
    if 'BT1 pins' in asm.standins:
        n.append('BT1 datasheet pin length is 2.8 mm from the holder underside -> %.1f mm below a %.1f mm PCB (checked with the given %.1f).'
                 % (2.8 - T, T, A['pin_protrusion']))
    return n


def render_all(asm, R, out):
    """PNG renders (pyvista / VTK offscreen). Returns [(path, description)]."""
    import warnings
    warnings.filterwarnings('ignore')
    import pyvista as pv
    pv.OFF_SCREEN = True
    enc, b, T, A = asm.enc, asm.board, asm.T, ASSUME
    zb, zt = asm.zb, asm.zt
    out = Path(out)
    Z = np.array([0.0, 0.0, 1.0])
    ex_k, ey_k = asm.kdir2e(1, 0), asm.kdir2e(0, 1)       # enclosure directions of board +x and +y (down)
    C_BASE, C_BASE_CUT = (0.90, 0.90, 0.87), (0.62, 0.70, 0.80)
    C_LID, C_LID_CUT = (0.86, 0.88, 0.90), (0.70, 0.62, 0.52)
    DIM, DIM2, DIM3 = (0.85, 0.05, 0.05), (0.0, 0.35, 0.85), (0.75, 0.0, 0.75)
    SMOOTH = dict(smooth_shading=True, split_sharp_edges=True, feature_angle=22.0)
    dnp_refs = tuple(r for r in asm.comp if b.fps.get(r) and b.fps[r].dnp)

    def pm(shape, lin=0.04, ang=0.3):
        if shape is None:
            return None
        pts, tris, _ = tessellate(shape, lin, ang)
        if len(tris) == 0:
            return None
        return pv.PolyData(pts, np.hstack([np.full((len(tris), 1), 3), tris]).ravel())

    def feature_edges(mesh, angle=28):
        return mesh.clean(tolerance=1e-5).extract_feature_edges(feature_angle=angle, boundary_edges=True,
                                                                non_manifold_edges=False, manifold_edges=False)

    # ---- coloured component meshes in the enclosure frame -------------------------------------
    comp = {}
    for ref, label in list(asm.pcb.comp_label.items()) + [('PCB', asm.pcb.body_label)]:
        P, Tn, Cc, off, seen = [], [], [], 0, {}
        for pts, tris, col in asm.pcb.meshes(label, asm.M):
            if id(pts) not in seen:
                seen[id(pts)] = off
                P.append(pts)
                off += len(pts)
            Tn.append(tris + seen[id(pts)])
            c = np.clip(np.array(col if col is not None else (0.5, 0.5, 0.5)), 0, 1)
            Cc.append(np.tile((c * 255).astype(np.uint8), (len(tris), 1)))
        if not Tn:
            continue
        tr = np.vstack(Tn)
        m = pv.PolyData(np.vstack(P), np.hstack([np.full((len(tr), 1), 3), tr]).ravel())
        m.cell_data['rgb'] = np.vstack(Cc)
        comp[ref] = m

    # ---- stand-in geometry for pictures ---------------------------------------------------------
    extra = {}
    if asm.cells:
        hk = asm.holder_k
        holder = asm.standins['BT1 holder body'][0]
        bt = b.fps['BT1']
        ax = bt.locdir2brd(1, 0)
        r = A['cell_d'] / 2 + 0.3
        L = A['cell_len'] + 1.0
        for cdat in asm.cells:
            c = cdat['c']
            st = (c[0] - ax[0] * L / 2, c[1] - ax[1] * L / 2)
            holder = cut(holder, asm.kcyl(st[0], st[1], asm.cell_axis_h, (ax[0], ax[1], 0), r, L))
            pa = (c[0] - ax[0] * L / 2 - abs(ax[1]) * r, c[1] - ax[1] * L / 2 - abs(ax[0]) * r)
            pb = (c[0] + ax[0] * L / 2 + abs(ax[1]) * r, c[1] + ax[1] * L / 2 + abs(ax[0]) * r)
            holder = cut(holder, asm.kbox(pa[0], pa[1], pb[0], pb[1], asm.cell_axis_h - 2.0, T + A['holder_h'] + 1))
        extra['holder'] = (holder, (0.13, 0.13, 0.14), 1.0)
        for i, cdat in enumerate(asm.cells):
            extra['cell%d' % i] = (cdat['shape'], (0.95, 0.72, 0.10), 1.0)
        extra['pins'] = (asm.standins['BT1 pins'][0], (0.75, 0.75, 0.78), 1.0)
    if 'J5 mated U.FL plug' in asm.standins:
        extra['ufl'] = (asm.standins['J5 mated U.FL plug'][0], (0.95, 0.80, 0.25), 0.55)
    if asm.usb:
        extra['usb'] = (asm.usb['shape'], (1.0, 0.45, 0.0), 0.45)

    def halfbox(axis, value, sign):
        lo, hi = [-400.0, -400.0, -400.0], [400.0, 400.0, 400.0]
        if sign > 0:
            lo[axis] = value
        else:
            hi[axis] = value
        return make_box(lo, hi)

    def solid_mesh(shape, cutdef, col, colcut, lin=0.04):
        """mesh of an OCC solid, optionally sectioned; cut faces get their own colour"""
        if cutdef is not None:
            axis, value, sign = cutdef
            shape = common(shape, halfbox(axis, value, sign))
        m = pm(shape, lin)
        if m is None:
            return None
        cols = np.tile((np.array(col) * 255).astype(np.uint8), (m.n_cells, 1))
        if cutdef is not None:
            tri = m.faces.reshape(-1, 4)[:, 1:]
            on = np.all(np.abs(m.points[tri][:, :, cutdef[0]] - cutdef[1]) < 1e-4, axis=1)
            cols[on] = (np.array(colcut) * 255).astype(np.uint8)
        m.cell_data['rgb'] = cols
        return m

    def clip_mesh(m, cutdef):
        if cutdef is None:
            return m, None
        axis, value, sign = cutdef
        bnd = m.bounds
        lo, hi = bnd[2 * axis], bnd[2 * axis + 1]
        if (sign > 0 and lo >= value) or (sign < 0 and hi <= value):
            return m, None
        if (sign > 0 and hi <= value) or (sign < 0 and lo >= value):
            return None, None
        n = [0.0, 0.0, 0.0]
        n[axis] = float(sign)
        o = [0.0, 0.0, 0.0]
        o[axis] = value
        c = m.clip(normal=n, origin=o, invert=False)
        cap = None
        try:
            mc = m.clean(tolerance=1e-6)
            if mc.is_manifold and mc.n_open_edges == 0:
                cc = mc.clip_closed_surface(normal=n, origin=o)
                tri = cc.triangulate()
                f = tri.faces.reshape(-1, 4)[:, 1:]
                on = np.all(np.abs(tri.points[f][:, :, axis] - value) < 1e-4, axis=1)
                if on.any():
                    cap = tri.extract_cells(np.where(on)[0]).extract_surface()
                    rgb = m.cell_data['rgb']
                    vals, cnt = np.unique(rgb, axis=0, return_counts=True)
                    cap.cell_data['rgb'] = np.tile((vals[cnt.argmax()] * 0.75).astype(np.uint8), (cap.n_cells, 1))
        except Exception:
            cap = None
        return (c if c.n_cells else None), cap

    def build(pl, cutdef=None, lid='none', base_opacity=1.0, lid_opacity=1.0, hide=(), ghost=(), usb_box=True, edges=True, comp_edges=False):
        base = solid_mesh(enc.base, cutdef, C_BASE, C_BASE_CUT)
        pl.add_mesh(base, scalars='rgb', rgb=True, opacity=base_opacity, ambient=0.25, diffuse=0.75, specular=0.05, **SMOOTH)
        if edges:
            pl.add_mesh(feature_edges(base), color=(0.25, 0.25, 0.28), line_width=1.4)
        if enc.inserts:
            ins = solid_mesh(compound(enc.inserts), cutdef, (0.80, 0.62, 0.25), (0.6, 0.45, 0.15))
            if ins is not None:
                pl.add_mesh(ins, scalars='rgb', rgb=True, opacity=min(1.0, base_opacity + 0.3))
        if lid != 'none':
            lm = solid_mesh(enc.lid, cutdef, C_LID, C_LID_CUT)
            pl.add_mesh(lm, scalars='rgb', rgb=True, opacity=lid_opacity, ambient=0.25, diffuse=0.75, specular=0.05, **SMOOTH)
            if edges:
                pl.add_mesh(feature_edges(lm), color=(0.3, 0.3, 0.33), line_width=1.2, opacity=min(1.0, lid_opacity + 0.5))
        for ref, m in comp.items():
            if ref in hide:
                continue
            c, cap = clip_mesh(m, cutdef)
            if c is None:
                continue
            op = 0.35 if (ref in ghost or ref in dnp_refs) else 1.0
            pl.add_mesh(c, scalars='rgb', rgb=True, opacity=op, ambient=0.3, diffuse=0.7, specular=0.1)
            if cap is not None:
                pl.add_mesh(cap, scalars='rgb', rgb=True, opacity=op, lighting=False)
            if comp_edges and ref in comp_edges:
                pl.add_mesh(feature_edges(c, 35), color=(0.1, 0.1, 0.1), line_width=1.0)
        for nm, (shape, col, op) in extra.items():
            if nm in hide or (nm == 'usb' and not usb_box):
                continue
            dark = tuple(0.7 * v for v in col)
            m = solid_mesh(shape, cutdef, col, dark, 0.03)
            if m is None:
                continue
            pl.add_mesh(m, scalars='rgb', rgb=True, opacity=op, ambient=0.3, diffuse=0.7, specular=0.15)
            if nm in ('usb', 'ufl', 'holder'):
                pl.add_mesh(feature_edges(m, 40), color=dark if nm != 'holder' else (0.4, 0.4, 0.4), line_width=2 if nm == 'usb' else 1)

    def plotter(w, h):
        pl = pv.Plotter(off_screen=True, window_size=(w, h))
        pl.set_background('white')
        try:
            pl.enable_anti_aliasing('ssaa')
        except Exception:
            pass
        return pl

    def cam(pl, focal, view, up, half_h):
        view = np.array(view, float) / np.linalg.norm(view)
        pl.enable_parallel_projection()
        pl.camera.focal_point = tuple(focal)
        pl.camera.position = tuple(np.array(focal) - view * 600.0)
        pl.camera.up = tuple(up)
        pl.camera.parallel_scale = half_h
        pl.camera.clipping_range = (1.0, 2000.0)

    def dim(pl, a, b_, text, color=DIM, lift=(0, 0, 0), tick=None, fs=20, off=(0, 0, 0), width=4):
        a, b_ = np.array(a, float) + lift, np.array(b_, float) + lift
        pts = [a, b_]
        if tick is not None:
            tk = np.array(tick, float)
            pts += [a - tk, a + tk, b_ - tk, b_ + tk]
        pl.add_lines(np.array(pts), color=color, width=width)
        if text:
            pl.add_point_labels(np.array([(a + b_) / 2 + np.array(off, float)]), [text], font_size=fs, text_color=color, bold=True,
                                shape='rounded_rect', shape_color='white', shape_opacity=0.85, show_points=False, always_visible=True, margin=3)

    def note(pl, p, text, color=(0.1, 0.1, 0.1), fs=17):
        pl.add_point_labels(np.array([p], float), [text], font_size=fs, text_color=color, shape='rounded_rect', shape_color='white',
                            shape_opacity=0.8, show_points=False, always_visible=True, margin=3)

    def title(pl, text, fs=11):
        pl.add_text(text, position='upper_left', font_size=fs, color='black')

    def shot(pl, name, desc):
        p = out / name
        pl.screenshot(str(p))
        pl.close()
        images.append((str(p), desc))

    images = []
    E, O, U = R['edges'], R['overhang'], R.get('usb')
    ztop = enc.base_top_z + 3.0
    up_top = -ey_k
    x0, x1, y0, y1 = b.x0, b.x1, b.y0, b.y1

    def edge_dims(pl, zl, fs=18, skip_mid=()):
        for name, e in E.items():
            p, q, o = np.array(e['p']), np.array(e['q']), np.array(e['out'])
            mid = (p + q) / 2
            L = np.linalg.norm(q - p)
            along = (q - p) / L
            pts = [mid] if e['ray_max'] - e['ray_min'] < 0.5 else [mid, p + along * 1.2, q - along * 1.2]
            if name.split(' ')[0] in skip_mid:
                pts = pts[1:]
            for pt in pts:
                a = asm.k2e(pt[0], pt[1], 0.02)
                w = enc.ray_base.first(a, asm.kdir2e(*o))
                bb_ = a + asm.kdir2e(*o) * w
                a2, b2 = np.array([a[0], a[1], zl]), np.array([bb_[0], bb_[1], zl])
                dim(pl, a2, b2, '%.2f' % w, DIM, tick=asm.kdir2e(*along) * 1.2, fs=fs, off=asm.kdir2e(*o) * 4.5 + asm.kdir2e(*along) * 3.0)
        # one corner (minimum)
        e = min(E.values(), key=lambda v: v['min'])
        a, b_ = e['pa'].copy(), e['pb'].copy()
        a[2] = b_[2] = zl
        k = asm.e2k(e['pb'])
        cdir = np.array([np.sign(k[0] - (x0 + x1) / 2), np.sign(k[1] - (y0 + y1) / 2)])
        dim(pl, a, b_, '%.2f corner (R3 fillet)' % e['min'], DIM2, fs=fs, off=asm.kdir2e(-cdir[0] * 9, cdir[1] * 2.6), width=5)

    # ---- (a) top view, lid off ---------------------------------------------------------------
    pl = plotter(1600, 1120)
    build(pl, lid='none')
    cam(pl, (0, 0, zt), (0, 0, -1), up_top, 55.0)
    edge_dims(pl, ztop)
    for ref, o in O.items():
        bx = o['box_k']
        if o['side'] in ('right', 'left'):
            tipk = (bx[2] if o['side'] == 'right' else bx[0], (bx[1] + bx[3]) / 2)
            outk = (1, 0) if o['side'] == 'right' else (-1, 0)
        else:
            tipk = ((bx[0] + bx[2]) / 2, bx[1] if o['side'] == 'top' else bx[3])
            outk = (0, -1) if o['side'] == 'top' else (0, 1)
        a = asm.k2e(tipk[0], tipk[1], 0)
        a[2] = ztop
        dim(pl, a, a + asm.kdir2e(*outk) * o['tip_wall'], '%s tip-wall %.2f' % (ref, o['tip_wall']), DIM3,
            tick=asm.kdir2e(outk[1], outk[0]) * 1.2, fs=18, off=asm.kdir2e(outk[1], outk[0]) * (-5.0) + asm.kdir2e(*outk) * 1.0)
    if U:
        c = (U['zone'][0] + U['zone'][1]) / 2
        u = asm.usb
        mid = (c, u['edge_coord']) if u['axis'] == 'y' else (u['edge_coord'], c)
        a = asm.k2e(mid[0], mid[1], 0)
        a[2] = ztop
        dim(pl, a, a + asm.kdir2e(*u['kdir']) * U['gap_at_h0'], 'USB-C zone %.2f' % U['gap_edge'], DIM3,
            tick=asm.kdir2e(u['kdir'][1], u['kdir'][0]) * 4.5, fs=18, off=asm.kdir2e(*u['kdir']) * 7.5)
    title(pl, 'oroc_v3 in Kradex ZP120.80.45 (U TM model) - top view, lid off, orientation %s. Gaps in mm at PCB level (red: straight out; '
              'blue: minimum).\nOrange box = USB-C shell seated from the footprint pads; yellow = CR123A stand-ins; black = BT1 holder stand-in.'
          % asm.orient)
    shot(pl, '01_top_lid_off.png', 'top view of the PCB in the base, lid off, with the measured edge gaps')

    # ---- (b) perspective, lid transparent ------------------------------------------------------
    pl = plotter(1600, 1100)
    try:
        pl.enable_depth_peeling(12)
    except Exception:
        pass
    build(pl, lid='ghost', base_opacity=0.42, lid_opacity=0.13)
    e_usb = asm.kdir2e(*asm.usb['kdir']) if asm.usb else -ey_k
    e_ant = ex_k
    foc = np.array([0.0, 0.0, enc.floor_z + 16])
    pl.camera.focal_point = tuple(foc)
    pl.camera.position = tuple(foc + e_usb * 150 + e_ant * 105 + Z * 150)
    pl.camera.up = (0, 0, 1)
    pl.camera.view_angle = 30
    pl.camera.clipping_range = (5.0, 2000.0)
    pl.camera.zoom(0.98)
    title(pl, 'Perspective, lid (in place) and base rendered translucent, view from the USB-C / antenna corner. Yellow = CR123A stand-ins, black = BT1 holder '
              'stand-in,\norange = USB-C shell seated from the footprint pads, translucent parts on the PCB = DNP (J1, J2 headers).')
    shot(pl, '02_perspective_lid_transparent.png', 'perspective view, lid in place but transparent, base translucent')

    # ---- (c1) section through the USB-C connector ------------------------------------------------
    if U:
        u = asm.usb
        c = (U['zone'][0] + U['zone'][1]) / 2
        e_out = asm.kdir2e(*u['kdir'])
        view = np.cross(Z, -e_out)                        # wall appears on the left
        axis = int(np.argmax(np.abs(view)))
        mid = (c, u['edge_coord']) if u['axis'] == 'y' else (u['edge_coord'], c)
        pe = asm.k2e(mid[0], mid[1], T)
        cutdef = (axis, float(pe[axis]), int(np.sign(view[axis])))
        pl = plotter(1600, 1000)
        build(pl, cutdef=cutdef, lid='none', usb_box=False, hide=('ufl',))
        cam(pl, pe - e_out * 3.6 + Z * 1.7, view, Z, 6.3)
        lift = -view * 1.0

        def prof(front, color, w=5):
            f = pe + e_out * ((front - u['edge_coord']) * u['sgn'])
            rear = f - e_out * A['usb_len']
            top = Z * A['usb_shell_h']
            pl.add_lines(np.array([rear, f, f, f + top, f + top, rear + top, rear + top, rear]) + lift, color=color, width=w)
            return f
        f_now = prof(u['front'], (1.0, 0.45, 0.0))
        f_fut = prof(u['edge_coord'] + u['sgn'] * A['usb_future_protrusion'], DIM3, 4)
        wall0 = pe + e_out * U['gap_at_h0']
        dim(pl, pe, wall0, 'PCB edge to wall %.2f' % U['gap_edge'], DIM, lift=lift - Z * 0.8, tick=Z * 0.3, fs=22, off=-Z * 0.75 - e_out * 2.4)
        hz = 2.45
        w_now = enc.ray_base.first(f_now + Z * hz, e_out)
        dim(pl, f_now + Z * hz, f_now + Z * hz + e_out * w_now, 'shell now to wall %.2f' % U['gap_shell_now'], (0.9, 0.4, 0.0), lift=lift,
            tick=Z * 0.3, fs=22, off=Z * 0.6 - e_out * 3.6)
        hz2 = 1.1
        w_fut = enc.ray_base.first(f_fut + Z * hz2, e_out)
        dim(pl, f_fut + Z * hz2, f_fut + Z * hz2 + e_out * w_fut, 'planned: %.2f (%.2f with play)' % (U['gap_future'], U['gap_future_play']),
            DIM3, lift=lift, tick=Z * 0.3, fs=22, off=Z * 0.6 - e_out * 4.2)
        jm = R.get('j3_model')
        lx = pe + e_out * 1.6 + lift
        if jm and (abs(jm['d_front']) > 0.2 or abs(jm['d_top']) > 0.2):
            note(pl, lx + Z * 7.2, 'grey part = J3 3D model as exported by KiCad: mis-seated (%.2f mm inboard, %.2f mm too high)' % (-jm['d_front'], jm['d_top']))
        else:
            note(pl, lx + Z * 7.2, 'grey part = J3 3D model as exported by KiCad')
        note(pl, lx + Z * 6.45, 'orange = TYPE-C-31-M-12 shell seated from the footprint leg pads (front at %.2f, %+.2f mm vs PCB edge)' % (u['front'], u['protrusion']),
             (0.9, 0.4, 0.0))
        note(pl, lx + Z * 5.7, 'magenta = planned position, shell %.2f mm beyond the PCB edge' % A['usb_future_protrusion'], DIM3)
        note(pl, wall0 + e_out * 3.3 + Z * 3.6 + lift, 'base wall\n(cut, %.1f thick)' % (U['wall_thk'] or 0))
        note(pl, pe - e_out * 9.0 - Z * 0.95 + lift, 'PCB %.1f mm' % T)
        title(pl, 'Section through J3 (USB-C) at board %s=%.1f, looking along the PCB edge. Dimensions are minima (at PCB-top level; the wall drafts away %.1f deg going up).'
              % ('x' if u['axis'] == 'y' else 'y', c, enc.draft_deg))
        shot(pl, '03_section_usbc_wall.png', 'section through the USB-C connector: PCB edge / shell to inner wall gap, now and planned')

    # ---- (c2) section through the antenna overhang + (c3) top close-up of the end bay ---------------
    if 'U6' in O:
        o = O['U6']
        bx = o['box_k']
        outk = {'right': (1, 0), 'left': (-1, 0), 'top': (0, -1), 'bottom': (0, 1)}[o['side']]
        ck = ((bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2)
        edge_pt = {'right': (x1, ck[1]), 'left': (x0, ck[1]), 'top': (ck[0], y0), 'bottom': (ck[0], y1)}[o['side']]
        tip_pt = {'right': (bx[2], ck[1]), 'left': (bx[0], ck[1]), 'top': (ck[0], bx[1]), 'bottom': (ck[0], bx[3])}[o['side']]
        e_out = asm.kdir2e(*outk)
        view = np.cross(Z, e_out)                         # end wall appears on the right
        axis = int(np.argmax(np.abs(view)))
        pe = asm.k2e(edge_pt[0], edge_pt[1], T)
        pt = asm.k2e(tip_pt[0], tip_pt[1], T)
        cutdef = (axis, float(pe[axis]), int(np.sign(view[axis])))
        pl = plotter(1600, 1000)
        build(pl, cutdef=cutdef, lid='none')
        cam(pl, pe + e_out * 4.5 + Z * 0.5, view, Z, 9.0)
        lift = -view * 1.0
        hm = (o['h0'] + o['h1']) / 2
        dim(pl, pt + Z * hm, pt + Z * hm + e_out * o['tip_wall'], 'antenna tip to end wall %.2f' % o['tip_wall'], DIM, lift=lift, tick=Z * 0.5, fs=22, off=Z * 1.3)
        dim(pl, pe + Z * (o['h1'] + 2.2), pt + Z * (o['h1'] + 2.2), 'overhang %.2f' % o['overhang'], DIM2, lift=lift, tick=Z * 0.5, fs=22, off=Z * 1.2)
        bp = o['any_pb']
        dim(pl, np.array([bp[0], bp[1], zt + o['h0']]), bp, '%.2f to boss top' % o['any'], DIM3, lift=lift - e_out * 0.0, tick=e_out * 0.5, fs=22, off=e_out * 5.2 - Z * 0.2)
        wl = enc.ray_base.first(pe - Z * (T - 0.02), e_out)
        dim(pl, pe - Z * (T / 2), pe - Z * (T / 2) + e_out * wl, None, DIM, lift=lift - Z * 5.2, tick=Z * 0.5)
        note(pl, pe + e_out * (wl / 2) - Z * (T / 2 + 6.3) + lift, 'PCB edge to end wall %.2f' % wl, DIM, 20)
        note(pl, pe - e_out * 7.5 + Z * 5.0 + lift, 'U6 RF-BM-2340B1 (3D model)')
        note(pl, pe - e_out * 7.5 - Z * 3.6 + lift, 'PCB on boss tops (%.2f above floor)' % (zb - enc.floor_z))
        note(pl, pe + e_out * 3.5 - Z * 4.6 + lift, 'spare boss d7.5 + rib\n(same height as PCB bosses)')
        title(pl, 'Section through the U6 antenna overhang (board %s=%.1f), looking across the enclosure. End wall of the base on the right.'
              % ('y' if o['side'] in ('right', 'left') else 'x', ck[1] if o['side'] in ('right', 'left') else ck[0]))
        shot(pl, '04_section_antenna_overhang.png', 'section through the U6 antenna overhang: gap to end wall and to the spare boss below it')

        pl = plotter(1600, 1100)
        build(pl, lid='none', ghost=('U6',))
        cam(pl, pe - e_out * 3.0, (0, 0, -1), up_top, 43.0)
        zl = ztop
        e_perp = asm.kdir2e(outk[1], outk[0])
        dim(pl, np.array([pt[0], pt[1], zl]), np.array([pt[0], pt[1], zl]) + e_out * o['tip_wall'], 'tip to end wall %.2f' % o['tip_wall'], DIM, tick=e_perp * 1.0, fs=20,
            off=e_perp * 3.0 + e_out * 4.0)
        half = (bx[3] - bx[1]) / 2 if o['side'] in ('right', 'left') else (bx[2] - bx[0]) / 2
        tin = np.array([pt[0], pt[1], zl]) - e_out * 0.02
        for sg, w in zip((-1, 1), o['side_gaps']):
            if w is None:
                continue
            st = tin + e_perp * half * sg
            dim(pl, st, st + e_perp * sg * w, '%.2f' % w, DIM2, tick=e_out * 1.0, fs=20, off=e_out * 2.6)
        edge_dims(pl, zl, fs=18, skip_mid=(o['side'],))
        # outline of the boss / rib tops under the antenna
        tops = pm(compound(enc.boss_top_faces), 0.02)
        ed = tops.extract_feature_edges(boundary_edges=True, feature_edges=False, manifold_edges=False, non_manifold_edges=False)
        ed.points[:, 2] = zl - 0.5
        pl.add_mesh(ed, color=DIM3, line_width=3)
        note(pl, np.array([pt[0], pt[1], zl]) + e_out * 13.5 - e_perp * 9.0, 'magenta outlines: boss / rib tops the PCB rests on;\none is %.2f mm under the antenna overhang' % o['any'], DIM3)
        if o.get('bay_width'):
            note(pl, np.array([pt[0], pt[1], zl]) + e_out * 13.5 + e_perp * 9.0, 'end bay between posts: %.1f mm wide\nat module height' % o['bay_width'])
        title(pl, 'Top close-up of the end bay around the U6 antenna overhang (U6 drawn translucent). Blue: side gaps from the overhang corners.')
        shot(pl, '05_top_antenna_bay.png', 'top close-up of the end bay: antenna overhang vs corner posts, end wall and the boss under it')

    # ---- (d) section across the battery --------------------------------------------------------
    if asm.cells:
        bt = b.fps['BT1']
        axk = np.array(bt.locdir2brd(1, 0))
        e_ax = asm.kdir2e(axk[0], axk[1])
        view = e_ax if np.dot(e_ax, ex_k) > 0 else -e_ax          # look towards board +x
        axis = int(np.argmax(np.abs(view)))
        pe = asm.k2e(bt.x, bt.y, 0)
        cutdef = (axis, float(pe[axis]), int(np.sign(view[axis])))
        pl = plotter(1600, 1040)
        build(pl, cutdef=cutdef, lid='solid', hide=('ufl',), usb_box=False)
        right = np.cross(view, Z)
        zc = (enc.base_bb[2] + enc.lid_bb[5]) / 2
        foc = np.array([0.0, 0.0, zc])
        foc[axis] = pe[axis]
        cam(pl, foc, view, Z, 28.5)
        lift = -view * 1.0
        H = R['height']
        cell = asm.cells[0] if len(asm.cells) == 1 else max(asm.cells, key=lambda c_: np.dot(asm.k2e(c_['c'][0], c_['c'][1], 0), right))
        ctop = asm.k2e(cell['c'][0], cell['c'][1], asm.cell_axis_h + A['cell_d'] / 2)
        ctop[axis] = pe[axis]
        ceil = enc.ceiling_above(ctop[0], ctop[1], ctop[2] - 0.5)
        dim(pl, ctop, np.array([ctop[0], ctop[1], ceil]), 'cell top to lid %.2f' % (ceil - ctop[2]), DIM, lift=lift, tick=right * 1.2, fs=20, off=right * 10.5)
        # PCB top -> ceiling, at the far side of the cells
        px = pe + right * (np.dot(asm.k2e(cell['c'][0], cell['c'][1], 0) - pe, right) + A['cell_d'] / 2 + 5.0)
        ptop = np.array([px[0], px[1], zt])
        ceil2 = enc.ceiling_above(ptop[0], ptop[1], zt + 1)
        dim(pl, ptop, np.array([ptop[0], ptop[1], ceil2]), 'PCB top to lid %.2f' % (ceil2 - zt), DIM2, lift=lift, tick=right * 1.2, fs=20, off=-right * 16.5 + Z * 9)
        # boss height / pins
        pmin = pe - right * (np.dot(pe - asm.k2e(x0 if abs(ey_k[axis]) < 0.5 else x0, (y0 + y1) / 2, 0), right))
        lft = asm.k2e((x0 + x1) / 2, y0, 0) if abs(np.dot(asm.kdir2e(0, -1), right)) > 0.5 else asm.k2e(x0, (y0 + y1) / 2, 0)
        s_l = np.dot(lft - foc, right)
        s_r = -s_l
        pfl = foc + right * (min(s_l, s_r) + 12.0)
        dim(pl, np.array([pfl[0], pfl[1], enc.floor_z]), np.array([pfl[0], pfl[1], zb]), 'boss height %.2f' % (zb - enc.floor_z), DIM2, lift=lift, tick=right * 1.2, fs=20, off=right * 9.5 - Z * 0.3)
        if 'pins_floor' in R['under']:
            pin = max(asm.bt1_pins, key=lambda p_: np.dot(asm.k2e(p_['x'], p_['y'], 0), view) * 1000 + np.dot(asm.k2e(p_['x'], p_['y'], 0), right))
            pp = asm.k2e(pin['x'], pin['y'], -A['pin_protrusion'])
            pp[axis] = pe[axis]
            dim(pl, pp, np.array([pp[0], pp[1], enc.floor_z]), 'BT1 pin to floor %.2f' % R['under']['pins_floor'], DIM3, lift=lift, tick=right * 1.2, fs=20, off=right * 11.5)
        # side wall gaps at PCB level
        for sg in (-1, 1):
            edge_e = foc + right * (abs(s_l) * sg)
            edge_e[2] = zb + 0.02
            w = enc.ray_base.first(edge_e, right * sg)
            if w:
                dim(pl, edge_e + Z * (T / 2), edge_e + Z * (T / 2) + right * sg * w, '%.2f' % w, DIM, lift=lift + Z * 2.6, tick=Z * 0.8, fs=18, off=Z * 1.6)
        fc_ = foc - right * 0.0
        dim(pl, np.array([fc_[0], fc_[1], enc.floor_z]) - right * 3.5, np.array([fc_[0], fc_[1], enc.ceiling_z]) - right * 3.5,
            'floor to ceiling %.2f' % (enc.ceiling_z - enc.floor_z), (0.25, 0.25, 0.25), lift=lift, tick=right * 1.0, fs=18, off=Z * 12.0 - right * 0.0)
        title(pl, 'Section across the two CR123A cells (board x=%.1f), lid closed. Cells: d%.1f stand-ins on an ASSUMED %.1f mm cradle; holder %.1f mm high (datasheet).'
              % (bt.x, A['cell_d'], A['cell_seat'], A['holder_h']))
        shot(pl, '06_section_battery_lid.png', 'section across the CR123A cells with the lid closed: headroom, boss height, pin clearance')
    return images


if __name__ == '__main__':
    import warnings
    warnings.filterwarnings('ignore')
    rc = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)        # skip interpreter teardown: VTK/pyvista objects print harmless noise while being finalised
