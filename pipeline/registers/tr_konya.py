"""Turkey: Konya Metropolitan Municipality's open map of school sites."""
from __future__ import annotations

import json
import re
import unicodedata

import duckdb
from shapely import make_valid
from shapely.geometry import shape

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = ("https://acikveri.konya.bel.tr/dataset/2a11cb48-68df-40d9-b31a-3b380d3900d9/resource/"
       "7dadb249-51ae-4c95-8061-0bfb491de5e0/download/17_202103_okullar.geojson")
FILE = "17_202103_okullar.geojson"
BBOX = (30.3, 34.6, 36.6, 39.7)
META = {
    "source": "tr_konya",
    "country_iso3": "TUR",
    "name": "Okullar (Konya school parcels)",
    "publisher": "Konya Büyükşehir Belediyesi",
    "url": "https://acikveri.konya.bel.tr/dataset/okullar",
    "download_urls": [URL],
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2021,
    "coverage": "Konya province only, March 2021",
    "notes": ("Interior points of mapped school polygons. The municipality publishes school names and geometry "
              "without school management, activity or stable institution codes."),
}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, tries=1, timeout=60,
                 note="Konya Okullar GeoJSON, March 2021")


def _fold(name: str) -> str:
    normalized = unicodedata.normalize("NFKD", name.casefold().replace("ı", "i"))
    return "".join(c for c in normalized if not unicodedata.combining(c))


def _level(name: str) -> str | None:
    folded = _fold(name)
    if re.search(r"\b(anaokulu|proje|ek binasi)\b", folded):
        return None
    if "ilkogretim okulu" in folded:
        return "unknown"
    if "ilkokulu" in folded:
        return "primary"
    if "ortaokulu" in folded or "ortaokuklu" in folded or "lisesi" in folded:
        return "secondary"
    return None


def build(log: DropLog) -> dict:
    source = META["source"]
    raw = "No management field"
    category = load_crosswalk(source)[raw]
    lon_min, lon_max, lat_min, lat_max = BBOX
    data = json.loads((raw_dir(META) / FILE).read_bytes())
    rows = []
    for index, feature in enumerate(data["features"], start=1):
        sid = str(index)
        name = feature["properties"]["NITELIK_AD"].strip()
        level = _level(name)
        if level is None:
            log.add(source, sid, "register_out_of_scope", name)
            continue
        if not feature["geometry"]:
            log.add(source, sid, "register_invalid_or_missing_coordinates", name)
            continue
        polygon = shape(feature["geometry"])
        if not polygon.is_valid:
            polygon = make_valid(polygon)
            log.add(source, sid, "register_geometry_repaired_flag", name)
        point = polygon.representative_point()
        if point.is_empty:
            log.add(source, sid, "register_invalid_or_missing_coordinates", name)
            continue
        lon, lat = point.x, point.y
        if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
            log.add(source, sid, "register_coordinates_outside_country", f"Outside Konya: {lat},{lon}")
            continue
        rows.append((source, sid, META["country_iso3"], lat, lon, level, raw, category["mgmt_type"],
                     META["reference_year"], name, category["group"]))
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
                level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)
        """)
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
