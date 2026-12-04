"""Samoa: public school locations from the Ministry's SEMIS portal."""
from __future__ import annotations

import json
import math
import re
import xml.etree.ElementTree as ET
from collections import Counter

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

PORTAL = "https://www.semis.gov.ws/"
MINISTRY_MAP = "https://www.google.com/maps/d/kml?mid=1Vb0G03NJXkxtbgJI01p75QwKkUT4cbkC&forcekml=1"
FILES = {PORTAL: "semis.html", MINISTRY_MAP: "mesc-schools.kml"}
META = {
    "source": "ws_semis",
    "country_iso3": "WSM",
    "name": "Samoa Education Management Information System School Map",
    "publisher": "Samoa Ministry of Education and Culture",
    "url": PORTAL,
    "download_urls": list(FILES),
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "schools with coordinates on the ministry's public map",
    "notes": ("Undocumented endpoint: https://www.semis.gov.ws/ embeds the public School Map JSON. "
              "The ministry's separate Schools Location Map provides a cross-check for points, while the "
              "release lacks school-level management and activity fields."),
}

LEVELS = {3: "primary", 4: "secondary", 7: "unknown"}
BBOX = (-172.85, -171.37, -14.12, -13.40)
MAP_DATA = re.compile(r'<script\b[^>]*id="landing-school-map-data"[^>]*>(.*?)</script>', re.DOTALL)


def fetch(refresh: bool) -> None:
    for url, name in FILES.items():
        common.fetch(url, raw_dir(META) / name, refresh=refresh, note="Samoa Ministry school map")


def earlier_locations() -> dict:
    """Index unique names within education levels on the separate ministry map."""
    path = raw_dir(META) / FILES[MINISTRY_MAP]
    levels = {"Primary Schools": "primary", "Secondary Schools": "secondary"}
    points = {}
    repeated = set()
    for folder in ET.parse(path).findall(".//{*}Folder"):
        level = levels[folder.findtext("{*}name")]
        for feature in folder.findall("{*}Placemark"):
            key = (feature.findtext("{*}name", "").strip().casefold(), level)
            lon, lat, *_ = map(float, feature.findtext("{*}Point/{*}coordinates").strip().split(","))
            if key in points:
                repeated.add(key)
            points[key] = (lat, lon)
    return {key: value for key, value in points.items() if key not in repeated}


def build(log: DropLog) -> dict:
    source = META["source"]
    path = raw_dir(META) / FILES[PORTAL]
    match = MAP_DATA.search(path.read_text(encoding="utf-8"))
    if match is None:
        raise ValueError("SEMIS page contains no school map payload")
    schools = json.loads(match[1])
    raw = "Not recorded"
    category = load_crosswalk(source)[raw]
    previous = earlier_locations()
    lon_min, lon_max, lat_min, lat_max = BBOX
    sites = {}
    for school in sorted(schools, key=lambda item: item["id"]):
        sid = str(school["id"])
        name = school["name"].strip()
        level = LEVELS.get(school["schoolTypeId"])
        if level is None:
            log.add(source, sid, "register_out_of_scope", f"{school['code']}: {name}")
            continue
        lat, lon = school["latitude"], school["longitude"]
        if lat is not None and lon is not None and (lat, lon) != (0, 0):
            if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
                log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
            earlier = previous.get((name.casefold(), level))
            if earlier and math.dist((lat, lon), earlier) > 0.03:
                log.add(source, sid, "register_conflicting_coordinates", f"{name}: ({lat},{lon}) vs {earlier}")
                continue
        key = (name.casefold(), lat, lon) if name and lat is not None and lon is not None else (sid,)
        if key in sites:
            previous_id, _, _, previous_level, _ = sites[key]
            combined_level = level if previous_level == level else "multiple"
            sites[key] = (previous_id, lat, lon, combined_level, name)
            log.add(source, sid, "register_collapsed_to_site", f"Same name and point as {previous_id}")
            continue
        sites[key] = (sid, lat, lon, level, name)
    rows = list(sites.values())
    coordinates = Counter((lat, lon) for _, lat, lon, _, _ in rows if lat is not None and lon is not None)
    for sid, lat, lon, _, name in rows:
        if coordinates[lat, lon] > 1:
            log.add(source, sid, "register_shared_coordinates_flag", name)
    with duckdb.connect() as con:
        con.execute("CREATE TABLE schools (sid VARCHAR, lat DOUBLE, lon DOUBLE, level VARCHAR, name VARCHAR)")
        con.executemany("INSERT INTO schools VALUES (?, ?, ?, ?, ?)", rows)
        con.execute("""
            CREATE TABLE reg AS SELECT ? AS source, sid AS source_id, ? AS country_iso3, lat, lon, level,
                ? AS mgmt_type_raw, ? AS mgmt_type, ?::INTEGER AS year, name, ? AS "group" FROM schools
        """, [source, META["country_iso3"], raw, category["mgmt_type"], META["reference_year"], category["group"]])
        return write_points(con, "reg", META, log)
