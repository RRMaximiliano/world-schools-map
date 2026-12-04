"""Vietnam: Hải Phòng City open-data 2025 primary and upper-secondary school directories."""
from __future__ import annotations

from collections import Counter

import duckdb
import openpyxl

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

RESOURCES = {
    "tieuhoc": (
        "https://data.haiphong.gov.vn/dataset/3ebb89dc-a04b-4e86-b6ec-9c6684664d75/resource/"
        "cb1963c3-2046-48b6-9e2c-c901cbb2db7d/download/danh-sach-trng-tiu-hc-nm-2025.xlsx",
        "primary",
    ),
    "thpt": (
        "https://data.haiphong.gov.vn/dataset/fe7c9b04-d2dd-476b-8cf2-8dce1a033f3c/resource/"
        "ba1c333c-f202-4552-9f29-68fb617b7e11/download/danh-sach-trng-thpt-nm-2025.xlsx",
        "secondary",
    ),
}

# Expanded Hải Phòng City (including merged Hải Dương in 2025)
BBOX = (106.05, 107.25, 20.40, 21.30)

META = {
    "source": "vn_haiphong",
    "country_iso3": "VNM",
    "name": "Danh sách Trường Tiểu học và THPT năm 2025 (Hải Phòng)",
    "publisher": "Sở Giáo dục và Đào tạo Thành phố Hải Phòng (via Cổng dữ liệu mở TP. Hải Phòng)",
    "url": "https://data.haiphong.gov.vn/dataset/3ebb89dc-a04b-4e86-b6ec-9c6684664d75",
    "download_urls": [u for u, _ in RESOURCES.values()],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2025,
    "coverage": "primary (Tiểu học) and upper-secondary (THPT) schools with coordinates in Hải Phòng (incl. merged Hải Dương)",
    "notes": ("Official 2025 open-data workbooks with MOET school codes, public/private codes (01 Công lập, "
              "09 Tư thục), dissolved flags and GPS coordinates; THCS workbooks on the portal have no "
              "coordinates. Multiple school-year rows per school are deduplicated to the latest year; "
              "swapped lat/lon pairs are corrected and flagged; integer-degree placeholders are dropped."),
}

NHOM_LEVEL = {
    "06": "primary",     # Tiểu học
    "08": "secondary",   # THPT
    "09": "unknown",     # Multi-level Phổ thông (e.g. TH-THCS-THPT)
}


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    for key, (url, _) in RESOURCES.items():
        common.fetch(url, directory / f"haiphong-{key}-2025.xlsx", refresh=refresh, tries=3, timeout=90,
                     note=f"Hải Phòng open data {key} 2025 workbook")


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    lon_min, lon_max, lat_min, lat_max = BBOX

    by_ma: dict[str, tuple[str, str, dict]] = {}
    for key, (_, default_level) in RESOURCES.items():
        path = raw_dir(META) / f"haiphong-{key}-2025.xlsx"
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        it = ws.iter_rows(values_only=True)
        next(it)  # title banner row
        hdr = list(next(it))
        idx = {c: i for i, c in enumerate(hdr) if c}
        for row_num, rec in enumerate(it, start=3):
            ma = str(rec[idx["MA"]] or "").strip()
            if not ma or ma == "NULL":
                continue
            yr = str(rec[idx["MA_NAM_HOC"]] or "").strip()
            row_dict = {
                "ma": ma,
                "ten": " ".join(str(rec[idx["TEN"]] or "").split()),
                "lh": str(rec[idx["MA_LOAI_HINH_TRUONG"]] or "").strip(),
                "giai_the": str(rec[idx["IS_GIAI_THE"]] or "").strip(),
                "nhom": str(rec[idx["MA_NHOM_CAP_HOC"]] or "").strip(),
                "x": str(rec[idx["KINH_TUYEN"]] or "").strip(),
                "y": str(rec[idx["VI_TUYEN"]] or "").strip(),
                "default_level": default_level,
            }
            prev = by_ma.get(ma)
            if prev is None or yr > prev[0]:
                by_ma[ma] = (yr, key, row_dict)
        wb.close()

    rows = []
    unmapped: Counter[str] = Counter()
    for ma in sorted(by_ma):
        yr, key, r = by_ma[ma]
        if r["giai_the"] == "1":
            log.add(source, ma, "register_inactive", f"IS_GIAI_THE=1: {r['ten']}")
            continue
        if not r["ten"]:
            log.add(source, ma, "register_out_of_scope", "blank name")
            continue
        try:
            lon = float(r["x"].replace(",", "."))
            lat = float(r["y"].replace(",", "."))
        except ValueError:
            log.add(source, ma, "register_invalid_or_missing_coordinates", f"{r['x']},{r['y']}")
            continue
        if (abs(lat) < 1e-6 and abs(lon) < 1e-6):
            log.add(source, ma, "register_invalid_or_missing_coordinates", f"{r['x']},{r['y']}")
            continue
        if lat_min <= lon <= lat_max and lon_min <= lat <= lon_max:
            lat, lon = lon, lat
            log.add(source, ma, "register_swapped_coordinates_flag", f"{r['x']},{r['y']}")
        if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
            log.add(source, ma, "register_coordinates_outside_country", f"Outside Hải Phòng: {lat},{lon}")
            continue
        if abs(lat - round(lat)) < 1e-6 or abs(lon - round(lon)) < 1e-6:
            log.add(source, ma, "register_placeholder_coordinates", f"integer degree: {lat},{lon}")
            continue

        level = NHOM_LEVEL.get(r["nhom"], r["default_level"])
        raw_mgmt = r["lh"]
        category = crosswalk.get(raw_mgmt)
        if category is None:
            unmapped[raw_mgmt] += 1
            category = {"mgmt_type": "unknown", "group": "unknown"}
        rows.append((source, ma, META["country_iso3"], lat, lon, level, raw_mgmt,
                     category["mgmt_type"], META["reference_year"], r["ten"], category["group"]))

    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} schools")

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
                level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)
        """)
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
