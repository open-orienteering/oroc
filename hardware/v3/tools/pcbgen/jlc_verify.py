#!/usr/bin/env python3
"""Check the BOM against the LCSC parts JLC will pick: value, package, orientation, stock.

    python3 tools/pcbgen/jlc_verify.py [--refresh] [--no-stock]
    python3 tools/pcbgen/jlc_verify.py --sync-db      # only bring jlcpcb/project.db in line with the board

For every fitted part with an LCSC code the EasyEDA catalogue record of that part is fetched
(easyeda2kicad's API client; cached in ~/.cache/oroc_v2-easyeda/, --refresh re-downloads):

* value: the record's Value (passives: "61.9kΩ", "100nF") must equal the schematic value;
  for everything else the schematic value must be the start of the manufacturer part number
  (LIS2DE12 ~ LIS2DE12TR).  Parts whose schematic value is a function label (J2 "I_MEAS")
  have their expected MPN in `MPN_OF`.  Four resistor codes were wrong by value once (6.2k
  ordered as 61.9k, the TPS62902 VSET resistor) while package and rotation were fine.
* package/orientation: the record's footprint pads are overlaid on the pads of the KiCad
  footprint used on the board.  The rotation that makes them coincide is the CPL offset JLC
  needs (`fab.JLC_ROTATION`); a bad fit means the LCSC part has another package than the
  footprint (an 0603 code on an 0402 footprint, a DIP switch with a wider lead span, ...).
* centre: where the EasyEDA origin (JLC's placement reference) lands in the KiCad footprint;
  it must agree with `fab.JLC_ORIGIN` (the 1x2 header: KiCad's origin is pin 1, JLC's is the
  middle, 1.27 mm away).
* stock: JLC's own part page says InStock / OutOfStock for its assembly warehouse (basic
  parts are stocked there even when LCSC retail shows 0); OutOfStock is a problem.  The live
  LCSC retail count is printed next to it as a hint for extended parts (the EasyEDA record's
  stock field is a years-old snapshot and is not used).  --no-stock skips the page fetches.

Exit status 1 on any problem.  Needs network access the first time a part is seen.
"""
import json
import math
import os
import re
import sys

from common import PCB_FILE, parse, find, findall
import fab
import netlist as N

CACHE_DIR = os.path.join(os.path.expanduser('~'), '.cache', 'oroc_v2-easyeda')
EE_UNIT = 0.254                       # EasyEDA footprint unit: 10 mil
FIT_OK = 0.3                          # mm rms between the overlaid pad centres
ORIGIN_OK = 0.15                      # mm between JLC's part centre and what fab.JLC_ORIGIN puts on the CPL

# Expected manufacturer part number where the schematic Value is a label, not a part name.
MPN_OF = {
    'J1': 'PZ2.54-0102P-H25', 'J2': 'PZ2.54-0102P-H25',
    'J5': 'KH-IPEX-K501-29',
}
# Per-footprint KiCad->EasyEDA pad-number remaps where pad '1' has a different pin function in EasyEDA.
# Without this, best_fit matches KiCad pad '1' (SIG) to EasyEDA pad '1' (rear GND) on U.FL C411563!
PAD_MAP = {
    'oroc_v3:U.FL_KH-IPEX-K501-29': {'1': '4'},
}

_SI = {'p': 1e-12, 'n': 1e-9, 'u': 1e-6, 'µ': 1e-6, 'm': 1e-3, 'k': 1e3, 'K': 1e3, 'M': 1e6, 'G': 1e9}


def parse_value(text):
    """'61.9k', '4.7MΩ', '100nF', '0R', '1uH', '22uF' -> float in base units, else None."""
    m = re.fullmatch(r'\s*(\d+(?:\.\d+)?)\s*([pnuµmkKMG]?)\s*(?:[ΩRFH]|ohm)?\s*', text or '')
    if not m:
        return None
    return float(m.group(1)) * _SI.get(m.group(2), 1.0)


def _api():
    from easyeda2kicad.easyeda import easyeda_api
    api = easyeda_api.EasyedaApi()
    # easyeda.com blocks the client's own User-Agent (same workaround as tools/import_easyeda.py)
    api.headers['User-Agent'] = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36'
    return api


