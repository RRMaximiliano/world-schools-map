"""Sri Lanka: 2024 government school census linked to NSDI points by census number."""
from __future__ import annotations

import json
import re
import time
from urllib.parse import urlencode

import duckdb
import openpyxl

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

CENSUS_BASE = "https://dmb.moe.gov.lk/2024/01/01_Excel/"
CENSUS_FILES = tuple(f"Tbl202401{index:02}.xlsx" for index in range(1, 11))
GIS = "https://www.gisapps.nsdi.gov.lk/server/rest/services/SLNSDI/Educational/MapServer/2"
PAGE_SIZE = 1000
OFFSETS = tuple(range(0, 11000, PAGE_SIZE))
POINT_URLS = {
    offset: GIS + "/query?" + urlencode(dict(
        where="1=1", outFields="objectid,census_no,school_nam,school_lev,school_typ,year_span",
        outSR=4326, resultRecordCount=PAGE_SIZE, orderByFields="objectid", resultOffset=offset, f="geojson"
    ))
    for offset in OFFSETS
}

META = {
    "source": "lk_nsdi",
    "country_iso3": "LKA",
    "public_only": True,   # lists public schools only, or mostly (see DECISIONS.md)
    "name": "2024 Government School Census and NSDI Educational Institutions",
    "publisher": "Sri Lanka Ministry of Education and Sri Lanka National Spatial Data Infrastructure",
    "url": "https://dmb.moe.gov.lk/showStat2024.php",
    "download_urls": [*(CENSUS_BASE + filename for filename in CENSUS_FILES), *POINT_URLS.values()],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2024,
    "coverage": "government schools only",
    "notes": ("National and provincial schools in the 2024 census, joined by census number to the "
              "undated NSDI Educational Institutions point layer. The census supplies the school "
              "name, grade span and management. Schools absent from the point layer add no point."),
}

BBOX = (79.40, 82.10, 5.80, 10.04)


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    for filename in CENSUS_FILES:
        common.fetch(CENSUS_BASE + filename, directory / filename, refresh=refresh,
                     note="Sri Lanka Ministry of Education 2024 government school list")
    for offset, url in POINT_URLS.items():
        if offset:
            time.sleep(0.5)
        common.fetch(url, directory / f"schools_{offset:05}.geojson", refresh=refresh,
                     note=f"Sri Lanka NSDI Educational Institutions, objectid order, offset {offset}")


def _census_schools():
    schools = {}
    for index, filename in enumerate(CENSUS_FILES):
        workbook = openpyxl.load_workbook(raw_dir(META) / filename, read_only=True, data_only=True)
        try:
            rows = workbook.worksheets[0].iter_rows(values_only=True)
            for row in rows:
                headers = [str(value or "").strip() for value in row]
                if "Census No" in headers:
                    break
            else:
                raise ValueError(f"{filename}: missing Census No header")
            id_col, name_col = headers.index("Census No"), headers.index("School Name")
            span_col = next(i for i, value in enumerate(headers) if value.startswith("Year Span"))
            for row in rows:
                code = str(row[id_col] or "").strip()
                if not code.isdecimal():
                    continue
                sid = str(int(code))
                assert sid not in schools, f"duplicate 2024 census number {sid}"
                span = str(row[span_col] or "").strip()
                schools[sid] = (str(row[name_col] or "").strip(), span, "National" if index == 0 else "Provincial")
        finally:
            workbook.close()
    return schools


def _point_locations():
    points = {}
    previous_id = 0
    for offset in OFFSETS:
        path = raw_dir(META) / f"schools_{offset:05}.geojson"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["type"] == "FeatureCollection"
        assert bool(data.get("exceededTransferLimit")) == (offset != OFFSETS[-1]), f"{path}: unexpected pagination"
        for feature in data["features"]:
            object_id = feature["id"]
            assert object_id > previous_id, f"{path}: NSDI object IDs out of order"
            previous_id = object_id
            sid = str(feature["properties"]["census_no"])
            assert sid not in points, f"duplicate NSDI census number {sid}"
            geometry = feature["geometry"]
            points[sid] = (geometry and geometry["coordinates"]) or (None, None)
    return points


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    schools = _census_schools()
    points = _point_locations()
    for sid in sorted(points.keys() - schools.keys()):
        log.add(source, sid, "register_not_in_2024_school_census", "NSDI point with no census match")

    lon_min, lon_max, lat_min, lat_max = BBOX
    rows = []
    for sid, (name, span, authority) in sorted(schools.items()):
        lon, lat = points.get(sid, (None, None))
        if lon is not None and lat is not None and (lon, lat) != (0, 0):
            if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
                log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
        grades = re.search(r"(\d+)\s*[-–]\s*(\d+)", span)
        level = "unknown"
        if grades:
            start, end = map(int, grades.groups())
            level = "primary" if end <= 5 else "secondary" if start >= 6 else "multiple"
        else:
            log.add(source, sid, "register_unmapped_grade_span_flag", span)
        kind = crosswalk[authority]
        rows.append((source, sid, META["country_iso3"], lat, lon, level, authority,
                     kind["mgmt_type"], META["reference_year"], name, kind["group"]))

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE,
                lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER,
                name VARCHAR, "group" VARCHAR)
        """)
        assert rows, "Sri Lanka census has no schools"
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
