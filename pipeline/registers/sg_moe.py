"""Singapore: Ministry of Education points confirmed against its recent directory."""
from __future__ import annotations

import json
from collections import Counter

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

SERVICE = "https://services5.arcgis.com/XqaKEQIgV03geG0E/arcgis/rest/services/MOE_Schools/FeatureServer"
POINTS = f"{SERVICE}/1/query?where=1%3D1&outFields=*&outSR=4326&f=geojson"
DIRECTORY_ID = "d_688b934f82c1059ed0a6993d2a829089"
DIRECTORY = f"https://data.gov.sg/api/action/datastore_search?resource_id={DIRECTORY_ID}&limit=1000"
FILES = {POINTS: "moe-sites-2019.geojson", DIRECTORY: "school-directory-2026.json"}

META = {
    "source": "sg_moe",
    "country_iso3": "SGP",
    "name": "MOE School Locations and General Information of Schools",
    "publisher": "Ministry of Education, Singapore",
    "url": SERVICE,
    "download_urls": list(FILES),
    "licence": "Locations: Not stated; directory: Singapore Open Data Licence",
    "licence_url": "https://data.gov.sg/open-data-licence",
    "reference_year": 2026,
    "coverage": "schools whose 2019 map postcode matches the 2026 directory",
    "notes": ("MOE Geography Unit's public 2019 GeoSpace copy, checked against the 2026 MOE directory by "
              "exact name and postal code. The directory provides no locations for newer or relocated schools "
              "and does not cover all special education or international schools. Stand-alone junior "
              "colleges and the centralised institute are post-secondary in the Singapore Standard "
              "Educational Classification."),
}

LEVELS = {"PRIMARY": "primary", "SECONDARY": "secondary", "MIXED LEVEL": "multiple"}
BBOX = (103.56, 104.12, 1.15, 1.48)


def fetch(refresh: bool) -> None:
    for url, name in FILES.items():
        common.fetch(url, raw_dir(META) / name, refresh=refresh, note="MOE school locations or directory snapshot")


def school_key(name: str, postcode: str) -> tuple[str, str]:
    return (" ".join(name.upper().split()), postcode.strip())


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    folder = raw_dir(META)
    directory = json.loads((folder / FILES[DIRECTORY]).read_text())["result"]
    if len(directory["records"]) != directory["total"]:
        raise ValueError("MOE directory export is incomplete")
    directory_keys = Counter(school_key(row["school_name"], row["postal_code"]) for row in directory["records"])
    directory_levels = {school_key(row["school_name"], row["postal_code"]): row["mainlevel_code"]
                        for row in directory["records"]}
    points = json.loads((folder / FILES[POINTS]).read_text())["features"]
    point_keys = Counter(school_key(p["properties"]["SCHOOL"], p["properties"]["POSTAL_COD"]) for p in points)
    lon_min, lon_max, lat_min, lat_max = BBOX
    rows = []
    unmapped: Counter[str] = Counter()
    for feature in sorted(points, key=lambda point: point["id"]):
        sid = str(feature["id"])
        props = feature["properties"]
        name = props["SCHOOL"].strip()
        level = LEVELS.get(props["TYPE_OF_SC"])
        if level is None:
            log.add(source, sid, "register_out_of_scope", props["TYPE_OF_SC"])
            continue
        key = school_key(name, props["POSTAL_COD"])
        if directory_keys[key] != 1 or point_keys[key] != 1:
            log.add(source, sid, "register_no_current_site_match", f"{name}, {key[1]}")
            continue
        lon, lat = feature["geometry"]["coordinates"] if feature["geometry"] else (None, None)
        if lon is not None and lat is not None and (lon, lat) != (0, 0):
            if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
                log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
        raw = props["SCHOOL_TYP"].strip()
        category = crosswalk.get(raw)
        if category is None:
            unmapped[raw] += 1
            category = {"mgmt_type": "unknown", "group": "unknown"}
        if level == "multiple" and directory_levels[key].startswith("MIXED LEVEL (S"):
            level = "secondary"
        rows.append((source, sid, META["country_iso3"], lat, lon, level, raw,
                     category["mgmt_type"], META["reference_year"], name, category["group"]))
    for value, count in sorted(unmapped.items()):
        log.add(source, value, "register_unmapped_management_value_flag", f"{count} schools")
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
                level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)
        """)
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