def record(lcsc, api, refresh=False):
    """The EasyEDA catalogue record (dict) of an LCSC code, cached."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    path = os.path.join(CACHE_DIR, lcsc + '.json')
    if os.path.exists(path) and not refresh:
        return json.load(open(path))
    data = api.get_cad_data_of_component(lcsc_id=lcsc)
    if not data:
        raise RuntimeError('EasyEDA has no data for %s' % lcsc)
    json.dump(data, open(path, 'w'))
    return data


def easyeda_pads(data):
    """(footprint name, {pad number: [(x, y) mm]}) of a record's EasyEDA footprint."""
    from easyeda2kicad.easyeda.easyeda_importer import EasyedaFootprintImporter
    fp = EasyedaFootprintImporter(easyeda_cp_cad_data=data).get_footprint()
    pads = {}
    for pad in fp.pads:
        pads.setdefault(str(pad.number), []).append(((pad.center_x - fp.bbox.x) * EE_UNIT, (pad.center_y - fp.bbox.y) * EE_UNIT))
    return fp.info.name, pads


def catalogue(data):
    """(mpn, value text or None, part class) from a record."""
    para = data.get('dataStr', {}).get('head', {}).get('c_para', {})
    return (para.get('Manufacturer Part') or data.get('title') or '', para.get('Value'),
            para.get('JLCPCB Part Class') or '')


def _page(url):
    """(status, text) of a web page; (None, '') when unreachable."""
    import urllib.request
    import urllib.error
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36'})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, ''
    except (urllib.error.URLError, OSError):
        return None, ''


def jlc_availability(lcsc):
    """'InStock' / 'OutOfStock' from JLC's part page (schema.org offer), 'gone' on 404, None if unknown."""
    status, text = _page('https://jlcpcb.com/partdetail/%s' % lcsc)
    if status == 404:
        return 'gone'
    m = re.search(r'"availability":"https?://schema\.org/(\w+)"', text)
    return m.group(1) if m else None


def lcsc_stock(lcsc):
    """Live LCSC retail stock of a code: an int, 'gone' (404), or None when the page could not be read."""
    status, text = _page('https://www.lcsc.com/product-detail/%s.html' % lcsc)
    if status == 404:
        return 'gone'
    m = re.search(r'"inventoryLevel":(\d+)', text)
    return int(m.group(1)) if m else None


def value_problem(ref, sch_value, mpn, cat_value):
    """None when the catalogue entry is the part the schematic names, else a description."""
    want = parse_value(sch_value)
    if want is not None:
        have = parse_value(cat_value) if cat_value else None
        if have is None:
            return 'catalogue value %r unreadable' % (cat_value,)
        if abs(have - want) > 1e-3 * max(abs(want), 1e-12):
            return 'VALUE: catalogue says %s' % cat_value
        return None
    expected = MPN_OF.get(ref, sch_value)
    norm = lambda s: re.sub(r'[\s_\-]', '', s).upper()      # noqa: E731
    if not norm(mpn).startswith(norm(expected)):
        return 'PART: catalogue MPN %s, schematic %s' % (mpn, expected)
    return None


def kicad_pads(footprint_node):
    """{pad number: [(x, y)]} in footprint coordinates, from the board's footprint instance."""
    pads = {}
    for p in findall(footprint_node, 'pad'):
        if p[2] in ('smd', 'thru_hole'):
            at = find(p, 'at')
            pads.setdefault(str(p[1]), []).append((float(at[1]), float(at[2])))
    return pads


def _rot(pt, deg):
    t = math.radians(deg)
    x, y = pt
    return (x * math.cos(t) + y * math.sin(t), -x * math.sin(t) + y * math.cos(t))     # CCW on screen (y down)


def _centroid(pts):
    return (sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts))


def best_fit(ki, ee):
    """(offset, rms, origin): the CCW angle to add to the KiCad rotation so the KiCad pads land
    on the EasyEDA pads (= JLC's zero), how well they coincide, and where the EasyEDA origin
    (= the centre JLC wants on the CPL) sits in KiCad footprint-local mm.  Pads are paired by
    number where both footprints have the same count of that number (the usual case).  Numbers
    with different counts (KiCad splits a QFN's thermal pad into paste sub-pads; EasyEDA numbers
    a connector's shield tabs 2, 3, 4 where KiCad repeats "2") are left out when at least two
    pads pair by number, else paired by position."""
    numbered = {n: v for n, v in ki.items() if n in ee and len(ee[n]) == len(v)}
    if sum(len(v) for v in numbered.values()) >= 2:
        ki = numbered
        ee = {n: ee[n] for n in numbered}
    allk = [p for v in ki.values() for p in v]
    alle = [p for v in ee.values() for p in v]
    ck, ce = _centroid(allk), _centroid(alle)
    best = None
    for r in (0, 90, 180, 270):
        err = 0.0
        for num, kps in ki.items():
            targets = ee[num] if num in numbered else alle
            tps = [(x - ce[0], y - ce[1]) for x, y in targets]
            for kp in kps:
                x, y = _rot((kp[0] - ck[0], kp[1] - ck[1]), r)
                err += min((x - tx) ** 2 + (y - ty) ** 2 for tx, ty in tps)
        rms = math.sqrt(err / len(allk))
        if best is None or rms < best[1]:
            # the footprint is turned by r to reach JLC's zero: JLC = KiCad - r.  With that turn,
            # KiCad point k maps to R(k - ck) + ce; the EasyEDA origin (0, 0) is the k where that is 0.
            origin = _rot((-ce[0], -ce[1]), -r)
            best = ((-r) % 360, rms, (origin[0] + ck[0], origin[1] + ck[1]))
    return best


