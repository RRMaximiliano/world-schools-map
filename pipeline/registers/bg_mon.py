"""Bulgaria: Ministry of Education and Science (MON) Register of Institutions (ri.mon.bg, type-only).

Downloads Bulgaria's official active Register of Institutions in Preschool and School Education from the public
JSON API behind `https://ri.mon.bg/public/` in 3 POST requests (`public-register`, `municipality`,
`financialSchoolTypesNoLimit`). The register provides each institution's unique code (`instid`), name,
municipality (`municipality`), institution category (`instType`), detailed school type (`detailedSchoolType`),
operational status (`transformType`) and legal ownership type (`financialSchoolType`, ZPUO Art. 35-36), but no
coordinates, so this module is `kind = "type_only"`.

Municipal boundaries: geoBoundaries gbOpen BGR ADM2 (265 municipalities, Public Domain). Four transliteration/split
differences in geoBoundaries (`Strumyarni`, `Ruzhinsi`, `Georgi Bamyanovo`, and `Sarnitsa` merged into `Velingrad`)
are mapped explicitly. Two Bulgarian schools abroad (`municipality = 265`, "други") are dropped.

Scope. Kept `instType`: `1` (Училище / school) and `4` (Център за специална образователна подкрепа / special
education centre). Dropped (`register_out_of_scope`): `2` (kindergartens), `3` (personal-development hobby centres),
`5` (specialised support units), `detailedSchoolType = 141` (7 prison schools), and schools abroad. Institutions
with `transformType = 4` (not conducting teaching in the current year) are dropped as `register_inactive`.
"""
from __future__ import annotations

import json
import re
import time
import unicodedata

import duckdb
import numpy as np
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only

SNAPSHOT = "2026-12-03"
URL_REG = "https://ri-api.mon.bg/data/get/public-register"
URL_MUNI = "https://ri-api.mon.bg/data/get/municipality"
URL_FTYPE = "https://ri-api.mon.bg/data/get/financialSchoolTypesNoLimit"
URL_BOUNDS = ("https://www.geoboundaries.org/data/snapshots/"
              "1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc/"
              "gbOpen/BGR/ADM2/geoBoundaries-BGR-ADM2.geojson")
FILE_REG = f"mon_public_register_{SNAPSHOT}.json"
FILE_MUNI = f"mon_municipality_{SNAPSHOT}.json"
FILE_FTYPE = f"mon_financial_types_{SNAPSHOT}.json"
FILE_BOUNDS = "geoBoundaries-BGR-ADM2.geojson"

META = {
    "source": "bg_mon",
    "kind": "type_only",
    "country_iso3": "BGR",
    "name": "Register of Institutions in Preschool and School Education (ri.mon.bg, type-only)",
    "publisher": "Ministry of Education and Science (МОН), Bulgaria; boundaries: geoBoundaries (Public Domain)",
    "url": "https://ri.mon.bg/public/",
    "download_urls": [URL_REG, URL_MUNI, URL_FTYPE, URL_BOUNDS],
    "licence": "Not stated (official ministry public register); boundaries: Public Domain",
    "licence_url": None,
    "reference_year": 2026,
    "notes": ("Type-only register of all active primary, secondary, vocational and special-education schools in "
              "Bulgaria joined to geoBoundaries BGR ADM2 (265 municipalities). Undocumented endpoint: POST "
              "https://ri-api.mon.bg/data/get/public-register with body {\"isRIActive\": 1}, plus POST "
              "/data/get/municipality and /data/get/financialSchoolTypesNoLimit (the public JSON backend of "
              "ri.mon.bg; no login; 3 requests). Kindergartens, personal-development hobby centres, prison schools "
              "and schools abroad are dropped."),
}

BG_CYR = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh", "з": "z", "и": "i", "й": "y",
    "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sht", "ъ": "a", "ь": "y", "ю": "yu", "я": "ya",
}

MUNI_OVERRIDE = {
    "strumyani": "strumyarni",
    "ruzhintsi": "ruzhinsi",
    "georgi damyanovo": "georgi bamyanovo",
    "sarnitsa": "velingrad",   # Sarnitsa split from Velingrad in 2015; inside Velingrad in BGR-ADM2
}

LEVEL_BY_DETAIL = {
    121: "primary",    # начално (1-4)
    122: "primary",    # основно (1-7)
    123: "multiple",   # обединено (1-10)
    124: "multiple",   # средно (1-12)
    181: "multiple",   # международен договор
    125: "secondary",  # профилирана гимназия
    126: "secondary",  # професионална гимназия
    111: "secondary",  # духовно
    112: "secondary",  # по изкуствата
    113: "secondary",  # по културата
    114: "secondary",  # спортно
}


