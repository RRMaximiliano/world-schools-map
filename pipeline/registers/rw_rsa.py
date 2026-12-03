"""Rwanda Space Agency's Musanze school inventory, collected from the district in 2022."""
from __future__ import annotations

from collections import Counter
from urllib.parse import urlencode

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

SERVICE = "https://infrastructure.space.gov.rw/server/rest/services/Schools_data/MapServer"
FIELDS = ("objectid,school_code,school_name,school_status,school_owner,school_category,primary_,lower_secondary,"
          "upper_secondary,secondary,tvet,ttc,latitude,longitude")
URL = SERVICE + "/0/query?" + urlencode({
    "where": "1=1", "outFields": FIELDS, "returnGeometry": "false", "orderByFields": "objectid", "f": "json",
})
FILE = "musanze_2022.json"

META = {
    "source": "rw_rsa",
    "country_iso3": "RWA",
    "name": "Musanze District school inventory",
    "publisher": "Rwanda Space Agency, from Musanze District",
    "url": SERVICE,
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2022,
    "coverage": "Musanze District",
    "notes": ("District coverage only. The published ArcGIS layer uses WGS84 attributes and provides school "
              "sector and proprietor, with no operational-status field. Government-aided records listing a "
              "government proprietor are ambiguous. The sector Private is distinct from Government-aided "
              "in the Ministry's school census."),
}

CATEGORY_LEVELS = {"Primary": "primary", "Secondary": "secondary", "TVET": "secondary", "9-12 YBE": "unknown"}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, note=META["name"])


def _level(row: dict) -> str:
    category = row["school_category"]
    primary = bool(row["primary_"])
    secondary = any(row[field] for field in ("lower_secondary", "upper_secondary", "secondary", "tvet", "ttc"))
    if primary and secondary:
        return "multiple"
    if primary:
        return "primary"
    if secondary:
        return "secondary"
    return CATEGORY_LEVELS[category]


def build(log: DropLog) -> dict:
    source = META["source"]
    data = common.read_json(raw_dir(META) / FILE)
    assert not data.get("exceededTransferLimit"), f"{source}: ArcGIS query was truncated"
    crosswalk = load_crosswalk(source)
    unmapped = Counter()
    records = []
    for feature in data["features"]:
        row = feature["attributes"]
        code = row["school_code"]
        sid = str(int(code)) if code else f"objectid:{row['objectid']}"
        category = row["school_category"]
        if category not in CATEGORY_LEVELS:
            log.add(source, sid, "register_out_of_scope", str(category))
            continue
        lat, lon = row["latitude"], row["longitude"]
        if lat is not None and lon is not None and (lat, lon) != (0, 0):
            if not (-2.9 <= lat <= -1.0 and 28.8 <= lon <= 30.95):
                log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
        raw = f"{row['school_status'] or ''}|{row['school_owner'] or ''}"
        mapping = crosswalk.get(raw)
        if mapping is None:
            unmapped[raw] += 1
            mapping = {"mgmt_type": "unknown", "group": "unknown"}
        records.append((source, sid, "RWA", lat, lon, _level(row), raw, mapping["mgmt_type"], META["reference_year"],
                        row["school_name"], mapping["group"]))
    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} schools; mapped to unknown")

    with duckdb.connect() as con:
        con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE,
            lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR,
            "group" VARCHAR)""")
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", records)
        return write_points(con, "reg", META, log)
