"""Netlist from the schematic via `kicad-cli sch export netlist`."""
import os
import tempfile
from dataclasses import dataclass, field

from common import ROOT_SCH, kicad_cli, parse, find, findall


@dataclass
class Component:
    ref: str
    value: str
    footprint: str
    sheet_path: str      # "/<sheet uuid>/"
    sheet_name: str      # "Power and USB"
    sheet_file: str      # "power_usb.kicad_sch"
    tstamp: str          # symbol uuid
    fields: dict = field(default_factory=dict)
    dnp: bool = False
    exclude_from_bom: bool = False
    exclude_from_board: bool = False

    @property
    def path(self):
        return self.sheet_path.rstrip('/') + '/' + self.tstamp


@dataclass
class Netlist:
    components: dict          # ref -> Component
    nets: list                # [(code, name)] sorted by code, code >= 1
    pins: dict                # (ref, pin) -> (code, name, pinfunction, pintype)

    def net_code(self, name):
        for c, n in self.nets:
            if n == name:
                return c
        return None

    def net_names(self):
        return [n for _, n in self.nets]


def _prop(comp, name):
    for p in findall(comp, 'property'):
        if find(p, 'name')[1] == name:
            v = find(p, 'value')
            return v[1] if v and len(v) > 1 else ''
    return None


def export(sch=ROOT_SCH):
    out = os.path.join(tempfile.gettempdir(), 'oroc_v3_pcbgen.net')
    kicad_cli('sch', 'export', 'netlist', '--format', 'kicadsexpr', '-o', out, sch)
    return load(out)


def load(path):
    doc = parse(open(path).read())
    comps = {}
    for c in findall(find(doc, 'components'), 'comp'):
        ref = find(c, 'ref')[1]
        fields = {}
        fl = find(c, 'fields')
        if fl:
            for f in findall(fl, 'field'):
                fields[find(f, 'name')[1]] = f[2] if len(f) > 2 else ''
        sp = find(c, 'sheetpath')
        comps[ref] = Component(
            ref=ref,
            value=find(c, 'value')[1],
            footprint=find(c, 'footprint')[1],
            sheet_path=find(sp, 'tstamps')[1],
            sheet_name=find(sp, 'names')[1].strip('/'),
            sheet_file=_prop(c, 'Sheetfile') or '',
            tstamp=find(c, 'tstamps')[1],
            fields=fields,
            dnp=_prop(c, 'dnp') is not None,
            exclude_from_bom=_prop(c, 'exclude_from_bom') is not None,
            exclude_from_board=_prop(c, 'exclude_from_board') is not None,
        )
    nets = []
    pins = {}
    for n in findall(find(doc, 'nets'), 'net'):
        code = int(find(n, 'code')[1])
        name = find(n, 'name')[1]
        nets.append((code, name))
        for node in findall(n, 'node'):
            pf = find(node, 'pinfunction')
            pt = find(node, 'pintype')
            pins[(find(node, 'ref')[1], find(node, 'pin')[1])] = (
                code, name, pf[1] if pf else None, pt[1] if pt else None)
    nets.sort()
    return Netlist(comps, nets, pins)
