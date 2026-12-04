"""Papua New Guinea: school locations from the education department's KML."""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from collections import Counter

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = "https://educationpng.gov.pg/School_Profile/wheres-my-school/wheres-my-school-v4.kml"
FILE = "wheres-my-school-v4.kml"
META = {
    "source": "pg_doe",
    "country_iso3": "PNG",
    "name": "Where's My School?",
    "publisher": "Papua New Guinea Department of Education",
    "url": "https://educationpng.gov.pg/School_Profile/wheres-my-school/",
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2012,
    "coverage": "2012 school map, excluding widely reused or missing coordinates",
    "notes": ("Historical Department of Education map, using its unique linked profile IDs. The KML has no "
              "management or operating status field. Coordinates repeated across three or more records "
              "are excluded because the map frequently uses shared location points."),
}

PROFILE = re.compile(r"/(\d+)\.html")
OUT_OF_SCOPE = re.compile(r"PRE[ -]?SCHOOL|KINDERGARTEN|ADULT |LITERACY CENT|TEACHERS? COLLEGE|UNIVERSITY"
                          r"|TRAINING (?:CENT[ER]+|INSTITUTE)|(?:TECHNICAL|BUSINESS|NURSING) COLLEGE")
SECONDARY = re.compile(r"SECONDARY|HIGH SCHOOL|NATIONAL HIGH|VOCATIONAL")
PRIMARY = re.compile(r"PRIMARY|COMMUNITY SCHOOL|ELEM[EMNTARY]+")
BBOX = (140.8, 157.1, -11.8, -0.85)


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, note="Department of Education historical KML")


def build(log: DropLog) -> dict:
    source = META["source"]
    raw = "Not recorded"
    category = load_crosswalk(source)[raw]
    places = ET.parse(raw_dir(META) / FILE).findall(".//{*}Placemark")
    if not places:
        raise ValueError("Department of Education KML contains no school placemarks")
    coordinates = Counter(place.findtext("{*}Point/{*}coordinates") for place in places)
    lon_min, lon_max, lat_min, lat_max = BBOX
    rows = []
    for place in places:
        sid = PROFILE.search(place.findtext("{*}description", ""))[1]
        name = place.findtext("{*}name", "").strip()
        explicit_name = name.upper()
        if OUT_OF_SCOPE.search(explicit_name) and not SECONDARY.search(explicit_name):
            log.add(source, sid, "register_out_of_scope", name)
            continue
        point = place.findtext("{*}Point/{*}coordinates", "")
        fields = point.split(",") if point else ("", "")
        lon, lat = (float(item) if item else math.nan for item in fields[:2])
        if not math.isfinite(lon) or not math.isfinite(lat) or (lon, lat) == (0, 0):
            log.add(source, sid, "register_invalid_coordinates", name)
            continue
        if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
            log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
            continue
        if coordinates[point] >= 3:
            log.add(source, sid, "register_reused_coordinates", f"{coordinates[point]} records at {lat},{lon}")
            continue
        if coordinates[point] == 2:
            log.add(source, sid, "register_shared_coordinates_flag", f"{lat},{lon}")
        primary = bool(PRIMARY.search(explicit_name))
        secondary = bool(SECONDARY.search(explicit_name))
        level = {(True, True): "multiple", (True, False): "primary", (False, True): "secondary"}.get(
            (primary, secondary), "unknown")
        rows.append((sid, lat, lon, level, name))
    with duckdb.connect() as con:
        con.execute("CREATE TABLE schools (sid VARCHAR, lat DOUBLE, lon DOUBLE, level VARCHAR, name VARCHAR)")
        con.executemany("INSERT INTO schools VALUES (?, ?, ?, ?, ?)", rows)
        con.execute("""
            CREATE TABLE reg AS SELECT ? AS source, sid AS source_id, ? AS country_iso3, lat, lon, level,
                ? AS mgmt_type_raw, ? AS mgmt_type, ?::INTEGER AS year, name, ? AS "group" FROM schools
        """, [source, META["country_iso3"], raw, category["mgmt_type"], META["reference_year"], category["group"]])
        return write_points(con, "reg", META, log)