PLUGIN_DB = os.path.join(os.path.dirname(PCB_FILE), 'jlcpcb', 'project.db')


def _plugin_flags(c):
    """Expected (exclude_from_bom, exclude_from_pos) flags for a schematic component in jlcpcb/project.db."""
    lcsc = c.fields.get('LCSC', '').strip()
    no_bom = 1 if (c.dnp or c.exclude_from_bom) else 0
    no_pos = 1 if (no_bom or not lcsc) else 0
    return no_bom, no_pos


def plugin_db_problems(nl):
    """The KiCad JLCPCB-tools plugin (Bouni) keeps its own LCSC number and exclude flags per
    reference in jlcpcb/project.db and, with its 'LCSC number priority' setting off (the default),
    keeps that number when only the board's LCSC field changes.  Its BOM then orders the old part
    while the board shows the new one.  Report every reference where the two differ in LCSC number,
    value, footprint or BOM/POS exclude flags, and every row that is missing or left over."""
    if not os.path.exists(PLUGIN_DB):
        return []
    import sqlite3
    out = []
    with sqlite3.connect(PLUGIN_DB) as con:
        seen = set()
        for ref, value, fp, lcsc, ex_bom, ex_pos in con.execute(
                'select reference, value, footprint, lcsc, exclude_from_bom, exclude_from_pos from part_info'):
            seen.add(ref)
            if ref not in nl.components:
                out.append('%s: in the plugin db, not on the board' % ref)
                continue
            c = nl.components[ref]
            want = c.fields.get('LCSC', '').strip()
            want_bom, want_pos = _plugin_flags(c)
            if (lcsc or '') != want:
                out.append('%s: plugin db %s, board %s' % (ref, lcsc or '-', want or '-'))
            elif (value, fp) != (c.value, c.footprint.split(':')[-1]):
                out.append('%s: plugin db %s / %s, board %s / %s' % (ref, value, fp, c.value, c.footprint.split(':')[-1]))
            elif (int(ex_bom or 0), int(ex_pos or 0)) != (want_bom, want_pos):
                out.append('%s: plugin db exclude_bom/pos=%d/%d, board=%d/%d' % (
                    ref, int(ex_bom or 0), int(ex_pos or 0), want_bom, want_pos))
        for ref in sorted(set(nl.components) - seen):
            out.append('%s: on the board, not in the plugin db' % ref)
    return out


def sync_plugin_db(nl):
    """Make jlcpcb/project.db (the JLCPCB-tools plugin's own table) say what the board says: one row per
    component with its value, footprint, LCSC number and BOM/POS exclude flags (including DNP); rows of
    parts that no longer exist are removed."""
    import sqlite3
    if not os.path.exists(PLUGIN_DB):
        print('jlc_verify: no %s, nothing to sync' % PLUGIN_DB)
        return 0
    n_new = n_upd = n_del = 0
    with sqlite3.connect(PLUGIN_DB) as con:
        have = {r[0]: r for r in con.execute(
            'select reference, value, footprint, lcsc, exclude_from_bom, exclude_from_pos from part_info')}
        for ref in sorted(set(have) - set(nl.components)):
            con.execute('delete from part_info where reference = ?', (ref,))
            n_del += 1
        for ref, c in sorted(nl.components.items()):
            lcsc = c.fields.get('LCSC', '').strip()
            fp = c.footprint.split(':')[-1]
            no_bom, no_pos = _plugin_flags(c)
            if ref not in have:
                con.execute('insert into part_info (reference, value, footprint, lcsc, stock, exclude_from_bom, '
                            'exclude_from_pos) values (?, ?, ?, ?, ?, ?, ?)', (ref, c.value, fp, lcsc, '', no_bom, no_pos))
                n_new += 1
            elif (have[ref][1], have[ref][2], have[ref][3] or '', int(have[ref][4] or 0), int(have[ref][5] or 0)) != (
                    c.value, fp, lcsc, no_bom, no_pos):
                con.execute('update part_info set value = ?, footprint = ?, lcsc = ?, exclude_from_bom = ?, '
                            'exclude_from_pos = ? where reference = ?',
                            (c.value, fp, lcsc, no_bom, no_pos, ref))
                n_upd += 1
        con.commit()
    print('jlc_verify: %s: %d added, %d updated, %d removed' % (os.path.relpath(PLUGIN_DB), n_new, n_upd, n_del))
    return 0


