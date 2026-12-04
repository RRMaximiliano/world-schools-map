"""Philippines: historical DepEd coordinates republished by the Global Education Observatory."""
from __future__ import annotations

import csv
import io
import re
import zipfile
from collections import Counter, defaultdict
from math import isfinite

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points
from registers._point_rows import coordinate
from registers.ph_deped import DIRECTORY, DIRECTORY_FILE

GEO = "https://github.com/Global-Education-Observatory/geo-dataset"
URL = "https://raw.githubusercontent.com/Global-Education-Observatory/geo-dataset/main/db/geo/phl_geo.csv"
FILE = "deped-school-coordinates-2015-16-geo-2026-12.csv"
BBOX = (116.8, 127.2, 4.0, 21.5)
LEVELS = {"1": "primary", "2": "secondary", "2|3": "secondary", "1|2": "multiple", "1|2|3": "multiple"}
REGIONS = {
    "Region I": "Ilocos Region", "Region II": "Cagayan Valley", "Region III": "Central Luzon",
    "Region IV-A": "Calabarzon", "Region IV-B": "Mimaropa", "Region V": "Bicol Region",
    "Region VI": "Western Visayas", "Region VII": "Central Visayas", "Region VIII": "Eastern Visayas",
    "Region IX": "Zamboanga Peninsula", "Region X": "Northern Mindanao", "Region XI": "Davao Region",
    "Region XII": "Soccsksargen", "NCR": "NCR", "CAR": "CAR", "CARAGA": "Caraga", "BARMM": "ARMM",
}
META = {
    "source": "ph_geo_deped",
    "country_iso3": "PHL",
    "public_only": True,   # public schools only; ph_deped types private ones
    "name": "DepEd School Geographical Location, SY 2015/16",
    "publisher": "Philippine Department of Education via Global Education Observatory and BetterGov.PH",
    "url": GEO,
    "download_urls": [URL, DIRECTORY],
    "licence": "CC BY 4.0",
    "licence_url": f"{GEO}/blob/main/LICENSE",
    "reference_year": 2015,
    "coverage": "public schools with 2015/16 coordinates",
    "notes": ("CC BY third-party copy. GEO's published phl_geo.py reads latitude and longitude directly "
              "from the DepEd SY 2015/16 School Geographical Location workbook. The map uses the "
              "SY 2020/21 DepEd master list to verify public sector and region by permanent school ID. "
              "GEO uses geoBoundaries regions for the point locations. Missing ADM1 matches and region "
              "conflicts are excluded. The dataset has no current "
              "school operating or campus relocation information."),
}


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    common.fetch(URL, directory / FILE, refresh=refresh, tries=1, timeout=90,
                 note="CC BY 4.0 GEO Dataset copy of DepEd SY 2015/16 school coordinates")
    common.fetch(DIRECTORY, directory / DIRECTORY_FILE, refresh=refresh, tries=1, timeout=90,
                 note="DepEd master list SY 2020/21, CC BY copy linked by BetterGov")


def _roster() -> dict[str, set[tuple[str, str]]]:
    matches = defaultdict(set)
    with zipfile.ZipFile(raw_dir(META) / DIRECTORY_FILE) as archive:
        with archive.open("basic_education_institutions.csv") as stream:
            for row in csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")):
                matches[row["beis_school_id"].strip()].add((row["sector"], row["region"]))
    return matches


def _point(row: dict) -> tuple[float, float] | None:
    lat, lon = coordinate(row["latitude"]), coordinate(row["longitude"])
    if lat is None or lon is None or not (isfinite(lat) and isfinite(lon)) or (lat, lon) == (0, 0):
        return None
    return lat, lon


def build(log: DropLog) -> dict:
    source = META["source"]
    roster = _roster()
    category = load_crosswalk(source)["public"]
    with (raw_dir(META) / FILE).open(encoding="utf-8-sig", newline="") as stream:
        records = [(row, _point(row)) for row in csv.DictReader(stream)]
    point_counts = Counter((round(point[0], 5), round(point[1], 5)) for _, point in records if point is not None)
    sites = defaultdict(list)
    west, east, south, north = BBOX
    for row, point in records:
        school_id = row["source_id"].strip()
        sid = school_id or row["geo_id"]
        if not school_id:
            log.add(source, sid, "register_missing_school_id", row["school_name"])
            continue
        level = LEVELS.get(row["isced_level"])
        if level is None or re.search(r"\badult\b", row["school_name"], re.IGNORECASE):
            log.add(source, sid, "register_out_of_scope", row["school_type"])
            continue
        if row["status"].casefold() in {"closed", "inactive"}:
            log.add(source, sid, "register_inactive", row["status"])
            continue
        if row["coordinate_source"] != "official_emis" or row["coordinate_precision"] != "exact":
            log.add(source, sid, "register_unverified_coordinate_source", row["coordinate_source"])
            continue
        if point is None:
            log.add(source, sid, "register_invalid_or_missing_coordinates", f"{row['latitude']},{row['longitude']}")
            continue
        lat, lon = point
        if not (west <= lon <= east and south <= lat <= north):
            log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
            continue
        key = (round(lat, 5), round(lon, 5))
        if point_counts[key] >= 3:
            log.add(source, sid, "register_placeholder_coordinates", f"{point_counts[key]} rows at {key}")
            continue
        candidate = roster.get(school_id, set())
        if len(candidate) != 1:
            log.add(source, sid, "register_unverified_school_id", "No unique sector and region in SY 2020/21")
            continue
        (sector, region), = candidate
        if sector != "public":
            log.add(source, sid, "register_out_of_scope", sector)
            continue
        if not row["adm1"] or REGIONS.get(region) != row["adm1"]:
            log.add(source, sid, "register_coordinates_outside_reported_region", f"{region} / {row['adm1']}")
            continue
        name = " ".join(row["school_name"].split())
        locality = (row["adm1"], row["adm2"], row["adm3"])
        sites[key].append((sid, name, lat, lon, level, locality))

    rows = []
    for key, schools in sites.items():
        schools.sort()
        if len({school[5] for school in schools}) > 1:
            for sid, _, _, _, _, _ in schools:
                log.add(source, sid, "register_placeholder_coordinates", f"Distinct localities at {key}")
            continue
        sid, _, lat, lon, _, _ = schools[0]
        levels = {school[4] for school in schools}
        level = levels.pop() if len(levels) == 1 else "multiple"
        for duplicate, _, _, _, _, _ in schools[1:]:
            log.add(source, duplicate, "register_collapsed_to_site", sid)
        name = " / ".join(dict.fromkeys(school[1] for school in schools if school[1]))
        rows.append({"source_id": sid, "name": name or None, "lat": lat, "lon": lon, "level": level})

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg AS
            SELECT *, ? AS source, ? AS country_iso3, 'public' AS mgmt_type_raw, ? AS mgmt_type,
                ? AS "group", ?::INTEGER AS year
            FROM (SELECT unnest(?::STRUCT(source_id VARCHAR, name VARCHAR, lat DOUBLE,
                lon DOUBLE, level VARCHAR)[], recursive := true))
        """, [source, META["country_iso3"], category["mgmt_type"], category["group"], META["reference_year"], rows])
        return write_points(con, "reg", META, log)
