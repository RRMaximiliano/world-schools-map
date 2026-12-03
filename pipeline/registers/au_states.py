"""Australian state school location registers."""
from __future__ import annotations

import csv
import time
from urllib.parse import urlencode

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

VIC_URL = "https://content.vic.gov.au/DE-School-Locations%20-2026"
QLD_URL = "https://publicdata.au/d/qld-school-details/v/2022-09-12/data.csv"
TAS_SERVICE = "https://services.thelist.tas.gov.au/arcgis/rest/services/Public/Education/MapServer"
TAS_LAYERS = {
    "government": (5, "TYPE,ADDRESS"),
    "catholic": (10, "STATUS,CLOSED_FOR,ADDRESS"),
    "independent": (11, "STATUS,CLOSED_FOR,ADDRESS"),
}
TAS_FILES = {
    f"tas_{sector}_2026.json": TAS_SERVICE + f"/{layer}/query?" + urlencode({
        "where": "1=1", "outFields": f"OBJECTID,SITE_NAME,{fields}", "returnGeometry": "true",
        "outSR": 4326, "orderByFields": "OBJECTID", "f": "json",
    })
    for sector, (layer, fields) in TAS_LAYERS.items()
}
FILES = {"vic_2026.csv": VIC_URL, "qld_2022.csv": QLD_URL, **TAS_FILES}

META = {
    "source": "au_states",
    "country_iso3": "AUS",
    "name": "Australian state school locations (Victoria, Queensland and Tasmania)",
    "publisher": "Education departments of Victoria, Queensland and Tasmania; Land Tasmania (the LIST)",
    "url": "https://discover.data.vic.gov.au/dataset/school-locations-2026",
    "download_urls": list(FILES.values()),
    "licence": "Victoria and Queensland: CC BY 4.0; Tasmania: Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "Victoria, Queensland and Tasmania",
    "notes": ("Victoria 2026 and Queensland 2022 (the National Digital/publicdata.au dated republication of the "
              "Queensland Department of Education's open data) and Tasmania (the LIST Education service, 2026 snapshot). "
              "ACARA's national profile and location files "
              "are subject to the My School non-commercial educational-use terms. In Queensland, four non-state "
              "entries have no Catholic/Independent detail. The Tasmanian non-government layers report daily closure status "
              "and sector but no school levels. The service and layer copyright fields leave the licence unstated."),
}

VIC_LEVELS = {"Primary": "primary", "Secondary": "secondary", "Pri/Sec": "multiple", "Special": "unknown"}
QLD_OUT = {"Educational Unit", "School of Distance Education"}
TAS_LEVELS = {"Primary School": "primary", "High School": "secondary", "District School": "multiple",
              "Support School": "unknown", "College": "secondary"}
BBOX = {"VIC": (140.8, 150.2, -39.3, -33.8), "QLD": (137.8, 154, -29.5, -9),
        "TAS": (143.4, 149, -44, -39.1)}


def fetch(refresh: bool) -> None:
    for name, url in FILES.items():
        path = raw_dir(META) / name
        downloading = refresh or not path.exists()
        common.fetch(url, path, refresh=refresh, note=META["name"])
        if name in TAS_FILES and downloading:
            time.sleep(0.6)


def _vic_rows(log: DropLog):
    source = META["source"]
    with (raw_dir(META) / "vic_2026.csv").open(encoding="cp1252", newline="") as stream:
        for row in csv.DictReader(stream):
            raw = row["Education_Sector"]
            sid = f"VIC:{row['Entity_Type']}:{row['School_No']}"
            if row["School_Status"] != "O":
                log.add(source, sid, "register_inactive", row["School_Status"])
                continue
            school_type = row["School_Type"]
            if school_type not in VIC_LEVELS:
                log.add(source, sid, "register_out_of_scope", school_type)
                continue
            yield sid, row["School_Name"], raw, VIC_LEVELS[school_type], row["Y"], row["X"], 2026


def _qld_level(row: dict) -> str:
    if row["centre_type"] in {"Special School", "Specific Purpose School"}:
        return "unknown"
    high = row["official_high_year_level"].removeprefix("Year ")
    low = row["official_low_year_level"].removeprefix("Year ")
    if not high.isdecimal():
        return "unknown"
    if int(high) <= 6:
        return "primary"
    if low.isdecimal() and int(low) >= 7:
        return "secondary"
    return "multiple" if low else "unknown"


def _qld_rows(log: DropLog):
    source = META["source"]
    with (raw_dir(META) / "qld_2022.csv").open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            sid = f"QLD:{row['centre_code']}"
            if row["centre_status"] != "Open":
                log.add(source, sid, "register_inactive", row["centre_status"])
                continue
            if row["centre_type"] in QLD_OUT:
                log.add(source, sid, "register_out_of_scope", row["centre_type"])
                continue
            raw = "|".join(filter(None, (row["sector"], row["non_state_sector"])))
            yield sid, row["centre_name"], raw, _qld_level(row), row["latitude"], row["longitude"], 2022


def _tas_rows(log: DropLog):
    source = META["source"]
    for sector in TAS_LAYERS:
        data = common.read_json(raw_dir(META) / f"tas_{sector}_2026.json")
        assert not data.get("exceededTransferLimit"), f"{source}: Tasmanian {sector} layer was truncated"
        for feature in data["features"]:
            row = feature["attributes"]
            sid = f"TAS:{sector}:{row['OBJECTID']}"
            level = "unknown"
            if sector == "government":
                facility = row["TYPE"]
                if facility not in TAS_LEVELS:
                    log.add(source, sid, "register_out_of_scope", facility)
                    continue
                level = TAS_LEVELS[facility]
            geom = feature.get("geometry") or {}
            yield sid, row["SITE_NAME"], f"TAS|{sector}", level, geom.get("y"), geom.get("x"), 2026


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    unknown = {}
    with duckdb.connect() as con:
        con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE,
            lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR,
            "group" VARCHAR)""")
        records = []
        for region, read in (("VIC", _vic_rows), ("QLD", _qld_rows), ("TAS", _tas_rows)):
            lon_min, lon_max, lat_min, lat_max = BBOX[region]
            for sid, name, raw, level, y, x, year in read(log):
                lat, lon = (float(value) if value not in ("", None) else None for value in (y, x))
                if lat is not None and lon is not None and (lat, lon) != (0, 0):
                    if not (lat_min <= lat <= lat_max and lon_min <= lon <= lon_max):
                        log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                        continue
                mapping = crosswalk.get(raw)
                if mapping is None:
                    unknown[raw] = unknown.get(raw, 0) + 1
                    mapping = {"mgmt_type": "unknown", "group": "unknown"}
                records.append((source, sid, "AUS", lat, lon, level, raw, mapping["mgmt_type"], year, name,
                                mapping["group"]))
        for raw, count in sorted(unknown.items()):
            log.add(source, raw, "register_unmapped_management_value_flag", f"{count} schools; mapped to unknown")
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", records)
        stats = write_points(con, "reg", META, log)
        stats["by_state"] = dict(con.execute("SELECT split_part(source_id, ':', 1), count(*) FROM _ok "
                                            "GROUP BY 1 ORDER BY 1").fetchall())
        return stats
