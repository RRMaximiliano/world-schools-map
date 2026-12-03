"""Sweden: Skolverket Skolenhetsregistret via Planned Educations API v4 (type-only register).

Downloads all active school units from Skolverket's official open Planned Educations v4 API (66 pages of 100 units)
and Sweden's 290 municipal boundaries from Statistics Sweden (SCB Digitala gränser, SWEREF 99 TM / EPSG:3006,
CC0 1.0). The bulk list endpoint supplies each unit's 4-digit SCB `geographicalAreaCode` (kommunkod), school forms
(`typeOfSchooling`), organizer type (`principalOrganizerType`) and orientation (`schoolOrientation`), but not
coordinates (coordinates sit only on 6,573 individual per-unit endpoints), so this module is `kind = "type_only"`.

Scope. Kept school forms: `gr` (grundskola), `gran` (anpassad grundskola), `sam` (sameskola), `sp` (specialskola),
`gy` (gymnasieskola), `gyan` (anpassad gymnasieskola). Dropped as `register_out_of_scope`: Swedish schools abroad
(`abroadSchool = true`), pre-primary-only units (`fsk` only), and adult-only units (`vuxgr`, `vuxgran`, `vuxgy`,
`sfi`).
Management. `Fristående` (voucher-funded independent schools) -> `private_government_dependent` (group `religious`
when `schoolOrientation == 'KONFESSIONELL'`, `private` otherwise); `Kommunal`, `Kommunalförbund`, `Region`,
`Specialskola`, `Sameskolan` -> `public`.
"""
from __future__ import annotations

import json
import math
import re
import time
import unicodedata
import zipfile

import duckdb
import numpy as np
import pyogrio
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only

PAGES = 66
API_BASE = "https://api.skolverket.se/planned-educations/v4/school-units?size=100&page="
API_HDRS = {"Accept": "application/vnd.skolverket.plannededucations.api.v4.hal+json"}
URL_BOUNDS = "https://www.scb.se/contentassets/3443fea3fa6640f7a57ea15d9a372d33/shape_svenska_260225.zip"
BOUNDS_ZIP = "shape_svenska_260225.zip"
KOMMUN_ZIP = "Kommun_Sweref99TM.zip"
KOMMUN_SHP = "Kommun_Sweref99TM.shp"

META = {
    "source": "se_skolverket",
    "kind": "type_only",
    "country_iso3": "SWE",
    "name": "Skolverket Skolenhetsregistret (Planned Educations API v4) + SCB municipal boundaries",
    "publisher": "Statens skolverk; municipal boundaries from Statistiska centralbyrån (SCB)",
    "url": "https://www.skolverket.se/skolutveckling/anordna-och-administrera-utbildning/administrera-utbildning/skolenhetsregistret",
    "download_urls": [URL_BOUNDS, *(f"{API_BASE}{p}" for p in range(PAGES))],
    "licence": "Skolverket open data (free reuse with attribution); SCB Digitala gränser: CC0 1.0",
    "licence_url": "https://creativecommons.org/publicdomain/zero/1.0/",
    "reference_year": 2026,
    "notes": ("Type-only register of all active primary, secondary and special school units in Sweden from Skolverket "
              "Planned Educations v4 (list endpoint lacks coordinates; individual coordinates sit on 6,573 per-unit "
              "URLs). Matches OpenStreetMap schools by SCB 4-digit municipality code and normalised name. Fristående "
              "(voucher-funded) schools are mapped to private_government_dependent (religious when schoolOrientation "
              "is KONFESSIONELL)."),
}

PRIMARY_FORMS = {"gr", "gran", "sam", "sp"}
SECONDARY_FORMS = {"gy", "gyan"}
KEEP_FORMS = PRIMARY_FORMS | SECONDARY_FORMS


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(URL_BOUNDS, d / BOUNDS_ZIP, refresh=refresh,
                 note="SCB Digitala gränser 2026-02-25 (municipal boundaries, SWEREF 99 TM, CC0)")
    for page in range(PAGES):
        p = d / f"units_p{page:02d}.json"
        existed = p.exists()
        common.fetch(f"{API_BASE}{page}", p, refresh=refresh, headers=API_HDRS,
                     note=f"Skolverket planned-educations v4 school-units page {page}")
        if not existed or refresh:
            time.sleep(0.05)


