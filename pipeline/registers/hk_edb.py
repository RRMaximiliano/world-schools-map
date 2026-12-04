"""Hong Kong EDB School Location and Information, November 2026."""
from __future__ import annotations

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = "https://www.edb.gov.hk/attachment/en/student-parents/sch-info/sch-search/sch-location-info/SCH_LOC_EDB.csv"
FILENAME = "SCH_LOC_EDB_2026-11.csv"

META = {
    "source": "hk_edb",
    "country_iso3": "HKG",
    "name": "School Location and Information",
    "publisher": "Hong Kong Education Bureau (EDB), via DATA.GOV.HK",
    "url": "https://data.gov.hk/en-data/dataset/hk-edb-schinfo-school-location-and-information",
    "download_urls": [URL],
    "licence": "DATA.GOV.HK Terms of Use (attribution)",
    "licence_url": "https://data.gov.hk/en/terms-and-conditions",
    "reference_year": 2026,
    "notes": ("November 2026 register. Registered primary, secondary and special schools are "
              "collapsed to school number and registered premises code. Kindergarten and evening "
              "programme rows are excluded. Finance type informs management; religious affiliation "
              "alone does not identify the managing body."),
}

BBOX = (113.80, 114.45, 22.13, 22.59)


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILENAME, refresh=refresh,
                 note="Hong Kong EDB School Location and Information, November 2026 snapshot")


def build(log: DropLog) -> dict:
    source = META["source"]
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE raw AS
            SELECT trim("SCHOOL NO.") AS id, left(trim("SCHOOL NO."), 10) AS site,
                   lower(trim("SCHOOL LEVEL")) AS level, trim("SESSION") AS session,
                   trim("ENGLISH CATEGORY") AS category, trim("FINANCE TYPE") AS finance,
                   coalesce(nullif(trim("ENGLISH NAME"), ''), nullif(trim("中文名稱"), '')) AS name,
                   try_cast("LATITUDE" AS DOUBLE) AS lat, try_cast("LONGITUDE" AS DOUBLE) AS lon
            FROM read_csv(?, header=true, all_varchar=true)
        """, [str(raw_dir(META) / FILENAME)])
        assert con.execute("SELECT count(*) FROM raw WHERE NOT regexp_full_match(id, '[0-9]{12}') "
                           "OR id IS NULL").fetchone()[0] == 0, "Invalid EDB school number"
        lon_min, lon_max, lat_min, lat_max = BBOX
        con.execute("""
            CREATE TABLE scoped AS
            SELECT *, CASE
                WHEN coalesce(level, '') NOT IN ('primary', 'secondary')
                    OR session = 'EVENING' THEN 'register_out_of_scope'
                WHEN lat IS NULL OR lon IS NULL OR NOT isfinite(lat) OR NOT isfinite(lon)
                    OR (abs(lat) < 1e-6 AND abs(lon) < 1e-6) THEN 'register_invalid_or_missing_coordinates'
                WHEN lon NOT BETWEEN ? AND ? OR lat NOT BETWEEN ? AND ?
                    THEN 'register_coordinates_outside_country'
                END AS reason
            FROM raw
        """, [lon_min, lon_max, lat_min, lat_max])
        for sid, reason, detail in con.execute("""
            SELECT id, reason, CASE WHEN reason = 'register_out_of_scope'
                   THEN concat_ws(' / ', category, session) ELSE concat_ws(',', lat, lon) END AS detail
            FROM scoped WHERE reason IS NOT NULL ORDER BY id, reason, detail
        """).fetchall():
            log.add(source, sid, reason, detail)

        # The 12 digits encode the six-digit school ID, four-digit premises ID and two service digits.
        con.execute("""
            CREATE TABLE sites AS
            SELECT *, row_number() OVER (PARTITION BY site ORDER BY id, name, lat, lon, finance) AS position,
                   count(DISTINCT level) OVER (PARTITION BY site) AS levels
            FROM scoped WHERE reason IS NULL
        """)
        for sid, site in con.execute("SELECT id, site FROM sites WHERE position > 1 ORDER BY id").fetchall():
            log.add(source, sid, "register_collapsed_to_site", site)

        crosswalk = load_crosswalk(source)
        con.execute("CREATE TABLE types (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
        con.executemany("INSERT INTO types VALUES (?, ?, ?)",
                        [(key, row["mgmt_type"], row["group"]) for key, row in sorted(crosswalk.items())])
        for value, count in con.execute("""
            SELECT coalesce(finance, 'NULL'), count(*) FROM sites
            WHERE position = 1 AND NOT EXISTS (SELECT 1 FROM types WHERE value = finance)
            GROUP BY 1 ORDER BY 1
        """).fetchall():
            log.add(source, value, "register_unmapped_management_value_flag", f"{count} schools")
        con.execute("""
            CREATE TABLE reg AS
            SELECT ? AS source, site AS source_id, ? AS country_iso3, lat, lon,
                   CASE WHEN levels > 1 THEN 'multiple' ELSE level END AS level,
                   finance AS mgmt_type_raw, coalesce(mgmt_type, 'unknown') AS mgmt_type,
                   ?::INTEGER AS year, name, coalesce(grp, 'unknown') AS "group"
            FROM sites LEFT JOIN types ON finance = value WHERE position = 1
        """, [source, META["country_iso3"], META["reference_year"]])
        return write_points(con, "reg", META, log)
