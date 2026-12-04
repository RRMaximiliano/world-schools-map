"""Luxembourg: MENJE public fundamental (primary) schools (type-only, partial coverage).

Downloads the official CC0 workbook `adr-ecoles-fondamentales-2021.xlsx` from `data.public.lu`
(Ministère de l'Éducation nationale, de l'Enfance et de la Jeunesse), listing all 168 public *écoles
fondamentales* (including Luxembourg's public European/international primary sections), together with the
official CC0 `Registre national des localités et des rues` (`caclr.zip`, `TR.DICACOLO.RUCP`) to map each
school's postal code (`CPO`) and locality (`VILLE`) deterministically to its commune.

Joined to geoBoundaries gbOpen LUX ADM2 (CC0 1.0, 102 communes; the two Sept 2023 commune mergers
`Bous`+`Waldbredimus` -> `bous waldbredimus` and `Grosbous`+`Wahl` -> `groussbus wal` are harmonised in
`_load_bounds`). Secondary schools (`adr-lycees-2021.xlsx`) mix public and private lycées without an
ownership column and are excluded; coverage is public primary schools only.
"""
from __future__ import annotations

import io
import json
import re
import unicodedata
import zipfile

import duckdb
import numpy as np
import openpyxl
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only

URL_XLSX = ("https://download.data.public.lu/resources/adresses-des-batiments-scolaires-2021/"
            "20230328-230233/adr-ecoles-fondamentales-2021.xlsx")
FILE_XLSX = "adr_ecoles_fondamentales_2021.xlsx"

URL_CACLR = ("https://download.data.public.lu/resources/registre-national-des-localites-et-des-rues/"
             "20261130-033003/caclr.zip")
FILE_CACLR = "caclr.zip"

URL_BOUNDS = ("https://www.geoboundaries.org/data/snapshots/"
              "1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc/"
              "gbOpen/LUX/ADM2/geoBoundaries-LUX-ADM2.geojson")
FILE_BOUNDS = "geoBoundaries-LUX-ADM2.geojson"

META = {
    "source": "lu_men",
    "kind": "type_only",
    "country_iso3": "LUX",
    "public_only": True,   # lists public schools only, or mostly (see DECISIONS.md)
    "name": "Adresses des bâtiments scolaires — Écoles fondamentales (type-only)",
    "publisher": "Ministère de l'Éducation nationale, de l'Enfance et de la Jeunesse (via data.public.lu); boundaries: geoBoundaries (CC0 1.0)",
    "url": "https://data.public.lu/fr/datasets/adresses-des-batiments-scolaires-2021/",
    "download_urls": [URL_XLSX, URL_CACLR, URL_BOUNDS],
    "licence": "CC0 1.0",
    "licence_url": "https://creativecommons.org/publicdomain/zero/1.0/",
    "reference_year": 2021,
    "coverage": "public primary schools only",
    "notes": ("Type-only register of all 168 public écoles fondamentales in Luxembourg from MENJE's CC0 dataset "
              "on data.public.lu, mapped via the official CC0 CACLR postcode/locality register to geoBoundaries "
              "LUX ADM2 communes (harmonising the 2023 Bous-Waldbredimus and Groussbus-Wal mergers). Secondary "
              "lycées are excluded because adr-lycees-2021.xlsx mixes public and private schools without a "
              "management-type column."),
}

MERGED_2023 = {
    "bous": "bous waldbredimus",
    "waldbredimus": "bous waldbredimus",
    "grosbous": "groussbus wal",
    "wahl": "groussbus wal",
}

COMMUNE_OVERRIDE = {
    "redange attert": "redange",
}