def main(argv=None):
    args = argv if argv is not None else sys.argv[1:]
    refresh, check_stock = '--refresh' in args, '--no-stock' not in args
    nl = N.export()
    if '--sync-db' in args:
        return sync_plugin_db(nl)
    doc = parse(open(PCB_FILE).read())
    nodes = {}
    for fp in findall(doc, 'footprint'):
        for prop in findall(fp, 'property'):
            if prop[1] == 'Reference':
                nodes[prop[2]] = fp
    api = _api()
    groups = {}
    for ref, c in sorted(nl.components.items()):
        if c.dnp or c.exclude_from_bom:
            continue
        lcsc = c.fields.get('LCSC', '').strip()
        groups.setdefault((c.value, c.footprint, lcsc), []).append(ref)
    bad = 0
    print('%-16s %-14s %-44s %-10s %-26s %-18s %-5s %6s %6s %12s %s'
          % ('refs', 'value', 'KiCad footprint', 'LCSC', 'MPN', 'EasyEDA footprint', 'class', 'offset', 'rms', 'JLC/LCSC', ''))
    for (value, footprint, lcsc), refs in sorted(groups.items(), key=lambda kv: kv[1][0]):
        label = ','.join(refs) if len(refs) <= 2 else '%s,.. (%d)' % (refs[0], len(refs))
        if not lcsc:
            print('%-16s %-14s %-44s %-10s not assembled by JLC' % (label, value[:14], footprint[:44], '-'))
            continue
        try:
            data = record(lcsc, api, refresh)
            name, ee = easyeda_pads(data)
        except Exception as e:         # noqa: BLE001 - report and go on
            print('%-16s %-14s %-44s %-10s FETCH FAILED: %s' % (label, value[:14], footprint[:44], lcsc, e))
            bad += 1
            continue
        mpn, cat_value, part_class = catalogue(data)
        jlc, stock = (jlc_availability(lcsc), lcsc_stock(lcsc)) if check_stock else (None, None)
        ki = kicad_pads(nodes[refs[0]])
        if footprint in PAD_MAP:
            pm = PAD_MAP[footprint]
            ki = {pm.get(k, k): v for k, v in ki.items()}
        offset, rms, origin = best_fit(ki, ee)
        notes = []
        vp = value_problem(refs[0], value, mpn, cat_value)
        if vp:
            notes.append(vp)
        if rms > FIT_OK:
            notes.append('PACKAGE MISMATCH')
        try:
            expected = fab.jlc_rotation(footprint, 0, 'top')
        except KeyError:
            expected = None
            notes.append('not in fab.JLC_ROTATION')
        if expected is not None and rms <= FIT_OK and expected != offset:
            notes.append('fab.JLC_ROTATION says %g' % expected)
        have = fab.JLC_ORIGIN.get(footprint, (0.0, 0.0))
        if rms <= FIT_OK and math.hypot(origin[0] - have[0], origin[1] - have[1]) > ORIGIN_OK:
            notes.append('CENTRE: JLC origin at (%.2f, %.2f) in the KiCad footprint, fab.JLC_ORIGIN has (%g, %g)'
                         % (origin[0], origin[1], have[0], have[1]))
        if jlc == 'OutOfStock' or jlc == 'gone':
            notes.append('JLC OUT OF STOCK' if jlc == 'OutOfStock' else 'NOT IN JLC CATALOGUE (404)')
        elif jlc is None and stock in (0, 'gone'):
            notes.append('LCSC %s (JLC page unreadable)' % ('out of stock' if stock == 0 else '404'))
        bad += bool(notes)
        avail = {'InStock': 'yes', 'OutOfStock': 'NO', 'gone': '404', None: '?'}.get(jlc, jlc)
        print('%-16s %-14s %-44s %-10s %-26s %-18s %-5s %6d %6.3f %4s/%-7s %s'
              % (label, value[:14], footprint[:44], lcsc, mpn[:26], name[:18], part_class[:5].lower(), offset, rms,
                 avail, '?' if stock is None else stock, '  <-- ' + '; '.join(notes) if notes else ''))
    stale = plugin_db_problems(nl)
    if stale:
        bad += len(stale)
        print('jlc_verify: jlcpcb/project.db (JLCPCB-tools plugin) disagrees with the board on %d part(s).  '
              'Run jlc_verify.py --sync-db.  (Order from fab/ in any case: the plugin\'s own placement file '
              'has other rotations.):' % len(stale))
        for line in stale:
            print('   ' + line)
    print('jlc_verify: %s' % ('OK' if not bad else '%d problem(s)' % bad))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
