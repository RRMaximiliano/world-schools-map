"""Kazakhstan: Ministry of Education school register from Smart Data Ukimet."""
from __future__ import annotations

from urllib.parse import quote

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = "https://s3.sdu.gov.kz/magda-datasets/schools_reestr/" + quote(
    "Реестр организаций среднего образования (школ) Республики Казахстан.csv"
)
FILENAME = "schools_reestr_2026-10-25.csv"

META = {
    "source": "kz_nobd",
    "country_iso3": "KAZ",
    "name": "Register of secondary education organisations",
    "publisher": "Ministry of Education (NOBD), via Smart Data Ukimet / Ashyq Data",
    "url": "https://ashyq.data.gov.kz/dataset/magda-ds-6a9e960b-dbf2-45ce-8fd6-c25b31023501/details?lang=ru",
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "notes": ("November 2026 NOBD export. The general, specialised and special school categories are kept. "
              "Operating status and official institution names screen out inactive entries, after-hours "
              "schools and support centres. The location pair (48, 68), repeated across unrelated regions, "
              "is a placeholder. The file does not report grade spans."),
}

BBOX = (46.40, 87.40, 40.50, 55.50)
SCHOOL_TYPES = (
    "Организации среднего образования(начального, основного среднего и общего среднего)",
    "Специализированные организации образования",
    "Специальные организации образования",
)


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILENAME, refresh=refresh,
                 note="NOBD schools registry published 25 October 2026, loaded 29 November 2026")


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE raw AS
            SELECT trim(school_id) AS sid,
                   coalesce(nullif(trim(name_short_kk), ''), nullif(trim(name_full_kk), ''),
                            nullif(trim(name_short_ru), ''), nullif(trim(name_full_ru), '')) AS name,
                   lower(concat_ws(' ', name_short_ru, name_full_ru, name_short_kk, name_full_kk)) AS labels,
                   trim(ownership_form_code) AS ownership,
                   trim(org_type) AS org_type, nullif(trim(status), '') AS status,
                   try_cast(latitude AS DOUBLE) AS lat, try_cast(longitude AS DOUBLE) AS lon
            FROM read_csv(?, header=true, all_varchar=true)
        """, [str(raw_dir(META) / FILENAME)])
        assert con.execute("SELECT count(*) FROM raw WHERE sid IS NULL OR sid = ''").fetchone()[0] == 0
        lon_min, lon_max, lat_min, lat_max = BBOX
        con.execute("""
            CREATE TABLE scoped AS
            SELECT *, CASE
                WHEN status IN ('приостановлена', 'на стадии ликвидации', 'без лицензии')
                    THEN 'register_inactive'
                WHEN org_type IS NULL OR NOT list_contains(?, org_type)
                    OR regexp_matches(labels, 'вечерняя|кешкі|центр поддержки детей|кабинет.*коррекции')
                    THEN 'register_out_of_scope'
                WHEN lat = 48 AND lon = 68 THEN 'register_placeholder_coordinates'
                WHEN lat IS NULL OR lon IS NULL OR NOT isfinite(lat) OR NOT isfinite(lon)
                    OR (abs(lat) < 1e-6 AND abs(lon) < 1e-6) THEN 'register_invalid_or_missing_coordinates'
                WHEN lon NOT BETWEEN ? AND ? OR lat NOT BETWEEN ? AND ?
                    THEN 'register_coordinates_outside_country'
                END AS reason
            FROM raw
        """, [list(SCHOOL_TYPES), lon_min, lon_max, lat_min, lat_max])
        for sid, reason, detail in con.execute("""
            SELECT sid, reason, concat_ws(' / ', status, org_type, name, concat_ws(',', lat, lon))
            FROM scoped WHERE reason IS NOT NULL ORDER BY sid
        """).fetchall():
            log.add(source, sid, reason, detail)
        for sid, status in con.execute("""
            SELECT sid, status FROM scoped WHERE reason IS NULL
                AND status IS DISTINCT FROM 'функционирует' ORDER BY sid
        """).fetchall():
            log.add(source, sid, "register_unverified_status_flag", str(status))

        con.execute("CREATE TABLE types (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
        con.executemany("INSERT INTO types VALUES (?, ?, ?)",
                        [(key, row["mgmt_type"], row["group"]) for key, row in sorted(crosswalk.items())])
        for value, count in con.execute("""
            SELECT coalesce(ownership, 'NULL'), count(*) FROM scoped
            WHERE reason IS NULL AND NOT EXISTS (SELECT 1 FROM types WHERE value = ownership)
            GROUP BY 1 ORDER BY 1
        """).fetchall():
            log.add(source, value, "register_unmapped_management_value_flag", f"{count} schools")
        con.execute("""
            CREATE TABLE reg AS
            SELECT ? AS source, sid AS source_id, ? AS country_iso3, lat, lon,
                   'unknown' AS level, ownership AS mgmt_type_raw, coalesce(mgmt_type, 'unknown') AS mgmt_type,
                   ?::INTEGER AS year, name, coalesce(grp, 'unknown') AS "group"
            FROM scoped LEFT JOIN types ON ownership = value WHERE reason IS NULL
        """, [source, META["country_iso3"], META["reference_year"]])
        return write_points(con, "reg", META, log)
