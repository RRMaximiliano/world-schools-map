"""Cambodia: Open Development Cambodia's copy of the ministry's school census."""
from __future__ import annotations

import json
from collections import Counter
from zipfile import ZipFile

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points
from registers.es_regions import utm_to_lonlat

URL = ("https://data.opendevelopmentcambodia.net/dataset/be36b82c-b7bd-4a75-a20f-4799b5521b46"
       "/resource/63a54427-d177-4c8a-b980-a4ba723809f2/download/basicinformationofschool2014geojson.zip")
FILE = "schools-2014.zip"
META = {
    "source": "kh_moeys",
    "country_iso3": "KHM",
    "name": "Basic Information of Schools (2014)",
    "publisher": "Ministry of Education, Youth and Sport via Open Development Cambodia",
    "url": "https://data.opendevelopmentcambodia.net/dataset/school-of-cambodia-2012",
    "download_urls": [URL],
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2014,
    "coverage": "2014 census with older mapped school locations",
    "notes": ("Open Development Cambodia's copy spatially joins the ministry's 2014 school census with "
              "2012 locations. The GeoJSON declares WGS 84 / UTM zone 48N. No management field or current "
              "operating status is available."),
}

LEVELS = {"Primary": "primary", "College": "secondary", "Lycee G7-12": "secondary", "Lycee G10-12": "secondary"}
BBOX = (102.30, 107.70, 9.82, 14.80)


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, note="ODC school census and mapped sites, 2014")


def build(log: DropLog) -> dict:
    source = META["source"]
    with ZipFile(raw_dir(META) / FILE) as archive:
        layer = json.loads(archive.read("basic_information_of_school_2014.geojson"))
    if layer["crs"]["properties"]["name"] != "urn:ogc:def:crs:EPSG::32648":
        raise ValueError("Expected Cambodia school coordinates in EPSG:32648")
    raw = "Not recorded"
    category = load_crosswalk(source)[raw]
    lon_min, lon_max, lat_min, lat_max = BBOX
    sites = {}
    for feature in layer["features"]:
        props = feature["properties"]
        sid = str(int(props["SCHOOL_COD"]))
        school_type = props["SCHOOL_TYP"]
        level = LEVELS.get(school_type)
        if level is None:
            log.add(source, sid, "register_out_of_scope", school_type)
            continue
        lat = lon = None
        if feature["geometry"] is not None:
            east, north = feature["geometry"]["coordinates"]
            lon, lat = utm_to_lonlat(east, north, 48)
            if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
                log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
        name = props["SCHOOL_NAM"].strip()
        key = (props["PROVINCE"], props["DISTRICT"], props["COMMUNE"], name, lat, lon)
        if key in sites and lat is not None and name:
            previous_id, _, _, previous_level, _ = sites[key]
            level = level if previous_level == level else "multiple"
            keep_id, drop_id = sorted((previous_id, sid))
            sites[key] = (keep_id, lat, lon, level, name)
            log.add(source, drop_id, "register_collapsed_to_site", f"Same name and point as {keep_id}")
            continue
        sites[key if lat is not None and name else (sid,)] = (sid, lat, lon, level, name)
    rows = list(sites.values())
    coordinates = Counter((lon, lat) for _, lat, lon, _, _ in rows if lat is not None)
    for sid, lat, lon, _, _ in rows:
        if coordinates[lon, lat] > 1:
            log.add(source, sid, "register_shared_coordinates_flag", "Distinct school codes share an EMIS point")
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE schools (sid VARCHAR, lat DOUBLE, lon DOUBLE, level VARCHAR, name VARCHAR)
        """)
        con.executemany("INSERT INTO schools VALUES (?, ?, ?, ?, ?)", rows)
        con.execute("""
            CREATE TABLE reg AS SELECT ? AS source, sid AS source_id, ? AS country_iso3, lat, lon, level,
                ? AS mgmt_type_raw, ? AS mgmt_type, ?::INTEGER AS year, name, ? AS "group" FROM schools
        """, [source, META["country_iso3"], raw, category["mgmt_type"], META["reference_year"], category["group"]])
        return write_points(con, "reg", META, log)
