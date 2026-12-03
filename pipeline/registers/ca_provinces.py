"""Provincial K–12 school locations for British Columbia, Ontario and Québec."""
from __future__ import annotations

from collections import defaultdict
import csv
import time
from urllib.parse import urlencode

import duckdb
from openpyxl import load_workbook

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

BC_URL = ("https://catalogue.data.gov.bc.ca/dataset/95da1091-7e8c-4aa6-9c1b-5ab159ea7b42/resource/"
          "5832eff2-3380-435e-911b-5ada41c1d30b/download/bc_k12_schools_2026_databc_07_update.csv")
QC_BASE = "https://www.donneesquebec.ca/recherche/dataset/2d3b5cf8-b347-49c7-ad3b-bd6a9c15e443/resource/"
QC_FILES = {
    "pps_public_ecole": "9d7ad61f-be5c-4ebf-9433-f8168fabc8ed",
    "pps_prive_installation": "365bd2f1-b5ac-42b6-a41a-1e01e198ab69",
    "pps_gouvernemental": "819dd537-484d-455f-85dd-af2c9cb5777d",
}
ON_PRIVATE_URL = ("https://data.ontario.ca/dataset/07586958-ffd4-4293-aec0-3b32e0f7de7b/resource/"
                  "b0fef8bb-8b07-4962-8192-bbf899195cd5/download/private_school_location_list_en_2.xlsx")
ON_LAYER = ("https://services1.arcgis.com/B6yKvIZqzuOr0jBR/arcgis/rest/services/"
            "ON_Publicly_Funded_Schools/FeatureServer/27/query")
ON_FIELDS = ("ObjectID,Addr_type,Status,USER_Board_Type,USER_School_Number,USER_School_Name,"
             "USER_School_Level,USER_School_Type,USER_School_Special_Conditions")
ON_PUBLIC = {
    f"on_public_2023_{offset:04}.json": ON_LAYER + "?" + urlencode({
        "where": "1=1", "outFields": ON_FIELDS, "returnGeometry": "true", "outSR": 4326,
        "orderByFields": "ObjectID", "resultOffset": offset, "resultRecordCount": 2000, "f": "json",
    })
    for offset in (0, 2000, 4000)
}

FILES = {
    "bc_2026.csv": BC_URL,
    **{f"{layer}.geojson": f"{QC_BASE}{uuid}/download/{layer}.geojson" for layer, uuid in QC_FILES.items()},
    "on_private_2025.xlsx": ON_PRIVATE_URL,
    **ON_PUBLIC,
}

META = {
    "source": "ca_provinces",
    "country_iso3": "CAN",
    "name": "Provincial school locations (British Columbia, Ontario and Québec)",
    "publisher": "BC, Ontario and Québec education ministries; Esri Canada (Ontario public geocoding)",
    "url": "https://www.donneesquebec.ca/recherche/dataset/localisation-des-etablissements-d-enseignement-du-reseau-scolaire-au-quebec",
    "download_urls": list(FILES.values()),
    "licence": "Open Government Licence – British Columbia and Ontario; Québec CC BY 4.0",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "British Columbia, Ontario and Québec",
    "notes": ("BC 2025/26, Québec November 2026, and Ontario private 2025/26 and publicly funded March 2023. "
              "Ontario public points are Esri Canada's open republication of Ontario's directory. "
              "English and French Catholic separate boards are part of the publicly administered system. "
              "Québec and BC location files do not identify individual private school funding."),
}

BBOX = {"BC": (-139.2, -113.8, 48.1, 60.2), "QC": (-79.9, -56.6, 44.8, 62.7), "ON": (-95.3, -73.8, 41.5, 57)}
BC_LEVELS = {
    "Elementary": "primary", "Secondary": "secondary", "Elementary-Secondary": "multiple",
    "Elementary Jr. Secondary": "multiple", "Middle School": "secondary", "Senior Secondary": "secondary",
    "Junior Secondary": "secondary",
}
BC_OUT = {"Continuing Education School", "District Online Learning School", "Provincial Online Learning School"}
ON_LEVELS = {"Elementary": "primary", "Secondary": "secondary", "Elem/Sec": "multiple"}
ON_OUT = {"Adult", "Care/Treatment Facility", "Continuing Education", "Cust/Correctional Facility",
          "Summer", "Temporary Remote Learning School"}
ON_ADDRESS_TYPES = {"PointAddress", "StreetAddress", "StreetAddressExt", "Subaddress"}


def fetch(refresh: bool) -> None:
    for name, url in FILES.items():
        path = raw_dir(META) / name
        downloading = refresh or not path.exists()
        common.fetch(url, path, refresh=refresh, note=META["name"])
        if name in ON_PUBLIC and downloading:
            time.sleep(0.6)


def _bc_rows(log: DropLog):
    with (raw_dir(META) / "bc_2026.csv").open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            sid = f"BC:{row['MINCODE']}"
            if row["FACILITY_TYPE"] in BC_OUT:
                log.add(META["source"], sid, "register_out_of_scope", row["FACILITY_TYPE"])
                continue
            yield (sid, row["SCHOOL_NAME"], row["PUBLIC_OR_INDEPENDENT"],
                   BC_LEVELS[row["SCHOOL_EDUCATION_LEVEL"]], row["LATITUDE"], row["LONGITUDE"], 2025)


