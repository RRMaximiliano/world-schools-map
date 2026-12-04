"""Pakistan: Data Darbar's September 2026 copy of provincial public school registers."""
from __future__ import annotations

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = "https://darbar.adaad.org/data/warehouse/schools_pk.parquet"
FILENAME = "schools_pk_2026-09-30.parquet"

META = {
    "source": "pk_darbar",
    "country_iso3": "PAK",
    "public_only": True,   # lists public schools only, or mostly (see DECISIONS.md)
    "name": "Government schools with positions and provenance",
    "publisher": "Provincial education departments and Pakistan Institute of Education, compiled by Data Darbar",
    "url": "https://darbar.adaad.org/datasets/schools-pk/",
    "download_urls": [URL],
    "licence": "CC BY 4.0 (Data Darbar compilation); underlying register terms vary",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2026,
    "coverage": "public schools in Balochistan, settled Khyber Pakhtunkhwa, Punjab and Sindh",
    "notes": ("Third-party copy of provincial government-school registers. Uses reported school coordinates "
              "from Balochistan, settled Khyber Pakhtunkhwa, and Sindh, and 2017 AEPAM school points linked "
              "by Data Darbar to the 2026 Punjab roster. School points from OSM, geocoded approximations "
              "and multilaterated Sindh points are excluded. Blank operating status is common and retained."),
}

BBOX = (60.80, 77.90, 23.55, 37.15)
COORD_METHODS = ("gps_at_source", "kpema_detail", "jsims_mirror", "rsu_pin_confirmed",
                 "historical_school_point_2017")


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILENAME, refresh=refresh,
                 note="Data Darbar government schools release 2026-09-30 (provincial register copy)")


def build(log: DropLog) -> dict:
    source = META["source"]
    public = load_crosswalk(source)["Government roster"]
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE raw AS
            SELECT province || ':' || nullif(trim(school_id), '') AS sid, row_id, trim(name) AS name,
                   CASE WHEN level_std = 'primary' THEN 'primary'
                        WHEN level_std IN ('middle', 'high') THEN 'secondary'
                        ELSE 'unknown' END AS level,
                   lat, lng AS lon, coord_method, coord_precision, coord_review_flags, status
            FROM read_parquet(?)
        """, [str(raw_dir(META) / FILENAME)])
        lon_min, lon_max, lat_min, lat_max = BBOX
        con.execute("""
            CREATE TABLE classified AS
            SELECT *, CASE
                WHEN status IN ('Closed', 'Viable Closed', 'Non-Viable', 'Inaccessible')
                    THEN 'register_inactive'
                WHEN coord_method IS NULL THEN 'register_invalid_or_missing_coordinates'
                WHEN coord_precision IS DISTINCT FROM 'school' OR NOT list_contains(?, coord_method)
                    THEN 'register_no_official_school_point'
                WHEN sid IS NULL OR ends_with(sid, ':0') THEN 'register_missing_school_id'
                WHEN lat IS NULL OR lon IS NULL OR NOT isfinite(lat) OR NOT isfinite(lon)
                    OR (abs(lat) < 1e-6 AND abs(lon) < 1e-6) THEN 'register_invalid_or_missing_coordinates'
                WHEN lon NOT BETWEEN ? AND ? OR lat NOT BETWEEN ? AND ?
                    THEN 'register_coordinates_outside_country'
                END AS reason
            FROM raw
        """, [list(COORD_METHODS), lon_min, lon_max, lat_min, lat_max])
        for sid, reason, detail in con.execute("""
            SELECT coalesce(sid, 'row:' || row_id), reason,
                   concat_ws(' / ', name, status, coord_method, concat_ws(',', lat, lon))
            FROM classified WHERE reason IS NOT NULL ORDER BY row_id
        """).fetchall():
            log.add(source, sid, reason, detail)

        # A reused ID can refer to different schools even at identical coordinates.
        con.execute("""
            CREATE TABLE candidates AS
            SELECT *, count(*) OVER (PARTITION BY sid) AS id_count
            FROM classified WHERE reason IS NULL
        """)
        for sid, name in con.execute("""
            SELECT sid, name FROM candidates WHERE id_count > 1 ORDER BY sid, row_id
        """).fetchall():
            log.add(source, sid, "register_conflicting_school_id", name)
        for sid, flags in con.execute("""
            SELECT sid, coord_review_flags FROM candidates
            WHERE id_count = 1 AND coord_method = 'historical_school_point_2017'
              AND contains(coord_review_flags, ';')
            ORDER BY sid
        """).fetchall():
            log.add(source, sid, "register_historical_coordinate_flag", flags)

        con.execute("""
            CREATE TABLE reg AS
            SELECT ? AS source, sid AS source_id, ? AS country_iso3, lat, lon, level,
                   'Government roster' AS mgmt_type_raw, ? AS mgmt_type,
                   ?::INTEGER AS year, nullif(name, '') AS name, ? AS "group"
            FROM candidates WHERE id_count = 1
        """, [source, META["country_iso3"], public["mgmt_type"], META["reference_year"], public["group"]])
        return write_points(con, "reg", META, log)
