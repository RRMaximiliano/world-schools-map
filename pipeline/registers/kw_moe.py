"""Kuwait: school points served by the Ministry of Education's school guide."""
from __future__ import annotations

from collections import Counter
import csv
import math

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = "https://www.moe.edu.kw/assets/SchoolsMap/locs.csv"
FILENAME = "school_map_locs_2026-12.csv"

META = {
    "source": "kw_moe",
    "country_iso3": "KWT",
    "name": "Kuwait Schools Guide",
    "publisher": "Kuwait Ministry of Education",
    "url": "https://www.moe.edu.kw/assets/SchoolsMap/index.html",
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "schools listed on the Ministry's public map",
    "notes": (f"Undocumented endpoint: {URL}. The public guide loads this CSV in one request. "
              "The file is undated; 2026 is the retrieval year. Geographic education districts and "
              "the public religious and special education districts are public. The Private Education "
              "district does not identify funding. Preschool, adult and literacy programmes are omitted."),
}

LEVELS = {
    "إبتدائي": "primary",
    "ابتدائي ديني": "primary",
    "متوسط": "secondary",
    "متوسط ديني": "secondary",
    "ثانوي عام": "secondary",
    "ثانوي ديني": "secondary",
    "احتياجات خاصة": "unknown",
}
BBOX = (46.50, 48.65, 28.50, 30.15)


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILENAME, refresh=refresh, note="Kuwait ministry map CSV")


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    unclassified = Counter()
    rows = []
    lon_min, lon_max, lat_min, lat_max = BBOX
    with (raw_dir(META) / FILENAME).open(encoding="utf-8-sig", newline="") as stream:
        for record in csv.DictReader(stream):
            sid = record["SCHOOL"].strip()
            stage = record["المرحلة الدراسية"].strip()
            district = record["المنطقة التعليمية"].strip()
            level = LEVELS.get(stage)
            if level is None:
                log.add(source, sid, "register_out_of_scope", stage)
                continue
            name = record["school_name"].strip()
            if stage == "احتياجات خاصة" and name.startswith("الورش التعليمية"):
                log.add(source, sid, "register_out_of_scope", "Educational workshop")
                continue
            try:
                lat, lon = float(record["school_lat"]), float(record["school_lon"])
            except ValueError:
                lat = lon = math.nan
            if not sid:
                log.add(source, record["SCHOOL"], "register_missing_school_id", name)
                continue
            if math.isfinite(lat) and math.isfinite(lon) and (lat, lon) != (0, 0):
                if not (lat_min <= lat <= lat_max and lon_min <= lon <= lon_max):
                    log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                    continue
            if district not in crosswalk:
                unclassified[district] += 1
            kind = crosswalk.get(district, {"mgmt_type": "unknown", "group": "unknown"})
            rows.append((source, sid, META["country_iso3"], lat, lon, level, district,
                         kind["mgmt_type"], META["reference_year"], name, kind["group"]))
    for district, count in sorted(unclassified.items()):
        log.add(source, district, "register_unmapped_management_value_flag", f"{count} schools")

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE,
                lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER,
                name VARCHAR, "group" VARCHAR)
        """)
        assert rows, "Kuwait ministry map CSV has no in-scope records"
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