def _level_and_keep(forms: list[dict]) -> tuple[bool, str]:
    codes = {f.get("code") for f in forms if f.get("code")}
    if not (codes & KEEP_FORMS):
        return False, ""
    has_p = has_s = False
    for f in forms:
        c = f.get("code")
        if c in SECONDARY_FORMS:
            has_s = True
        elif c in PRIMARY_FORMS:
            yrs = [int(y) for y in (f.get("schoolYears") or []) if str(y).isdigit()]
            if yrs:
                if any(y <= 6 for y in yrs):
                    has_p = True
                if any(y >= 7 for y in yrs):
                    has_s = True
            else:
                has_p = True
    lvl = "multiple" if (has_p and has_s) else "primary" if has_p else "secondary" if has_s else "unknown"
    return True, lvl


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    bounds = set(_read_bounds(geometry=False)[0])
    rows = []
    seen = set()
    for page in range(PAGES):
        body = json.loads((d / f"units_p{page:02d}.json").read_text(encoding="utf-8"))
        body = body.get("body", body)
        for u in body.get("_embedded", {}).get("listedSchoolUnits", []):
            code = str(u.get("code") or "").strip()
            if not code or code in seen:
                continue
            seen.add(code)
            if u.get("abroadSchool"):
                log.add(src, code, "register_out_of_scope", "Swedish school abroad (abroadSchool=true)")
                continue
            forms = u.get("typeOfSchooling") or []
            keep, lvl = _level_and_keep(forms)
            if not keep:
                fc = "+".join(sorted({f.get("code") or "?" for f in forms})) or "no forms"
                log.add(src, code, "register_out_of_scope", f"typeOfSchooling={fc}")
                continue
            muni = str(u.get("geographicalAreaCode") or "").strip().zfill(4) if u.get("geographicalAreaCode") else None
            if muni and muni not in bounds:
                log.add(src, code, "register_municipality_not_in_boundaries_flag", f"{muni}; kept")
            org = (u.get("principalOrganizerType") or "").strip()
            orient = (u.get("schoolOrientation") or "").strip()
            mgmt_raw = f"{org}|KONFESSIONELL" if org == "Fristående" and orient == "KONFESSIONELL" else (org or "(missing)")
            name = (u.get("name") or "").strip() or None
            rows.append((src, code, META["country_iso3"], muni, name, lvl, mgmt_raw, META["reference_year"]))

    con = duckdb.connect()
    xw = load_crosswalk(src)
    con.execute("CREATE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    con.execute("""CREATE TABLE s (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR,
        name VARCHAR, level VARCHAR, mgmt_type_raw VARCHAR, year INTEGER)""")
    con.executemany("INSERT INTO s VALUES (?, ?, ?, ?, ?, ?, ?, ?)", sorted(rows, key=lambda r: r[1]))
    for val, n in con.execute("""SELECT mgmt_type_raw, count(*) FROM s WHERE mgmt_type_raw NOT IN (SELECT value FROM xw)
            GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, val, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")
    con.execute("""CREATE TABLE reg AS SELECT
            s.source, s.source_id, s.country_iso3, s.admin_code, s.name, s.level, s.mgmt_type_raw,
            coalesce(xw.mgmt_type, 'unknown') AS mgmt_type, s.year, coalesce(xw.grp, 'unknown') AS "group"
        FROM s LEFT JOIN xw ON s.mgmt_type_raw = xw.value
        ORDER BY s.source_id""")
    stats = write_type_only(con, "reg", META, log)
    con.close()
    return stats


# --------------------------------------------------------------------------- municipality of a point

def _kommun_zip_path():
    d = raw_dir(META)
    kz = d / KOMMUN_ZIP
    if not kz.exists():
        with zipfile.ZipFile(d / BOUNDS_ZIP) as z:
            kz.write_bytes(z.read(KOMMUN_ZIP))
    return kz


def _read_bounds(geometry: bool = True):
    path = f"/vsizip/{_kommun_zip_path()}/{KOMMUN_SHP}"
    meta, _, geom, fields = pyogrio.raw.read(path, columns=["KnKod"], read_geometry=geometry)
    codes = [str(c).strip().zfill(4) for c in fields[list(meta["fields"]).index("KnKod")].tolist()]
    assert len(codes) == 290 and all(len(c) == 4 for c in codes), f"se_skolverket: unexpected SCB kommuner ({len(codes)})"
    return codes, (shapely.from_wkb(geom) if geometry else None)


def sweref99tm_to_lonlat(xy: np.ndarray) -> np.ndarray:
    """SWEREF 99 TM (EPSG:3006 = GRS80 / UTM zone 33N, central meridian 15 E) -> (lon, lat) degrees."""
    a, f, k0 = 6378137.0, 1 / 298.257222101, 0.9996
    n = f / (2 - f)
    big_a = a / (1 + n) * (1 + n ** 2 / 4 + n ** 4 / 64)
    beta = [n / 2 - 2 * n ** 2 / 3 + 37 * n ** 3 / 96 - n ** 4 / 360,
            n ** 2 / 48 + n ** 3 / 15 - 437 * n ** 4 / 1440,
            17 * n ** 3 / 480 - 37 * n ** 4 / 840,
            4397 * n ** 4 / 161280]
    delta = [2 * n - 2 * n ** 2 / 3 - 2 * n ** 3 + 116 * n ** 4 / 45,
             7 * n ** 2 / 3 - 8 * n ** 3 / 5 - 227 * n ** 4 / 45,
             56 * n ** 3 / 15 - 136 * n ** 4 / 35,
             4279 * n ** 4 / 630]
    xi = xy[:, 1] / (k0 * big_a)
    eta = (xy[:, 0] - 500000.0) / (k0 * big_a)
    xi1, eta1 = xi.copy(), eta.copy()
    for j, b in enumerate(beta, 1):
        xi1 -= b * np.sin(2 * j * xi) * np.cosh(2 * j * eta)
        eta1 -= b * np.cos(2 * j * xi) * np.sinh(2 * j * eta)
    chi = np.arcsin(np.sin(xi1) / np.cosh(eta1))
    lat = chi + sum(dl * np.sin(2 * j * chi) for j, dl in enumerate(delta, 1))
    lon = math.radians(15.0) + np.arctan2(np.sinh(eta1), np.cos(xi1))
    return np.column_stack([np.degrees(lon), np.degrees(lat)])


_TREE: tuple | None = None


def _tree():
    global _TREE
    if _TREE is None:
        codes, geoms = _read_bounds()
        geoms = shapely.transform(geoms, sweref99tm_to_lonlat)
        _TREE = (np.array(codes, dtype=object), geoms, shapely.STRtree(geoms))
    return _TREE


def admin_codes(lat, lon) -> list:
    """Four-digit SCB kommunkod containing each point, else None."""
    codes, _, tree = _tree()
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    out: list = [None] * len(lat)
    pts = shapely.points(lon, lat)
    pi, gi = tree.query(pts, predicate="intersects")
    for p, g in sorted(zip(pi.tolist(), codes[gi].tolist())):
        if out[p] is None:
            out[p] = g
    return out


# --------------------------------------------------------------------------- name normaliser

GENERIC = frozenset("""skola skolan skolenhet grundskola grundskolan gymnasium gymnasiet gymnasieskola gymnasieskolan
    anpassad anpassade fristående friskola friskolan kommunal kommunala ab i och för den det de""".split())


def normalize(name) -> str:
    """Core of a Swedish school name: lower-case, accents stripped, generic words removed."""
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    toks = re.sub(r"[\W_]+", " ", s).split()
    return " ".join(t for t in toks if t not in GENERIC and not (len(t) == 1 and t.isalpha()))
