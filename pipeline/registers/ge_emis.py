"""Georgia: EMIS Schools Portal (skolebi.emis.ge) school directory (type-only).

Downloads all 2,295 authorised public and private general-education schools in Georgia from the public JSON API
behind `https://skolebi.emis.ge/` (LEPL Education Management Information System, Ministry of Education, Science
and Youth) in 5 paginated requests (`page=1..5&size=500`). Each record supplies the school's ID, Georgian name
(`schoolName`), region (`regionName`), municipality/district (`districtName`) and `schoolType` (`PUBLIC` or
`PRIVATE`), but no coordinates (the portal's separate ArcGIS map server `arcgis.emis.ge` times out from abroad),
so this module is `kind = "type_only"`.

Municipal boundaries: geoBoundaries gbOpen GEO ADM2 (68 municipalities, Public Domain). Tbilisi's 5 urban
districts map to `tbilisi`; self-governing cities Batumi, Rustavi, Kutaisi and Poti map to their containing ADM2
polygons (`khelvachauri`, `gardabani`, `terjola`, `lanchkhuti`); 5 Georgian-to-Latin transliteration variants are
mapped explicitly. Fifteen Abkhazia government-in-exile schools (`districtName = აფხაზეთი`, operating in relocated
buildings outside Abkhazia) have no specific municipality in the API and are dropped (`register_unknown_municipality`).

Name normalisation transliterates Georgian Mkhedruli script to Latin and drops generic school terms (`სსიპ`,
`საჯარო`, `კერძო`, `სკოლა`, `მუნიციპალიტეტის`, `სოფელ`, `ქალაქ`) so both Georgian and Latin OpenStreetMap
names match cleanly.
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
PAGES = 5
API_BASE = "https://skolebi.emis.ge/back/school/search?size=500&page="
URL_BOUNDS = ("https://www.geoboundaries.org/data/snapshots/"
              "1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc/"
              "gbOpen/GEO/ADM2/geoBoundaries-GEO-ADM2.geojson")
FILE_BOUNDS = "geoBoundaries-GEO-ADM2.geojson"

META = {
    "source": "ge_emis",
    "kind": "type_only",
    "country_iso3": "GEO",
    "name": "EMIS Georgian Schools Portal (skolebi.emis.ge, type-only)",
    "publisher": "LEPL Education Management Information System (EMIS), Georgia; boundaries: geoBoundaries (Public Domain)",
    "url": "https://skolebi.emis.ge/",
    "download_urls": [*(f"{API_BASE}{p}" for p in range(1, PAGES + 1)), URL_BOUNDS],
    "licence": "Not stated (official ministry public portal); boundaries: Public Domain",
    "licence_url": None,
    "reference_year": 2026,
    "notes": ("Type-only register of all authorised public and private general-education schools in Georgia joined "
              "to geoBoundaries GEO ADM2 (68 municipalities). Undocumented endpoint: GET "
              "https://skolebi.emis.ge/back/school/search?size=500&page=<1..5> (the public JSON backend of "
              "skolebi.emis.ge; no login; 5 requests, 0.3 s apart). Private schools are coded private_unspecified "
              "(receive state per-pupil vouchers plus tuition fees; funding share not in register)."),
}

GEO_LAT = {
    "ა": "a", "ბ": "b", "გ": "g", "დ": "d", "ე": "e", "ვ": "v", "ზ": "z", "თ": "t", "ი": "i", "კ": "k",
    "ლ": "l", "მ": "m", "ნ": "n", "ო": "o", "პ": "p", "ჟ": "zh", "რ": "r", "ს": "s", "ტ": "t", "უ": "u",
    "ფ": "p", "ქ": "k", "ღ": "gh", "ყ": "q", "შ": "sh", "ჩ": "ch", "ც": "ts", "ძ": "dz", "წ": "ts", "ჭ": "ch",
    "ხ": "kh", "ჯ": "j", "ჰ": "h",
}

DIST_OVERRIDE = {
    "gldani nadzaladevi": "tbilisi",
    "didube chughureti": "tbilisi",
    "vake saburtalo": "tbilisi",
    "isani samgori": "tbilisi",
    "dzveli tbilisi": "tbilisi",
    "batumi": "khelvachauri",
    "rustavi": "gardabani",
    "kutaisi": "terjola",
    "poti": "lanchkhuti",
    "dedoplistsqaro": "dedoplis tskaro",
    "tetri tsqaro": "tetri sqaro",
    "tqibuli": "tkibuli",
    "qazbegi": "kazbegi",
    "chkhorotsqu": "chkhorotsku",
}


def _norm_geo(s: str) -> str:
    x = "".join(GEO_LAT.get(c, c) for c in (s or "").lower())
    x = unicodedata.normalize("NFKD", x)
    x = "".join(c for c in x if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", x).strip()


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for pg in range(1, PAGES + 1):
        p = d / f"emis_schools_{SNAPSHOT}_p{pg}.json"
        existed = p.exists()
        common.fetch(f"{API_BASE}{pg}", p, refresh=refresh, note=f"EMIS Georgia skolebi page {pg} ({SNAPSHOT})")
        if not existed or refresh:
            time.sleep(0.3)
    common.fetch(URL_BOUNDS, d / FILE_BOUNDS, refresh=refresh, note="geoBoundaries gbOpen GEO ADM2 (Public Domain)")


def _load_bounds():
    d = raw_dir(META)
    gj = json.loads((d / FILE_BOUNDS).read_text(encoding="utf-8"))
    codes, geoms = [], []
    for f in gj["features"]:
        codes.append(_norm_geo(f["properties"]["shapeName"]))
        geoms.append(shapely.geometry.shape(f["geometry"]))
    return codes, geoms


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    bound_codes = set(_load_bounds()[0])

    by_id: dict[str, dict] = {}
    for pg in range(1, PAGES + 1):
        data = json.loads((d / f"emis_schools_{SNAPSHOT}_p{pg}.json").read_text(encoding="utf-8")).get("result", [])
        for r in data:
            sid = str(r.get("id") or "").strip()
            if sid and sid not in by_id:
                by_id[sid] = r

    xw = load_crosswalk(src)
    unmapped: dict[str, int] = {}
    rows = []
    for sid in sorted(by_id, key=lambda x: int(x) if x.isdigit() else 0):
        r = by_id[sid]
        name = (r.get("schoolName") or "").strip()
        dist = (r.get("districtName") or "").strip()
        stype = (r.get("schoolType") or "").strip().upper()
        ac = _norm_geo(dist)
        ac = DIST_OVERRIDE.get(ac, ac)
        if ac not in bound_codes:
            log.add(src, sid, "register_unknown_municipality", f"{dist} -> {ac}; {name}")
            continue
        if stype not in xw:
            unmapped[stype or "(missing)"] = unmapped.get(stype or "(missing)", 0) + 1
            mt, grp = "unknown", "unknown"
        else:
            mt, grp = xw[stype]["mgmt_type"], xw[stype]["group"]
        rows.append((src, sid, META["country_iso3"], ac, name, "multiple", stype, mt, META["reference_year"], grp))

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


GENERIC = frozenset("""ssip shps a a ip sajaro kerdzo skola gimnazia litseumi qalaq sopel daba
    munitsipalitetis sakhelobis public private school gymnasium lyceum no n da""".split())


def normalize(name) -> str:
    s = _norm_geo(name)
    toks = s.split()
    return " ".join(t for t in toks if t not in GENERIC and not (len(t) == 1 and t.isalpha()))


def normalize_loose(name: str) -> str:
    toks = normalize(name).split()
    nums = [t for t in toks if t.isdigit()]
    words = [t for t in toks if not t.isdigit()]
    if not words or len(words[-1]) < 4:
        return ""
    return words[-1] + ("|" + nums[-1] if nums else "")
