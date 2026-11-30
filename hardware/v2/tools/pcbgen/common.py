"""Shared paths, formatting and process helpers for the PCB generator."""
import os
import subprocess
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.abspath(os.path.join(HERE, '..', '..'))
TOOLS_DIR = os.path.join(PROJECT_DIR, 'tools')
ROUTES_DIR = os.path.join(HERE, 'routes')
BIN_DIR = os.path.join(HERE, 'bin')
DOCS_DIR = os.path.join(PROJECT_DIR, 'docs')
FAB_DIR = os.path.join(PROJECT_DIR, 'fab')

PCB_FILE = os.path.join(PROJECT_DIR, 'oroc_v2.kicad_pcb')
PRO_FILE = os.path.join(PROJECT_DIR, 'oroc_v2.kicad_pro')
DRU_FILE = os.path.join(PROJECT_DIR, 'oroc_v2.kicad_dru')
ROOT_SCH = os.path.join(PROJECT_DIR, 'oroc_v2.kicad_sch')
LOCKED_FILE = os.path.join(ROUTES_DIR, 'locked.kicad_tracks')
AUTO_SES = os.path.join(ROUTES_DIR, 'auto.ses')

sys.path.insert(0, os.path.join(TOOLS_DIR, 'schgen'))
sys.path.insert(0, HERE)

from sexp import Sym, S, parse, dump, find, findall  # noqa: E402,F401

KICAD_CLI = os.environ.get('KICAD_CLI', 'kicad-cli')
NS = uuid.UUID('0d3c52ce-a4cc-4761-a06d-da36ce3ff302')


def uid(*parts):
    """Deterministic uuid for an item identified by the given parts."""
    return str(uuid.uuid5(NS, '/'.join(str(p) for p in parts)))


def n6(v):
    """Number atom with up to 6 decimals, the way KiCad prints it."""
    v = round(float(v), 6)
    if v == int(v):
        return Sym(str(int(v)))
    return Sym(('%.6f' % v).rstrip('0').rstrip('.'))


def kicad_cli(*args, cwd=PROJECT_DIR, check=True, capture=True, env=None):
    cmd = [KICAD_CLI, *args]
    r = subprocess.run(cmd, cwd=cwd, text=True, env=env,
                       stdout=subprocess.PIPE if capture else None,
                       stderr=subprocess.STDOUT if capture else None)
    if check and r.returncode != 0:
        raise RuntimeError('%s failed (%d):\n%s' % (' '.join(cmd), r.returncode, r.stdout))
    return r


def ensure_dir(path):
    os.makedirs(path, exist_ok=True)
    return path
