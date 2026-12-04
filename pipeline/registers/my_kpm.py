"""Malaysia: KPM's geocoded primary and secondary schools, January 2020."""
from __future__ import annotations

from collections import Counter
import math

import duckdb
import openpyxl

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = ("https://www.moe.gov.my/storage/files/shares/laporan_dan_statistik/senarai_sekolah/"
       "SENARAI%20SEKOLAH%20WEB%20KPM%20-JAN2020.xlsx")
FILENAME = "KPM_2020.xlsx"

META = {
    "source": "my_kpm",
    "country_iso3": "MYS",
    "public_only": True,   # lists public schools only, or mostly (see DECISIONS.md)
    "name": "Senarai Sekolah Rendah dan Menengah, Januari 2020",
    "publisher": "Kementerian Pendidikan Malaysia (KPM)",
    "url": "https://www.moe.gov.my/sekolah-menengah-kebangsaan-harian",
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2020,
    "coverage": "government and government-aided schools",
    "notes": ("National KPM roster of government and government-aided schools. KPM and DOSM group "
              "government-aided schools with the public system. Form Six colleges are post-secondary "
              "and omitted; vocational colleges offering secondary certificates are retained."),
}

BBOX = (99.55, 119.50, 0.80, 7.50)
LEVELS = {"Rendah": "primary", "Menengah": "secondary"}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILENAME, refresh=refresh, note="KPM school roster at 31 January 2020")


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    lon_min, lon_max, lat_min, lat_max = BBOX
    workbook = openpyxl.load_workbook(raw_dir(META) / FILENAME, read_only=True, data_only=True)
    rows = []
    unmapped = Counter()
    try:
        records = workbook.worksheets[0].iter_rows(values_only=True)
        next(records)
        fields = next(records)
        for record in records:
            row = dict(zip(fields, record))
            sid = str(row["KODSEKOLAH"] or "").strip()
            if not sid:
                log.add(source, str(row["BIL"]), "register_missing_school_id", str(row["NAMASEKOLAH"]))
                continue
            level = LEVELS.get(row["PERINGKAT"])
            category = row["JENIS/LABEL"]
            if level is None or category == "KT6":
                log.add(source, sid, "register_out_of_scope", f"{row['PERINGKAT']} / {category}")
                continue
            if category == "K9":
                level = "multiple"
            try:
                lat, lon = float(row["KOORDINATYY"]), float(row["KOORDINATXX"])
            except (TypeError, ValueError):
                lat = lon = math.nan
            if math.isfinite(lat) and math.isfinite(lon) and (lat, lon) != (0, 0):
                if not (lat_min <= lat <= lat_max and lon_min <= lon <= lon_max):
                    log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                    continue
            raw = str(row["BANTUAN"] or "").strip()
            if raw not in crosswalk:
                unmapped[raw or "NULL"] += 1
            kind = crosswalk.get(raw, {"mgmt_type": "unknown", "group": "unknown"})
            rows.append((source, sid, META["country_iso3"], lat, lon, level, raw, kind["mgmt_type"],
                         META["reference_year"], str(row["NAMASEKOLAH"] or "").strip(), kind["group"]))
    finally:
        workbook.close()

    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} schools")
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE,
                lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER,
                name VARCHAR, "group" VARCHAR)
        """)
        assert rows, "KPM workbook has no in-scope schools"
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
