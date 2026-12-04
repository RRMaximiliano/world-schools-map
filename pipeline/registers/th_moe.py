"""Thailand: the Ministry of Education's 2023 facility points archived by GD Catalog."""
from __future__ import annotations

import json
import math
import re
import time
from urllib.parse import urlencode

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

RESOURCE = "d05c8704-96ce-4696-bbc0-621c7e347640"
BASE = "https://gdcatalog.go.th/api/3/action/datastore_search"
PAGE_SIZE = 10000
OFFSETS = tuple(range(0, 60000, PAGE_SIZE))
FIELDS = "_id,ชื่อสังกัด,รหัสสถานศึกษา,ชื่อสถานศึกษา,ตำบล,อำเภอ,จังหวัด,Latitude,Longitude"
URLS = {
    offset: BASE + "?" + urlencode(dict(
        resource_id=RESOURCE, limit=PAGE_SIZE, offset=offset, sort="_id asc", fields=FIELDS
    ))
    for offset in OFFSETS
}

META = {
    "source": "th_moe",
    "country_iso3": "THA",
    "public_only": True,   # lists public schools only, or mostly (see DECISIONS.md)
    "name": "Educational institutions by affiliation, GD Catalog 2023 snapshot",
    "publisher": "Ministry of Education, Office of the Permanent Secretary, via GD Catalog",
    "url": "https://gdcatalog.go.th/dataset/gdpublish-dataset-15_37",
    "download_urls": list(URLS.values()),
    "licence": "Open Data Common (variant not stated)",
    "licence_url": None,
    "reference_year": 2023,
    "coverage": "public schools of the agencies in the 2023 file",
    "notes": ("Partial point register. Includes OBEC, local authority, Border Patrol Police, Mahidol Wittayanusorn, "
              "National Sports University school, and military school sites. Excludes child-care, adult and "
              "support units. The register omits private general, Buddhist and Bangkok Metropolitan "
              "Administration schools. The 2025 workbook was unreachable."),
}

BBOX = (97.25, 105.75, 5.55, 20.60)
SCHOOL_LEVELS = {
    "สำนักงานคณะกรรมการการศึกษาขั้นพื้นฐาน": "unknown",
    "กรมส่งเสริมการปกครองท้องถิ่น": "unknown",
    "กองบัญชาการตำรวจตระเวนชายแดน": "primary",
    "โรงเรียนมหิดลวิทยานุสรณ์": "secondary",
    "มหาวิทยาลัยการกีฬาแห่งชาติ": "secondary",
    "สถาบันวิชาการป้องกันประเทศ กองบัญชาการกองทัพไทย": "secondary",
}
NON_SCHOOL = re.compile(r"^(?:ศพด\.?|ศดว\.?|ศูนย์|สถานรับเลี้ยงเด็ก)")


def fetch(refresh: bool) -> None:
    for offset, url in URLS.items():
        if offset:
            time.sleep(0.5)
        common.fetch(url, raw_dir(META) / f"school66_{offset:05}.json", refresh=refresh,
                     note=f"GD Catalog ministry list for 2566 (2023), offset {offset}")


def _records():
    previous_id = 0
    count = 0
    for offset in OFFSETS:
        data = json.loads((raw_dir(META) / f"school66_{offset:05}.json").read_text(encoding="utf-8"))
        page = data["result"]
        assert data["success"] and len(page["records"]) == min(PAGE_SIZE, page["total"] - offset)
        for row in page["records"]:
            assert row["_id"] > previous_id, "GD Catalog rows are not in unique ascending order"
            previous_id = row["_id"]
            count += 1
            yield row
    assert count == page["total"], "Incomplete GD Catalog source"


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    lon_min, lon_max, lat_min, lat_max = BBOX
    rows = []
    for record in _records():
        sid = str(record["รหัสสถานศึกษา"] or "")
        agency = (record["ชื่อสังกัด"] or "").strip()
        name = (record["ชื่อสถานศึกษา"] or "").strip()
        level = SCHOOL_LEVELS.get(agency)
        if level is None:
            log.add(source, sid, "register_agency_excluded", agency)
            continue
        if NON_SCHOOL.match(name):
            log.add(source, sid, "register_out_of_scope", name)
            continue
        if agency == "กรมส่งเสริมการปกครองท้องถิ่น" and name.startswith("วิทยาลัย"):
            level = "secondary"
        lat, lon = record["Latitude"], record["Longitude"]
        if lat is None or lon is None or not math.isfinite(lat) or not math.isfinite(lon) or lat == 0 or lon == 0:
            log.add(source, sid, "register_invalid_or_missing_coordinates", f"{lat},{lon}")
            continue
        if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
            log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
            continue
        kind = crosswalk[agency]
        rows.append((source, sid, META["country_iso3"], lat, lon, level, agency,
                     kind["mgmt_type"], META["reference_year"], name, kind["group"]))

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE,
                lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER,
                name VARCHAR, "group" VARCHAR)
        """)
        assert rows, "Thai GD Catalog source has no in-scope schools"
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
