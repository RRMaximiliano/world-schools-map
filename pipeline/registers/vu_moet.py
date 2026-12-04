"""Vanuatu: school locations from the Ministry of Education and Training map."""
from __future__ import annotations

import math
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = "https://www.google.com/maps/d/kml?mid=1o4FJCqrFsxO083tPGL2jtxYqceIC3g0&forcekml=1"
FILE = "school-locations.kml"
META = {
    "source": "vu_moet",
    "country_iso3": "VUT",
    "name": "Open VEMIS School Mapping",
    "publisher": "Vanuatu Ministry of Education and Training, Policy and Planning Unit",
    "url": "https://moet.gov.vu/index.php?id=school-maps",
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2021,
    "coverage": "schools on the ministry's older online map",
    "notes": ("Official school points exported from the ministry's published My Maps map. The map has no "
              "reference date; 2021 is the latest reported closure year. School authority identifies control "
              "but most fields do not distinguish government assistance at each non-government school."),
}

LEVELS = {"Primary School": "primary", "Secondary School": "secondary"}
BBOX = (165.9, 170.5, -20.35, -12.9)


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, note="Ministry's Vanuatu-Schools My Maps KML export")


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    tree = ET.parse(raw_dir(META) / FILE)
    folders = [folder for folder in tree.findall(".//{*}Folder") if folder.findtext("{*}name") == "Schools"]
    if len(folders) != 1:
        raise ValueError("Expected the school register layer in the Vanuatu-Schools KML")
    rows = {}
    unmapped: Counter[str] = Counter()
    lon_min, lon_max, lat_min, lat_max = BBOX
    for place in folders[0].findall("{*}Placemark"):
        row = {field.attrib["name"]: field.findtext("{*}value", "").strip() for field in place.findall(".//{*}Data")}
        sid = row["Number"]
        name = place.findtext("{*}name", "").strip()
        level = LEVELS.get(row["Type"])
        if level is None:
            log.add(source, sid, "register_out_of_scope", row["Type"])
            continue
        if row["Closed"]:
            log.add(source, sid, "register_inactive", row["Closed"])
            continue
        lat, lon = (float(row[key]) if row[key] else math.nan for key in ("Latitude", "Longitude"))
        if math.isfinite(lat) and math.isfinite(lon) and (lat, lon) != (0, 0):
            if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
                log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
        raw = row["Authority"] or "Not recorded"
        category = crosswalk.get(raw)
        if category is None:
            unmapped[raw] += 1
            category = {"mgmt_type": "unknown", "group": "unknown"}
        key = (unicodedata.normalize("NFKC", name).casefold(), lat, lon, raw)
        if key in rows:
            previous = rows[key]
            combined_level = level if previous[5] == level else "multiple"
            rows[key] = (*previous[:5], combined_level, *previous[6:])
            log.add(source, sid, "register_collapsed_to_site", f"Same site as {previous[1]}")
            continue
        rows[key] = (source, sid, META["country_iso3"], lat, lon, level, raw, category["mgmt_type"],
                     META["reference_year"], name, category["group"])
    for value, count in sorted(unmapped.items()):
        log.add(source, value, "register_unmapped_management_value_flag", f"{count} schools")
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
                level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)
        """)
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", list(rows.values()))
        return write_points(con, "reg", META, log)
