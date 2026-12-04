"""Indonesia: school points embedded in BPMP Jakarta's public map page."""
from __future__ import annotations

import json
import re

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = "https://bpmpjakarta.id/peta"
FILE = "bpmp-jakarta-map-2026-12.html"
META = {
    "source": "id_jakarta",
    "country_iso3": "IDN",
    "name": "Sebaran Satuan Pendidikan DKI Jakarta",
    "publisher": "Balai Penjaminan Mutu Pendidikan (BPMP) Provinsi DKI Jakarta",
    "url": URL,
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "Jakarta only, schools with map coordinates",
    "notes": ("Undocumented endpoint: https://bpmpjakarta.id/peta embeds the complete map point payload in "
              "its public HTML. Snapshot retrieved December 2026, source undated. The map has no activity "
              "or private-school funding field."),
}

LEVELS = {"SD": "primary", "SMP": "secondary", "SMA": "secondary", "SMK": "secondary", "SLB": "unknown"}
BBOX = (106.38, 107.08, -6.40, -5.13)
NEXT_DATA = re.compile(r"<script>self\.__next_f\.push\((.*?)\)</script>", re.DOTALL)
SCHOOLS = '"schools":[{"npsn":'


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, note="Map payload, December 2026 snapshot")


def school_rows() -> list[dict]:
    page = (raw_dir(META) / FILE).read_text(encoding="utf-8")
    payloads = []
    for match in NEXT_DATA.finditer(page):
        message = json.loads(match[1])
        if len(message) > 1 and isinstance(message[1], str) and SCHOOLS in message[1]:
            payloads.append(message[1])
    if len(payloads) != 1:
        raise ValueError(f"Expected one BPMP Jakarta school map payload, found {len(payloads)}")
    payload = payloads[0]
    start = payload.index(SCHOOLS) + len('"schools":')
    rows, _ = json.JSONDecoder().raw_decode(payload, start)
    return rows


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    lon_min, lon_max, lat_min, lat_max = BBOX
    rows = []
    unmapped: dict[str, int] = {}
    for row in sorted(school_rows(), key=lambda item: item["npsn"]):
        sid = row["npsn"]
        level = LEVELS.get(row["level"])
        if level is None:
            log.add(source, sid, "register_out_of_scope", row["level"])
            continue
        lat, lon = row["latitude"], row["longitude"]
        if lat is not None and lon is not None and (lat, lon) != (0, 0):
            if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
                log.add(source, sid, "register_coordinates_outside_country", f"Outside DKI Jakarta: {lat},{lon}")
                continue
        raw = row["school_status"]
        category = crosswalk.get(raw)
        if category is None:
            unmapped[raw] = unmapped.get(raw, 0) + 1
            category = {"mgmt_type": "unknown", "group": "unknown"}
        rows.append((source, sid, META["country_iso3"], lat, lon, level, raw, category["mgmt_type"],
                     META["reference_year"], row["name"].strip(), category["group"]))
    for value, count in sorted(unmapped.items()):
        log.add(source, value, "register_unmapped_management_value_flag", f"{count} schools")
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
                level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)
        """)
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
