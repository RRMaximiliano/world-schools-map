"""Philippines: DepEd's SY 2024-2025 list of public schools with coordinates, released under FOI-2026-12-0497.

DepEd's Education Management Information System Division (EMISD) sent the workbook on 2026-12-21 in answer to a
Freedom of Information request. It lists the 47,954 DepEd-managed public schools of SY 2024-2025 from the Learner
Information System, with coordinates from the National School Building Inventory as of 2025-07-07. DepEd keeps no
coordinates for private schools, so the register is public only.

The workbook was released to the project, not published by DepEd, so it is kept locally under data/raw and is neither
committed nor mirrored. When it is absent (as in the monthly refresh), fetch() raises and 03b_registers.py keeps the
previous build of this register.
"""
from __future__ import annotations

from collections import Counter, defaultdict

import duckdb
import openpyxl

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points
from registers._point_rows import coordinate
from registers.ph_deped import REGIONS, admin_codes

FILE = "SY 2024-2025 LIST OF SCHOOLS WITH LONGITUDE & LATITUDE.xlsx"
SHA256 = "4935ed8244427d69d2fd9422cd283c9202cee8eb024a89b1098d0b740629108e"
HEADER_ROW = 8
BBOX = (116.8, 127.2, 4.0, 21.5)
# The workbook writes Region IV-B as MIMAROPA; OCHA's COD-AB v03 predates the Negros Island Region, so the boundary
# check uses the "Old Region" column.
OLD_REGIONS = {**REGIONS, "MIMAROPA": REGIONS["Region IV-B"]}
LEVELS = {
    "Purely ES": "primary", "Purely JHS": "secondary", "Purely SHS": "secondary", "JHS with SHS": "secondary",
    "ES and JHS (K to 10)": "multiple", "All Offering (K to 12)": "multiple",
}
META = {
    "source": "ph_deped_foi",
    "country_iso3": "PHL",
    "public_only": True,   # DepEd holds no coordinates for private schools; ph_deped types private ones
    "name": "DepEd SY 2024-2025 List of Schools with Longitude & Latitude (FOI-2026-12-0497)",
    "publisher": ("Department of Education (DepEd), Planning Service, Education Management Information System "
                  "Division (EMISD)"),
    "url": "https://www.deped.gov.ph/",
    "download_urls": [],
    "licence": "Not stated",
    "licence_url": "",
    "reference_year": 2024,
    "coverage": "public schools, SY 2024-2025",
    "notes": ("Released by DepEd EMISD under Freedom of Information request FOI-2026-12-0497 on 2026-12-21. School "
              "list from the Learner Information System (2025-01-30); coordinates from the National School Building "
              "Inventory (2025-07-07). DepEd has no coordinates for private schools. Points must fall inside the "
              "school's region on OCHA's COD-AB v03 boundaries."),
}


def fetch(refresh: bool) -> None:
    path = raw_dir(META) / FILE
    if not path.exists():
        raise FileNotFoundError(f"{path}: the DepEd FOI workbook is kept locally only; place the file received on "
                                "2026-12-21 there to rebuild this register")
    digest = common.sha256(path)
    if digest != SHA256:
        raise ValueError(f"{path.name}: checksum {digest} does not match the workbook DepEd sent on 2026-12-21")
    if not common.manifest_entry(str(path.relative_to(common.RAW))):
        common.record(path, "FOI-2026-12-0497", note="DepEd EMISD workbook released under FOI, 2026-12-21; local only")


def _decimals(value: float) -> int:
    text = repr(value)
    return len(text.split(".")[1]) if "." in text and not text.endswith(".0") else 0


