"""Vietnam: Cần Thơ City open-data primary and secondary school directories."""
from __future__ import annotations

import re
from collections import Counter

import duckdb
import openpyxl

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

RESOURCES = {
    "tieuhoc": (
        "https://data.cantho.gov.vn/dataset/1d0e371c-a168-44a9-971e-43c0e8e38529/resource/"
        "6ca171e9-f134-4ce2-8218-731c59eb2fa4/download/tieuhoc.xlsx"
    ),
    "thcs": (
        "https://data.cantho.gov.vn/dataset/a5df58a9-c239-4ecf-9354-4a81a8040df8/resource/"
        "34c2faee-2e1c-4eba-9df4-6e0847e44368/download/thcs.xlsx"
    ),
    "thpt": (
        "https://data.cantho.gov.vn/dataset/aa4c28be-7de3-49b9-a6d9-6406e2893dab/resource/"
        "63edaa83-1b76-4391-931b-625f6ac9edf7/download/thpt.xlsx"
    ),
}

# Expanded Cần Thơ City (including former Hậu Giang and Sóc Trăng merged in 2025)
BBOX = (105.10, 106.45, 9.15, 10.40)

META = {
    "source": "vn_cantho",
    "country_iso3": "VNM",
    "name": "Danh sách các trường tiểu học, THCS và THPT trên địa bàn thành phố Cần Thơ",
    "publisher": "Sở Giáo dục và Đào tạo Thành phố Cần Thơ (via Cổng dữ liệu mở TP. Cần Thơ)",
    "url": "https://data.cantho.gov.vn/dataset/1d0e371c-a168-44a9-971e-43c0e8e38529",
    "download_urls": list(RESOURCES.values()),
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "primary and secondary schools with coordinates in Cần Thơ City (incl. merged Hậu Giang and Sóc Trăng)",
    "notes": ("Official open-data workbooks for primary (Tiểu học), lower secondary (THCS) and upper "
              "secondary (THPT) schools with school codes, public/private status and GPS coordinates for "
              "roughly two-thirds of schools; records lacking usable coordinates are dropped."),
}

LEVELS = {
    "Tiểu học": "primary",
    "THCS": "secondary",
    "THPT": "secondary",
    "Trung học": "secondary",
    "PTCS": "unknown",
    "Phổ thông": "unknown",
    "MN - PTCS": "unknown",
}

DEC_PAIR_RE = re.compile(
    r"^\s*([+-]?\d+(?:\.\d+)?)\s*(?:°\s*(?:Bắc|B|N))?\s*[,;:\s]\s*([+-]?\d+(?:\.\d+)?)\s*(?:°\s*(?:Đông|Đ|E))?\s*$",
    re.I,
)
DMS_RE = re.compile(
    r"^\s*(\d+)\s*°\s*(\d+)\s*['′]\s*(\d+(?:\.\d+)?)\s*[\"″]?\s*[NB]\s*[,;\s]+\s*"
    r"(\d+)\s*°\s*(\d+)\s*['′]\s*(\d+(?:\.\d+)?)\s*[\"″]?\s*[EĐ]\s*$",
    re.I,
)


def _parse_coords(raw: object) -> tuple[float | None, float | None]:
    if raw is None:
        return None, None
    s = " ".join(str(raw).split())
    if not s:
        return None, None
    m = DEC_PAIR_RE.match(s)
    if m:
        return float(m.group(1)), float(m.group(2))
    m = DMS_RE.match(s)
    if m:
        lat = float(m.group(1)) + float(m.group(2)) / 60.0 + float(m.group(3)) / 3600.0
        lon = float(m.group(4)) + float(m.group(5)) / 60.0 + float(m.group(6)) / 3600.0
        return lat, lon
    return None, None


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    for key, url in RESOURCES.items():
        common.fetch(url, directory / f"cantho-{key}-2026-12.xlsx", refresh=refresh, tries=2, timeout=60,
                     note=f"Cần Thơ open data {key} workbook, December 2026")


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    lon_min, lon_max, lat_min, lat_max = BBOX

    rows = []
    unmapped: Counter[str] = Counter()
    for key in RESOURCES:
        path = raw_dir(META) / f"cantho-{key}-2026-12.xlsx"
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        it = ws.iter_rows(values_only=True)
        hdr = list(next(it))
        idx = {col: i for i, col in enumerate(hdr)}
        for row_num, rec in enumerate(it, start=2):
            ma = str(rec[idx["ma"]] or "").strip()
            rid = str(rec[idx["id"]] or "").strip()
            sid = ma or rid or f"{key}:{row_num}"
            name = " ".join(str(rec[idx["ten"]] or "").split())
            if not name:
                log.add(source, sid, "register_out_of_scope", "blank name")
                continue
            cap = str(rec[idx["nhom_cap_hoc"]] or "").strip()
            level = LEVELS.get(cap)
            if level is None:
                log.add(source, sid, "register_out_of_scope", cap)
                continue
            coord_raw = rec[idx["toa_do"]] or rec[idx["vi_tri_ban_do"]]
            lat, lon = _parse_coords(coord_raw)
            if lat is None or lon is None or (lat, lon) == (0.0, 0.0):
                log.add(source, sid, "register_invalid_or_missing_coordinates", str(coord_raw or ""))
                continue
            if lon_min <= lat <= lon_max and lat_min <= lon <= lat_max:
                lat, lon = lon, lat
                log.add(source, sid, "register_swapped_coordinates_flag", str(coord_raw))
            if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
                log.add(source, sid, "register_coordinates_outside_country", f"Outside Cần Thơ: {lat},{lon}")
                continue
            raw_mgmt = str(rec[idx["loai_hinh_truong"]] or "").strip()
            category = crosswalk.get(raw_mgmt)
            if category is None:
                unmapped[raw_mgmt] += 1
                category = {"mgmt_type": "unknown", "group": "unknown"}
            rows.append((source, sid, META["country_iso3"], lat, lon, level, raw_mgmt,
                         category["mgmt_type"], META["reference_year"], name, category["group"]))
        wb.close()

    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} schools")

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
                level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)
        """)
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
