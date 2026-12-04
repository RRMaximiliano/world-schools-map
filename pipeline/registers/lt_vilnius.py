"""Lithuania: Vilnius City Municipality public schools (point register, partial coverage).

Downloads the official `Mokyklos_Vilnius` ArcGIS FeatureServer layer published by Vilniaus Planas
(`vplanas_ISDV`, Vilnius City Municipality's open GIS hub), covering all 117 municipal general education
school sites in Vilnius (primary, progymnasium, basic, gymnasium, kindergarten-school, and special schools)
with WGS84 point coordinates.

Lithuania's national open-data portal (`data.gov.lt` / `get.data.gov.lt`) returns HTTP 500 across all
endpoints and the national AIKOS portal requires authentication, so coverage is partial: Vilnius City
Municipality public schools only.
"""
from __future__ import annotations

import json

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL_ARCGIS = ("https://services1.arcgis.com/usA3lHW20rGU6glp/ArcGIS/rest/services/"
              "Mokyklos_Vilnius/FeatureServer/0/query"
              "?where=1%3D1&outFields=*&outSR=4326&f=json")
FILE_JSON = "vilnius_mokyklos.json"

META = {
    "source": "lt_vilnius",
    "kind": "point",
    "country_iso3": "LTU",
    "public_only": True,   # lists public schools only, or mostly (see DECISIONS.md)
    "name": "Vilniaus miesto mokyklos (Mokyklos_Vilnius)",
    "publisher": "Vilniaus miesto savivaldybė / Vilniaus Planas",
    "url": "https://services1.arcgis.com/usA3lHW20rGU6glp/ArcGIS/rest/services/Mokyklos_Vilnius/FeatureServer/0",
    "download_urls": [URL_ARCGIS],
    "licence": "Not stated on service item (official municipal open GIS portal)",
    "licence_url": None,
    "reference_year": 2025,
    "coverage": "public schools in Vilnius",
    "notes": ("Municipal general education school sites in Vilnius City Municipality with WGS84 coordinates. "
              "National Lithuanian open-data portal (data.gov.lt / get.data.gov.lt) returned HTTP 500 at check "
              "time and AIKOS requires login; this module provides verified municipal coverage for the capital."),
}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(URL_ARCGIS, d / FILE_JSON, refresh=refresh,
                 note="Vilnius City Municipality Mokyklos_Vilnius ArcGIS FeatureServer (WGS84 JSON)")


def _level(tipast: str) -> str:
    t = (tipast or "").upper()
    if "PRADIN" in t or "DARŽEL" in t:
        return "primary"
    if "GIMNAZ" in t and "PROGIMNAZ" not in t:
        return "secondary"
    return "multiple"


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    data = json.loads((d / FILE_JSON).read_text(encoding="utf-8"))
    xw = load_crosswalk(src)
    mv = "Vilnius municipal school"

    rows = []
    for feat in sorted(data.get("features", []), key=lambda f: int(f["attributes"]["OBJECTID"])):
        a = feat["attributes"]
        g = feat.get("geometry") or {}
        oid = str(a["OBJECTID"])
        name = (a.get("VARDAS") or "").strip()
        lon, lat = g.get("x"), g.get("y")
        if lat is None or lon is None or not (54.4 <= float(lat) <= 55.0 and 24.9 <= float(lon) <= 25.6):
            log.add(src, oid, "register_invalid_or_missing_coordinates", f"lat={lat}, lon={lon}; {name}")
            continue
        imk = a.get("IMKODAS")
        sid = f"{imk}_{oid}" if imk else oid
        rows.append((src, sid, META["country_iso3"], name, float(lat), float(lon), _level(a.get("TIPAST")),
                     mv, xw[mv]["mgmt_type"], META["reference_year"], xw[mv]["group"]))

    con = duckdb.connect()
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, name VARCHAR,
        lat DOUBLE, lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER,
        "group" VARCHAR)""")
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    stats = write_points(con, "reg", META, log)
    con.close()
    return stats
