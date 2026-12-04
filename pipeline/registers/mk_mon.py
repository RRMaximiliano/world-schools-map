"""North Macedonia: Ministry of Education and Science public primary school register (type-only).

Downloads the official CC0 register `Регистар на основни училишта во Република Северна Македонија` from
`data.gov.mk`, listing all 363 municipal and state public primary schools across North Macedonia's 80
municipalities (општини). Extracurricular afternoon music schools (`ОМУ`, `ООМУ`, `ООМБУ`, `ДМУ`,
`Државно основно музичко училиште`, n=12) are dropped as out of scope; special public primary schools
(`ПОУ`, `Завод`) and the full-time state music & ballet school (`ДМБУЦ`) are kept.

Joined to geoBoundaries gbOpen MKD ADM2 (CC BY 4.0, 84 polygons; the four rural municipalities `Drugovo`,
`Oslomej`, `Vraneshtitsa`, and `Zajas` merged into `Kichevo` in 2013 are mapped to `kichevo`).
Coverage is partial: public primary schools only (excludes secondary schools and private primary schools).
"""
from __future__ import annotations

import json
import re
import unicodedata

import duckdb
import numpy as np
import openpyxl
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only

URL_XLSX = ("https://data.gov.mk/dataset/80fb9a17-a563-4c76-84a0-d714011b4a88/"
            "resource/ce59f7e6-8534-4468-86be-6a28a29061fa/download/-1.xlsx")
FILE_XLSX = "mk_mon_primary_schools.xlsx"
URL_BOUNDS = ("https://www.geoboundaries.org/data/snapshots/"
              "1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc/"
              "gbOpen/MKD/ADM2/geoBoundaries-MKD-ADM2.geojson")
FILE_BOUNDS = "geoBoundaries-MKD-ADM2.geojson"

META = {
    "source": "mk_mon",
    "kind": "type_only",
    "country_iso3": "MKD",
    "public_only": True,   # lists public schools only, or mostly (see DECISIONS.md)
    "name": "Регистар на основни училишта во Република Северна Македонија (type-only)",
    "publisher": "Министерство за образование и наука (via data.gov.mk); boundaries: geoBoundaries (CC BY 4.0)",
    "url": "https://data.gov.mk/dataset/80fb9a17-a563-4c76-84a0-d714011b4a88",
    "download_urls": [URL_XLSX, URL_BOUNDS],
    "licence": "CC0 1.0; boundaries: CC BY 4.0",
    "licence_url": "https://creativecommons.org/publicdomain/zero/1.0/",
    "reference_year": 2024,
    "coverage": "public primary schools only",
    "notes": ("Type-only register of municipal and state public primary schools in North Macedonia from the "
              "Ministry of Education and Science CC0 register on data.gov.mk, joined to geoBoundaries MKD ADM2 "
              "municipalities (with 2013 Kichevo merger polygons mapped to kichevo). Extracurricular music "
              "schools are dropped."),
}

MK_CYR = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ѓ": "gj", "е": "e", "ж": "zh", "з": "z", "ѕ": "dz",
    "и": "i", "ј": "j", "к": "k", "л": "l", "љ": "lj", "м": "m", "н": "n", "њ": "nj", "о": "o", "п": "p",
    "р": "r", "с": "s", "т": "t", "ќ": "kj", "у": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "џ": "dzh",
    "ш": "sh",
}

KICHEVO_MERGED = {"drugovo", "oslomej", "vraneshtitsa", "zajas"}

MUNI_OVERRIDE = {
    "bosilevo": "bosilovo",
    "debrtsa": "debartsa",
    "gjorche petrov": "gjorche petrov",
    "mavrovo i rostushe": "mavrovo and rostusha",
    "tsentar": "centar",
    "tsentar zhupa": "centar zhupa",
    "cheshinovo obleshevo": "cheshinovo obleshevo",
    "chucher sandevo": "chucher sandevo",
}

MUSIC_RE = re.compile(r"^(?:оому|оомбу|ому|дму|државно основно музичко)\b", re.I)


def _norm_mk(s: str) -> str:
    # Fix Latin homoglyphs (K, a, M, O, o) occasionally typed inside Cyrillic opstina names
    x = "".join(MK_CYR.get(c, c) for c in (s or "").lower())
    x = unicodedata.normalize("NFKD", x)
    x = "".join(c for c in x if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", x).strip()


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(URL_XLSX, d / FILE_XLSX, refresh=refresh, note="North Macedonia MON public primary schools XLSX (CC0)")
    common.fetch(URL_BOUNDS, d / FILE_BOUNDS, refresh=refresh, note="geoBoundaries gbOpen MKD ADM2 (CC BY 4.0)")


def _load_bounds():
    d = raw_dir(META)
    gj = json.loads((d / FILE_BOUNDS).read_text(encoding="utf-8"))
    codes, geoms = [], []
    for f in gj["features"]:
        c = _norm_mk(f["properties"]["shapeName"])
        if c in KICHEVO_MERGED:
            c = "kichevo"
        codes.append(c)
        geoms.append(shapely.geometry.shape(f["geometry"]))
    return codes, geoms


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    bound_codes = set(_load_bounds()[0])
    xw = load_crosswalk(src)
    mv = "Public primary school (MON)"

    wb = openpyxl.load_workbook(d / FILE_XLSX, read_only=True)
    ws = wb.active
    raw_rows = list(ws.iter_rows(values_only=True))
    wb.close()

    rows = []
    for i, r in enumerate(raw_rows[1:], start=1):
        if len(r) < 3 or not r[2]:
            continue
        sid = str(int(r[0])) if isinstance(r[0], (int, float)) else str(i)
        opstina = str(r[1] or "").strip()
        name = re.sub(r"\s+", " ", str(r[2]).strip())
        if MUSIC_RE.match(name.lower()):
            log.add(src, sid, "register_out_of_scope", f"music school: {name}")
            continue
        ac = _norm_mk(opstina)
        ac = MUNI_OVERRIDE.get(ac, ac)
        if ac not in bound_codes:
            log.add(src, sid, "register_unknown_municipality", f"{opstina} -> {ac}; {name}")
            continue
        rows.append((src, sid, META["country_iso3"], ac, name, "primary",
                     mv, xw[mv]["mgmt_type"], META["reference_year"], xw[mv]["group"]))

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


GENERIC = frozenset("""oou pou ou osnovno uchilishte uciliste opstinsko opshtinsko drzhavno zavod
    s selo gr ul br na za i vo so sv sveti sv. d-r dr""".split())


def normalize(name) -> str:
    s = _norm_mk(name)
    toks = s.split()
    return " ".join(t for t in toks if t not in GENERIC and not (len(t) == 1 and t.isalpha()))


def normalize_loose(name: str) -> str:
    toks = normalize(name).split()
    nums = [t for t in toks if t.isdigit()]
    words = [t for t in toks if not t.isdigit()]
    if not words or len(words[-1]) < 4:
        return ""
    return words[-1] + ("|" + nums[-1] if nums else "")