def _norm_bg(s: str) -> str:
    x = "".join(BG_CYR.get(c, c) for c in (s or "").lower())
    x = unicodedata.normalize("NFKD", x)
    x = "".join(c for c in x if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", x).strip()


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    hdr = {"Content-Type": "application/json"}
    common.fetch(URL_REG, d / FILE_REG, refresh=refresh, method="POST",
                 data=json.dumps({"isRIActive": 1}), headers=hdr,
                 note=f"MON Bulgaria ri-api public-register ({SNAPSHOT})")
    time.sleep(0.3)
    common.fetch(URL_MUNI, d / FILE_MUNI, refresh=refresh, method="POST",
                 data="{}", headers=hdr, note=f"MON Bulgaria ri-api municipality lookup ({SNAPSHOT})")
    time.sleep(0.3)
    common.fetch(URL_FTYPE, d / FILE_FTYPE, refresh=refresh, method="POST",
                 data="{}", headers=hdr, note=f"MON Bulgaria ri-api financialSchoolTypes ({SNAPSHOT})")
    common.fetch(URL_BOUNDS, d / FILE_BOUNDS, refresh=refresh, note="geoBoundaries gbOpen BGR ADM2 (Public Domain)")


def _load_bounds():
    d = raw_dir(META)
    gj = json.loads((d / FILE_BOUNDS).read_text(encoding="utf-8"))
    codes, geoms = [], []
    for f in gj["features"]:
        codes.append(_norm_bg(f["properties"]["shapeName"]))
        geoms.append(shapely.geometry.shape(f["geometry"]))
    return codes, geoms


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    bound_codes = set(_load_bounds()[0])

    munis = {int(x["code"]): x["label"] for x in json.loads((d / FILE_MUNI).read_text(encoding="utf-8"))["data"]}
    ftypes = {int(x["code"]): x["label"] for x in json.loads((d / FILE_FTYPE).read_text(encoding="utf-8"))["data"]}
    insts = json.loads((d / FILE_REG).read_text(encoding="utf-8"))["data"]["publicInstitutions"]

    xw = load_crosswalk(src)
    unmapped: dict[str, int] = {}
    rows = []
    for r in sorted(insts, key=lambda x: int(x.get("instid") or 0)):
        sid = str(r.get("instid") or "").strip()
        name = (r.get("name") or "").strip()
        itype = r.get("instType")
        dtype = r.get("detailedSchoolType")
        ftype = r.get("financialSchoolType")
        ttype = r.get("transformType")
        mcode = r.get("municipality")

        if itype not in (1, 4):
            log.add(src, sid, "register_out_of_scope", f"instType={itype}; {name}")
            continue
        if dtype == 141:
            log.add(src, sid, "register_out_of_scope", f"prison school (detailedSchoolType=141); {name}")
            continue
        if ttype == 4:
            log.add(src, sid, "register_inactive", f"transformType=4 (not operating this year); {name}")
            continue
        if mcode == 265:
            log.add(src, sid, "register_out_of_scope", f"school abroad (municipality=265); {name}")
            continue

        mlabel = munis.get(mcode, "")
        ac = _norm_bg(mlabel)
        ac = MUNI_OVERRIDE.get(ac, ac)
        if ac not in bound_codes:
            log.add(src, sid, "register_unknown_municipality", f"{mcode}:{mlabel} -> {ac}")
            continue

        lvl = LEVEL_BY_DETAIL.get(dtype, "unknown")
        flabel = ftypes.get(ftype, "")
        mgmt_raw = f"{ftype}|{flabel}" if ftype is not None else ""
        if mgmt_raw not in xw:
            unmapped[mgmt_raw or "(missing)"] = unmapped.get(mgmt_raw or "(missing)", 0) + 1
            mt, grp = "unknown", "unknown"
        else:
            mt, grp = xw[mgmt_raw]["mgmt_type"], xw[mgmt_raw]["group"]
        rows.append((src, sid, META["country_iso3"], ac, name, lvl, mgmt_raw, mt, META["reference_year"], grp))

    for val, n in sorted(unmapped.items()):
        log.add(src, val, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")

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


GENERIC = frozenset("""ou su nu pg pmg eg sou pgss pgm pge pgt pgik pgo pgi chastno osnovno sredno nachalno
    obedineno uchilishte gimnaziya profesionalna profilirana ezikova matematicheska prirodomatematicheska
    sportno natsionalna darzhavna obshtinska tsentar spetsialna obrazovatelna podkrepa po za na i v s sv
    sveti sveta d r dr""".split())


def normalize(name) -> str:
    s = _norm_bg(name)
    toks = s.split()
    return " ".join(t for t in toks if t not in GENERIC and not (len(t) == 1 and t.isalpha()))


def normalize_loose(name: str) -> str:
    toks = normalize(name).split()
    nums = [t for t in toks if t.isdigit()]
    words = [t for t in toks if not t.isdigit()]
    if not words or len(words[-1]) < 4:
        return ""
    return words[-1] + ("|" + nums[-1] if nums else "")
