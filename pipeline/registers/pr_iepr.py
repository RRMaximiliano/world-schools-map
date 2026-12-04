"""Puerto Rico: Directorio de Escuelas Privadas K-12 con Matrícula por Grado, 2021-22 (type-only register).

The Instituto de Estadísticas de Puerto Rico publishes the private-school directory compiled from the licensing
records of the Junta de Instituciones Educativas Privadas (public domain): licence number, name, physical address and
municipio (pueblo físico), owner, and enrolment by grade. It has no coordinates, so it gives a type to OpenStreetMap
schools in the same municipio whose names match uniquely; public schools come from pr_nces as points.

Scope. Schools with no enrolment in grades 1 to 12 (pre-school only) are dropped. Level from enrolment: grades 1-6
-> primary; grades 7-12 -> secondary; both -> multiple. Every school is private_independent: Puerto Rico's private
schools receive no general public funding, as us_nces codes US private schools. The owner field names the managing
body but is free text, so no religious group is derived from it.

Municipio. Pueblo físico names are matched (accents folded) to the US Census Bureau's county-equivalent boundaries
for Puerto Rico (cartographic boundary file 2023, 1:500,000; NAD83 geographic, within a metre of WGS84), whose
five-digit GEOID (72 + municipio FIPS) is the admin code.
"""
from __future__ import annotations

import csv
import io
import re
import unicodedata

import duckdb
import numpy as np
import pyogrio
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only

URL = ("https://datos.estadisticas.pr/dataset/a1325317-7fb6-4be7-9053-81ba777cd332/resource/"
       "f49c7a12-e606-430b-97ae-752a42dd44cf/download/directorio-escuelas-privadas-21-22.csv")
FILE = "directorio-escuelas-privadas-21-22.csv"
URL_BOUNDS = "https://www2.census.gov/geo/tiger/GENZ2023/shp/cb_2023_us_county_500k.zip"
BOUNDS_FILE = "cb_2023_us_county_500k.zip"
BOUNDS_LAYER = "cb_2023_us_county_500k.shp"

META = {
    "source": "pr_iepr",
    "kind": "type_only",
    "country_iso3": "PRI",
    "name": "Directorio de Escuelas Privadas K-12 con Matrícula por Grado, Puerto Rico, 2021-22",
    "publisher": "Instituto de Estadísticas de Puerto Rico; municipio boundaries: US Census Bureau",
    "url": "https://datos.estadisticas.pr/dataset/directorio-de-escuelas-privadas-k-12-con-matricula-por-grado-puerto-rico",
    "download_urls": [URL, URL_BOUNDS],
    "licence": "Public domain (Instituto de Estadísticas; US Census Bureau)",
    "licence_url": None,
    "reference_year": 2022,
    "coverage": "private schools only",
    "notes": ("Licensed private K-12 schools of 2021-22 with enrolment in grades 1-12, without coordinates: they give "
              "a type to OpenStreetMap schools whose municipio and name match uniquely. Private schools are "
              "independent (no general public funding), as in us_nces."),
}

PRI = ["Primero", "Segundo", "Tercero", "Cuarto", "Quinto", "Sexto"]
SEC = ["Séptimo", "Octavo", "Noveno", "Décimo", "Undécimo", "Duodécimo"]


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    # The server does not send its intermediate certificate; extra_ca adds the issuer's published one (verification on).
    common.fetch(URL, d / FILE, refresh=refresh, note="Instituto de Estadísticas PR, private K-12 school directory 2021-22",
                 extra_ca="http://cacerts.rapidssl.com/RapidSSLTLSRSACAG1.crt")
    common.fetch(URL_BOUNDS, d / BOUNDS_FILE, refresh=refresh, note="US Census cartographic boundary counties 2023 (500k)")


def _fold(s: str) -> str:
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[\W_]+", " ", s).split())


def _int(s: str) -> int:
    try:
        return int(float((s or "0").replace(",", "")))
    except ValueError:
        return 0


def build(log: DropLog) -> dict:
    src = META["source"]
    raw = (raw_dir(META) / FILE).read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")
    recs = list(csv.DictReader(io.StringIO(text)))
    name_col = next(k for k in recs[0] if k.startswith("Instituci"))
    codes, _, names = _read_bounds(geometry=False)
    muni = {_fold(n): c for c, n in zip(codes, names)}
    rows = []
    for r in sorted(recs, key=lambda r: r["Licencia"]):
        sid = r["Licencia"].strip()
        p = sum(_int(r.get(k)) for k in PRI) + _int(r.get("Nogrado elem"))
        s = sum(_int(r.get(k)) for k in SEC) + _int(r.get("Singrado Sec"))
        if p + s == 0:
            log.add(src, sid, "register_out_of_scope", f"no enrolment in grades 1-12 (total {r.get('Matrícula total')})")
            continue
        level = "multiple" if p and s else "primary" if p else "secondary"
        code = muni.get(_fold(r["Pueblo físico"]))
        if code is None:
            log.add(src, sid, "register_unknown_municipio", r["Pueblo físico"])
        rows.append((src, sid, META["country_iso3"], code, r[name_col].strip(), level, "private", META["reference_year"]))
    xw = load_crosswalk(src)["private"]
    con = duckdb.connect()
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR,
        name VARCHAR, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR)""")
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(*r[:7], xw["mgmt_type"], r[7], xw["group"]) for r in rows])
    stats = write_type_only(con, "reg", META, log)
    con.close()
    return stats


def _read_bounds(geometry: bool = True):
    """(GEOIDs, geometries or None, names) of Puerto Rico's 78 municipios in the Census county file."""
    path = f"/vsizip/{raw_dir(META) / BOUNDS_FILE}/{BOUNDS_LAYER}"
    meta, _, geom, fields = pyogrio.raw.read(path, columns=["STATEFP", "GEOID", "NAME"], read_geometry=geometry,
                                             where="STATEFP = '72'")
    f = list(meta["fields"])
    codes, names = fields[f.index("GEOID")].tolist(), fields[f.index("NAME")].tolist()
    assert len(codes) == 78, f"pr_iepr: expected 78 municipios, got {len(codes)}"
    return codes, (shapely.from_wkb(geom) if geometry else None), names


_TREE: tuple | None = None


def admin_codes(lat, lon) -> list:
    """Census GEOID (72 + municipio FIPS) of the municipio containing each point, else None."""
    global _TREE
    if _TREE is None:
        codes, geoms, _ = _read_bounds()
        _TREE = (np.array(codes, dtype=object), shapely.STRtree(geoms))
    codes, tree = _TREE
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    out: list = [None] * len(lat)
    pi, gi = tree.query(shapely.points(lon, lat), predicate="intersects")
    for p, g in sorted(zip(pi.tolist(), codes[gi].tolist())):
        if out[p] is None:
            out[p] = g
    return out


GENERIC = frozenset("""colegio academia escuela school academy instituto institute centro educativo educacional
    bilingue bilingual christian cristiano cristiana the of de del la las el los y and inc corp""".split())


def normalize(name) -> str:
    """Core of a school name: lower-case, no accents or punctuation, generic words and single letters removed."""
    toks = _fold(name).split()
    return " ".join(t for t in toks if t not in GENERIC and not (len(t) == 1 and t.isalpha()))