def _qc_rows(log: DropLog):
    source = META["source"]
    for layer in QC_FILES:
        data = common.read_json(raw_dir(META) / f"{layer}.geojson")
        is_public = layer == "pps_public_ecole"
        is_private = layer == "pps_prive_installation"
        sites = defaultdict(list)
        for feature in data["features"]:
            row = feature["properties"]
            sid = row["CD_ORGNS"]
            primary = row["PRIM"] == 1
            secondary = row["SEC"] == 1 or row["FORM_PRO"] == 1
            if not (primary or secondary):
                log.add(source, f"QC:{sid}", "register_out_of_scope", row["ORDRE_ENS"])
                continue
            lon, lat = feature["geometry"]["coordinates"] if feature["geometry"] else (None, None)
            if is_public:
                site = row["CD_IMM"]
                name = row["NOM_IMM"] or row["NOM_OFFCL_ORGNS"]
                raw = "Public"
            else:
                site = (row["CD_ORGNS_RESP"], lon, lat) if is_private and (lon or lat) else sid
                name = row["NOM_OFFCL"]
                raw = row["RESEAU"]
            sites[site].append((sid, name, raw, primary, secondary, lat, lon))
        for site, rows in sites.items():
            rows.sort(key=lambda row: row[0])
            sid, name, raw, _, _, lat, lon = rows[0]
            site_id = f"QC:{layer}:{site if is_public else sid}"
            for duplicate in rows[1:]:
                log.add(source, f"QC:{duplicate[0]}", "register_collapsed_to_site", site_id)
            primary = any(row[3] for row in rows)
            secondary = any(row[4] for row in rows)
            level = "multiple" if primary and secondary else "primary" if primary else "secondary"
            yield site_id, name, raw, level, lat, lon, 2026


def _on_public_rows(log: DropLog):
    source = META["source"]
    for path in ON_PUBLIC:
        data = common.read_json(raw_dir(META) / path)
        if path == next(reversed(ON_PUBLIC)) and data.get("exceededTransferLimit"):
            raise ValueError(f"{source}: Ontario public-school export has additional pages")
        for feature in data["features"]:
            row = feature["attributes"]
            sid = f"ON:{row['USER_School_Number']}"
            if row["USER_School_Special_Conditions"] in ON_OUT:
                log.add(source, sid, "register_out_of_scope", row["USER_School_Special_Conditions"])
                continue
            geom = feature.get("geometry")
            if geom and (row["Addr_type"] not in ON_ADDRESS_TYPES or row["Status"] != "M"):
                log.add(source, sid, "register_imprecise_geocode", f"{row['Status']}; {row['Addr_type']}")
                continue
            yield (sid, row["USER_School_Name"], f"ON public file|{row['USER_School_Type']}",
                   ON_LEVELS[row["USER_School_Level"]], geom["y"] if geom else None, geom["x"] if geom else None,
                   2023)


def _on_private_rows(log: DropLog):
    source = META["source"]
    workbook = load_workbook(raw_dir(META) / "on_private_2025.xlsx", read_only=True, data_only=True)
    try:
        rows = workbook["Private School Location List"].values
        fields = [str(field).strip() for field in next(rows)]
        sites = defaultdict(list)
        for row_number, values in enumerate(rows, start=2):
            row = dict(zip(fields, values))
            sid = f"ON:{row['School Number']}"
            condition = row["School Special Condition Type"]
            program = row["Program Type"]
            if condition in ON_OUT or program == "Online Only":
                log.add(source, sid, "register_out_of_scope", f"{condition}; {program} (row {row_number})")
                continue
            point = row["Latitude"], row["Longitude"]
            key = sid, point if all(point) else row_number
            sites[key].append(row)
        for (sid, _), rows in sites.items():
            rows.sort(key=lambda row: (row["School Main Location Flag"] != "T", row["School Name"]))
            row = rows[0]
            lat, lon = row["Latitude"], row["Longitude"]
            site_id = sid if row["School Main Location Flag"] == "T" else f"{sid}:{lat}:{lon}"
            for _ in rows[1:]:
                log.add(source, sid, "register_collapsed_to_site", site_id)
            condition = row["School Special Condition Type"]
            raw = "ON private file|First Nation" if condition == "First Nation" else "ON private file"
            yield site_id, row["School Name"], raw, ON_LEVELS[row["School Level"]], lat, lon, 2025
    finally:
        workbook.close()


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    unmapped = defaultdict(int)
    records = []
    for loader in (_bc_rows, _qc_rows, _on_public_rows, _on_private_rows):
        for sid, name, raw, level, y, x, year in loader(log):
            lat, lon = (float(value) if value not in (None, "") else None for value in (y, x))
            if lat is not None and lon is not None and (lat, lon) != (0, 0):
                west, east, south, north = BBOX[sid.split(":", 1)[0]]
                if not (west <= lon <= east and south <= lat <= north):
                    log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                    continue
            mapping = crosswalk.get(raw)
            if mapping is None:
                unmapped[raw] += 1
                mapping = {"mgmt_type": "unknown", "group": "unknown"}
            records.append((source, sid, "CAN", lat, lon, level, raw, mapping["mgmt_type"], year, name,
                            mapping["group"]))

    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} schools; mapped to unknown")
    with duckdb.connect() as con:
        con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE,
            lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR,
            "group" VARCHAR)""")
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", records)
        stats = write_points(con, "reg", META, log)
        stats["by_province"] = dict(con.execute("SELECT split_part(source_id, ':', 1), count(*) FROM _ok "
                                               "GROUP BY 1 ORDER BY 1").fetchall())
        return stats