def build(log: DropLog) -> dict:
    source = META["source"]
    category = load_crosswalk(source)
    book = openpyxl.load_workbook(raw_dir(META) / FILE, read_only=True, data_only=True)
    rows = book.worksheets[0].iter_rows(min_row=HEADER_ROW, values_only=True)
    header = next(rows)
    # Two columns are both called "Remarks"; only the first copy of each name is needed here.
    col = {name: i for i, name in reversed(list(enumerate(header)))}
    records = [r for r in rows if any(v is not None for v in r)]
    book.close()

    candidates = []
    for r in records:
        sid = str(r[col["LIS SCHOOL ID"]])
        school_type, offering = r[col["School Type"]], r[col["Modified COC"]]
        if school_type == "Mobile School(s)/Center(s)":
            log.add(source, sid, "register_out_of_scope", school_type)
            continue
        level = LEVELS.get(offering)
        if level is None:
            log.add(source, sid, "register_out_of_scope", str(offering))
            continue
        lat, lon = coordinate(r[col["Latitude"]]), coordinate(r[col["Longitude"]])
        if lat is None or lon is None or (lat, lon) == (0, 0):
            log.add(source, sid, "register_invalid_or_missing_coordinates",
                    f"{r[col['Latitude']]},{r[col['Longitude']]}")
            continue
        west, east, south, north = BBOX
        if not (west <= lon <= east and south <= lat <= north):
            log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
            continue
        if max(_decimals(lat), _decimals(lon)) <= 1:
            log.add(source, sid, "register_imprecise_geocode", f"{lat},{lon}")
            continue
        candidates.append((sid, r, lat, lon, level))

    codes = admin_codes([c[2] for c in candidates], [c[3] for c in candidates])
    point_counts = Counter((round(c[2], 5), round(c[3], 5)) for c in candidates)
    sites = defaultdict(list)
    for (sid, r, lat, lon, level), code in zip(candidates, codes, strict=True):
        region = r[col["Old Region"]]
        if code is None or OLD_REGIONS.get(region) != code[:4]:
            log.add(source, sid, "register_coordinates_outside_reported_region", f"{region} / {code}")
            continue
        key = (round(lat, 5), round(lon, 5))
        if point_counts[key] >= 3:
            log.add(source, sid, "register_placeholder_coordinates", f"{point_counts[key]} rows at {key}")
            continue
        name = " ".join(str(r[col["School Name"]] or "").split())
        locality = (r[col["Province"]], r[col["Municipality"]], r[col["Barangay"]])
        sites[key].append((sid, name, lat, lon, level, locality, r[col["Sector"]]))

    rows = []
    for key, schools in sorted(sites.items()):
        schools.sort()
        if len({school[5] for school in schools}) > 1:
            for school in schools:
                log.add(source, school[0], "register_placeholder_coordinates", f"Distinct localities at {key}")
            continue
        sid, _, lat, lon, _, _, sector = schools[0]
        levels = {school[4] for school in schools}
        level = levels.pop() if len(levels) == 1 else "multiple"
        for duplicate in schools[1:]:
            log.add(source, duplicate[0], "register_collapsed_to_site", sid)
        name = " / ".join(dict.fromkeys(school[1] for school in schools if school[1]))
        classes = category.get(sector)
        if classes is None:
            log.add(source, sid, "register_unmapped_management_value_flag", str(sector))
            classes = {"mgmt_type": "unknown", "group": "unknown"}
        rows.append({"source_id": sid, "name": name or None, "lat": lat, "lon": lon, "level": level,
                     "mgmt_type_raw": sector, "mgmt_type": classes["mgmt_type"], "group": classes["group"]})

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg AS
            SELECT *, ? AS source, ? AS country_iso3, ?::INTEGER AS year
            FROM (SELECT unnest(?::STRUCT(source_id VARCHAR, name VARCHAR, lat DOUBLE, lon DOUBLE, level VARCHAR,
                mgmt_type_raw VARCHAR, mgmt_type VARCHAR, "group" VARCHAR)[], recursive := true))
        """, [source, META["country_iso3"], META["reference_year"], rows])
        return write_points(con, "reg", META, log)
