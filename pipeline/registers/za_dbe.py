"""South African DBE national school masterlist, quarter 3 of 2025."""
from __future__ import annotations

import duckdb
from openpyxl import load_workbook

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = ("https://www.education.gov.za/LinkClick.aspx?fileticket=cF64WfdfGD0%3d"
       "&tabid=466&portalid=0&mid=14616&forcedownload=true")
FILE = "ordinary_q3_2025.xlsx"

META = {
    "source": "za_dbe",
    "country_iso3": "ZAF",
    "name": "National EMIS school masterlist, Q3 2025",
    "publisher": "South Africa Department of Basic Education",
    "url": "https://www.education.gov.za/Programmes/EMIS/EMISDownloads.aspx",
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2025,
    "notes": ("The National workbook includes the special-needs centres also published as a separate download. "
              "Independent is the DBE sector label and does not distinguish subsidised from unaided schools. "
              "Corrects reversed Eastern Cape coordinates and decimal-point loss in the Northern Cape, "
              "Western Cape and Limpopo, using province bounds."),
}

PHASES = {
    "PRIMARY SCHOOL": "primary",
    "INTERMEDIATE SCHOOL": "primary",
    "SECONDARY SCHOOL": "secondary",
    "COMBINED SCHOOL": "multiple",
    "HOSPITAL SCHOOL": "unknown",
    "SPECIAL NEEDS EDUCATION SCHOOL": "unknown",
    "SCHOOL OF SKILLS": "secondary",
}


# South/west and north/east bounds for recognition of known provincial export errors.
PROVINCE_BOUNDS = {
    "EC": (-34.4, 23.4, -29.8, 31.2),
    "NC": (-32.4, 16.3, -24.6, 25.9),
    "WC": (-35.0, 17.5, -30.0, 25.0),
    "LP": (-25.8, 26.2, -21.9, 32.1),
}


def _restore_decimal(value: float) -> float:
    """Restore two-digit degrees when Excel has parsed a decimal as an integer."""
    if abs(value) < 10000 or not value.is_integer():
        return value
    digits = str(abs(int(value)))
    degrees = float(digits[:2] + "." + digits[2:])
    return -degrees if value < 0 else degrees


def _coordinates(lat, lon, province: str, sid: str, log: DropLog):
    if province not in PROVINCE_BOUNDS:
        return lat, lon
    try:
        y, x = float(lat), float(lon)
    except (ValueError, TypeError):
        return lat, lon

    if province == "EC":
        fixed = (x, y) if y > 0 > x else (y, x)
    elif province == "NC" and y > 0 > x:
        fixed = (_restore_decimal(x), _restore_decimal(y))
    else:
        fixed = (_restore_decimal(y), _restore_decimal(x))

    south, west, north, east = PROVINCE_BOUNDS[province]
    if fixed != (y, x) and south <= fixed[0] <= north and west <= fixed[1] <= east:
        log.add(META["source"], sid, "register_coordinates_repaired_flag", f"{province}: {y},{x} -> {fixed[0]},{fixed[1]}")
        return fixed
    return lat, lon


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, note=META["name"])


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    unknown = {}
    columns = {key: [] for key in ("source_id", "name", "lat", "lon", "level", "raw", "mgmt_type", "grp")}
    workbook = load_workbook(raw_dir(META) / FILE, read_only=True, data_only=True)
    try:
        rows = workbook["National"].values
        header = next(rows)
        fields = ("NatEmis", "Official_Institution_Name", "Status", "Sector", "Phase_PED",
                  "Specialisation", "GIS_Lat", "GIS_Long", "DataYear", "Province")
        indices = [header.index(field) for field in fields]
        for row in rows:
            sid, name, status, raw, phase, specialisation, lat, lon, year, province = (row[i] for i in indices)
            assert sid and year == META["reference_year"], f"{source}: invalid ID or unexpected data year"
            sid = str(sid)
            if str(status).upper() != "OPEN":
                log.add(source, sid, "register_inactive", str(status))
                continue
            if phase not in PHASES or specialisation == "PRE-PRIMARY":
                log.add(source, sid, "register_out_of_scope", f"{phase}; {specialisation}")
                continue
            mapping = crosswalk.get(raw)
            if mapping is None:
                unknown[raw] = unknown.get(raw, 0) + 1
                mapping = {"mgmt_type": "unknown", "group": "unknown"}
            lat, lon = _coordinates(lat, lon, province, sid, log)
            values = (sid, name, lat, lon, PHASES[phase], raw, mapping["mgmt_type"], mapping["group"])
            for column, value in zip(columns.values(), values):
                column.append(None if value is None else str(value))
    finally:
        workbook.close()

    for raw, count in sorted(unknown.items(), key=lambda item: str(item[0])):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} schools; mapped to unknown")
    with duckdb.connect() as con:
        con.execute("""CREATE TABLE reg AS
            SELECT $source AS source, 'ZAF' AS country_iso3, $year::INTEGER AS year,
                   unnest($source_id::VARCHAR[]) AS source_id, unnest($name::VARCHAR[]) AS name,
                   try_cast(unnest($lat::VARCHAR[]) AS DOUBLE) AS lat,
                   try_cast(unnest($lon::VARCHAR[]) AS DOUBLE) AS lon,
                   unnest($level::VARCHAR[]) AS level, unnest($raw::VARCHAR[]) AS mgmt_type_raw,
                   unnest($mgmt_type::VARCHAR[]) AS mgmt_type, unnest($grp::VARCHAR[]) AS "group"
            """, {"source": source, "year": META["reference_year"], **columns})
        outside = """lat IS NOT NULL AND lon IS NOT NULL AND isfinite(lat) AND isfinite(lon)
                     AND (lat <> 0 OR lon <> 0)
                     AND NOT (lon BETWEEN 16 AND 33.5 AND lat BETWEEN -35.1 AND -21.9)"""
        for sid, lat, lon in con.execute(f"SELECT source_id, lat, lon FROM reg WHERE {outside} ORDER BY 1").fetchall():
            log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
        con.execute(f"DELETE FROM reg WHERE {outside}")
        return write_points(con, "reg", META, log)