def _norm(s: str) -> str:
    x = unicodedata.normalize("NFKD", (s or "").lower())
    x = "".join(c for c in x if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", x).strip()


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(URL_XLSX, d / FILE_XLSX, refresh=refresh, note="Luxembourg MENJE public écoles fondamentales 2021 (CC0)")
    common.fetch(URL_CACLR, d / FILE_CACLR, refresh=refresh, note="Luxembourg CACLR national locality/postcode register (CC0)")
    common.fetch(URL_BOUNDS, d / FILE_BOUNDS, refresh=refresh, note="geoBoundaries gbOpen LUX ADM2 (CC0 1.0)")


def _load_bounds():
    d = raw_dir(META)
    gj = json.loads((d / FILE_BOUNDS).read_text(encoding="utf-8"))
    codes, geoms = [], []
    for f in gj["features"]:
        c = _norm(f["properties"]["shapeName"])
        c = MERGED_2023.get(c, c)
        codes.append(c)
        geoms.append(shapely.geometry.shape(f["geometry"]))
    return codes, geoms


def _load_caclr(path) -> tuple[dict[str, str], dict[str, str]]:
    cp_to_comm: dict[str, str] = {}
    loc_to_comm: dict[str, str] = {}
    with zipfile.ZipFile(path) as z:
        for line in z.read("TR.DICACOLO.RUCP").decode("latin-1").splitlines():
            if len(line) >= 200:
                comm = line[80:120].strip()
                loc = line[120:160].strip()
                cp = line[200:204].strip()
                if comm and cp:
                    cp_to_comm.setdefault(cp, comm)
                if comm and loc:
                    loc_to_comm.setdefault(_norm(loc), comm)
    return cp_to_comm, loc_to_comm


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    bound_codes = set(_load_bounds()[0])
    cp_to_comm, loc_to_comm = _load_caclr(d / FILE_CACLR)
    xw = load_crosswalk(src)
    mv = "École fondamentale publique (MENJE)"

    wb = openpyxl.load_workbook(d / FILE_XLSX, read_only=True)
    ws = wb.active
    raw_rows = list(ws.iter_rows(values_only=True))
    wb.close()

    rows = []
    seen: set[str] = set()
    for i, r in enumerate(raw_rows[1:], start=1):
        if len(r) < 4 or not r[1]:
            continue
        sid = str(int(r[0])) if isinstance(r[0], (int, float)) else str(i)
        name = re.sub(r"\s+", " ", str(r[1]).strip())
        if sid in seen:
            log.add(src, sid, "register_collapsed_to_site", name)
            continue
        cp = re.sub(r"[^0-9]", "", str(r[2] or ""))
        vil = str(r[3] or "").strip()
        comm = cp_to_comm.get(cp) or loc_to_comm.get(_norm(vil))
        ac = _norm(comm) if comm else ""
        ac = COMMUNE_OVERRIDE.get(ac, ac)
        if ac not in bound_codes:
            log.add(src, sid, "register_unknown_municipality", f"cp={cp}, vil={vil} -> {comm} ({ac}); {name}")
            continue
        seen.add(sid)
        rows.append((src, sid, META["country_iso3"], ac, name, "primary",
                     mv, xw[mv]["mgmt_type"], META["reference_year"], xw[mv]["group"]))

    rows.sort(key=lambda r: int(r[1]) if r[1].isdigit() else 0)

    con = duckdb.connect()
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR,
        name VARCHAR, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR)""")
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    stats = write_type_only(con, "reg", META, log)
    con.close()
    return stats


_TREE: tuple | None = None


def _tree():
    global _TREE
    if _TREE is None:
        codes, geoms = _load_bounds()
        _TREE = (np.array(codes, dtype=object), geoms, shapely.STRtree(geoms))
    return _TREE


def admin_codes(lat, lon) -> list:
    codes, _, tree = _tree()
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    out: list = [None] * len(lat)
    pts = shapely.points(lon, lat)
    pi, gi = tree.query(pts, predicate="intersects")
    for p, g in sorted(zip(pi.tolist(), codes[gi].tolist())):
        if out[p] is None:
            out[p] = g
    return out


GENERIC = frozenset("""ecole fondamentale schoul grondschoul zentralschoul primaire campus scolaire
    centre batiment gemeng de du de la des d et a en vu vum am zu""".split())


def normalize(name) -> str:
    s = _norm(name)
    toks = s.split()
    return " ".join(t for t in toks if t not in GENERIC and not (len(t) == 1 and t.isalpha()))


def normalize_loose(name: str) -> str:
    toks = normalize(name).split()
    nums = [t for t in toks if t.isdigit()]
    words = [t for t in toks if not t.isdigit()]
    if not words or len(words[-1]) < 4:
        return ""
    return words[-1] + ("|" + nums[-1] if nums else "")
