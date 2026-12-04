"""Zimbabwe: schools and coordinates (2020) from the Zimbabwe Education Cluster via HDX."""
from __future__ import annotations

import re

import openpyxl

import common
from common import DropLog
from registers import raw_dir
from registers._point_rows import build_points

URL = (
    "https://data.humdata.org/dataset/d51c8412-99bb-4935-a3b4-c2538db49f22/resource/"
    "7ce27863-30e6-4de5-ba24-388855f4364b/download/schoolsandtheircoordinates2020.xlsx"
)
FILE = "schoolsandtheircoordinates2020.xlsx"

META = {
    "source": "zw_mopse",
    "country_iso3": "ZWE",
    "name": "Schools and their coordinates in Zimbabwe (2020)",
    "publisher": "Zimbabwe Education Cluster / Ministry of Primary and Secondary Education via OCHA HDX",
    "url": "https://data.humdata.org/dataset/zimbabwe-schools-in-zimbabwe",
    "download_urls": [URL],
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2020,
    "coverage": "primary and secondary schools with coordinates in the 2020 list",
    "notes": ("Third-party copy: OCHA HDX copy of the 2020 Zimbabwe school list with MoPSE school numbers "
              "and GPS coordinates. Grant_Class (P1-P3, S1-S3) describes capitation grant class and urban/rural "
              "setting rather than managing body, so all schools carry type unknown. Standalone ECD/pre-school/"
              "nursery centres listed under Primary and rows lacking coordinates (~1,900) are dropped."),
}

BBOX = (25.2, 33.1, -22.5, -15.5)
LEVELS = {"Primary": "primary", "Secondary": "secondary"}
PRE_ONLY = re.compile(r"\b(?:PRE[- ]?SCHOOL|NURSERY|CRECHE|CRÈCHE|KINDERGARTEN|ECD)\b", re.IGNORECASE)
KEEP_SCHOOL = re.compile(r"\b(?:PRIMARY|SECONDARY|HIGH|JUNIOR|COLLEGE|ACADEMY)\b", re.IGNORECASE)


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, note=META["name"])


def build(log: DropLog) -> dict:
    src = META["source"]
    wb = openpyxl.load_workbook(raw_dir(META) / FILE, read_only=True, data_only=True)
    try:
        ws = wb["Sheet1"]
        it = ws.iter_rows(values_only=True)
        header = next(it)
        assert header[:8] == ("Schoolnumber", "Name", "Province", "SchoolLevel", "District",
                              "Grant_Class", "latitude", "longitude"), f"{src}: unexpected header {header[:8]}"
        next(it)  # HXL tag row
        raw_rows = list(it)
    finally:
        wb.close()

    def rows():
        for row in raw_rows:
            if not row or (row[0] is None and row[1] is None):
                continue
            sid = str(int(row[0])) if isinstance(row[0], (int, float)) else str(row[0] or "").strip()
            name = " ".join(str(row[1] or "").split())
            raw_level = str(row[3] or "").strip()
            level = LEVELS.get(raw_level)
            if level is None:
                log.add(src, sid, "register_out_of_scope", raw_level)
                continue
            if PRE_ONLY.search(name) and not KEEP_SCHOOL.search(name):
                log.add(src, sid, "register_out_of_scope", f"pre-primary centre: {name}")
                continue
            lat, lon = row[6], row[7]
            if str(lat or "").strip().lower() == "(blank)":
                lat = None
            if str(lon or "").strip().lower() == "(blank)":
                lon = None
            yield sid, name, level, "Not recorded", lat, lon

    return build_points(rows(), META, BBOX, log)
