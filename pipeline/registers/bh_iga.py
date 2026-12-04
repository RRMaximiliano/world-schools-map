"""Bahrain: iGA's public and private school location files."""
from __future__ import annotations

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

BASE = "https://www.data.gov.bh/api/explore/v2.1/catalog/datasets/"
SECTORS = ("public", "private")
URLS = {sector: f"{BASE}geographical-locations-of-{sector}-schools/exports/csv" for sector in SECTORS}

META = {
    "source": "bh_iga",
    "country_iso3": "BHR",
    "name": "Geographical Locations of Public and Private Schools",
    "publisher": "Information & eGovernment Authority (iGA), Bahrain, GIS Department",
    "url": "https://www.data.gov.bh/pages/data-by-location/",
    "download_urls": list(URLS.values()),
    "licence": "Bahrain Open Government Data License",
    "licence_url": "https://www.data.gov.bh/pages/terms-and-conditions/",
    "reference_year": 2026,
    "coverage": "schools listed in the April 2026 iGA location catalogue",
    "notes": ("April 2026 portal snapshots. X Longitude and Y Latitude agree with the Location field in both "
              "exports. School names with explicit stages identify level; the dataset provides no grade-span "
              "or private-school funding field."),
}

BBOX = (50.35, 50.82, 25.79, 26.33)


def fetch(refresh: bool) -> None:
    for sector, url in URLS.items():
        common.fetch(url, raw_dir(META) / f"{sector}_schools_2026-04.csv", refresh=refresh,
                     note=f"iGA geographical locations of {sector} schools, April 2026 portal snapshot")


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE schools AS
            SELECT sector || ':' || trim(n) AS sid, trim(name) AS name, trim(subtype) AS subtype,
                   try_cast(x_longitude AS DOUBLE) AS lon, try_cast(y_latitude AS DOUBLE) AS lat
            FROM (
                SELECT *, 'public' AS sector FROM read_csv(?, delim=';', header=true, all_varchar=true)
                UNION ALL BY NAME
                SELECT *, 'private' AS sector FROM read_csv(?, delim=';', header=true, all_varchar=true)
            )
        """, [str(raw_dir(META) / f"{s}_schools_2026-04.csv") for s in SECTORS])
        lon_min, lon_max, lat_min, lat_max = BBOX
        con.execute("""
            CREATE TABLE scoped AS
            SELECT *, CASE
                WHEN regexp_matches(upper(name), 'KINDERGARTEN|NURSERY|ADULT EDUCATION')
                    THEN 'register_out_of_scope'
                WHEN lon IS NOT NULL AND lat IS NOT NULL AND (lat <> 0 OR lon <> 0)
                    AND NOT (lon BETWEEN ? AND ? AND lat BETWEEN ? AND ?)
                    THEN 'register_coordinates_outside_country'
                END AS reason
            FROM schools
        """, [lon_min, lon_max, lat_min, lat_max])
        for sid, reason, name in con.execute("""
            SELECT sid, reason, name FROM scoped WHERE reason IS NOT NULL ORDER BY sid
        """).fetchall():
            log.add(source, sid, reason, name)

        con.execute("CREATE TABLE types (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
        con.executemany("INSERT INTO types VALUES (?, ?, ?)",
                        [(key, row["mgmt_type"], row["group"]) for key, row in sorted(crosswalk.items())])
        for value, count in con.execute("""
            SELECT coalesce(subtype, 'NULL'), count(*) FROM scoped
            WHERE reason IS NULL AND NOT EXISTS (SELECT 1 FROM types WHERE subtype = value)
            GROUP BY 1 ORDER BY 1
        """).fetchall():
            log.add(source, value, "register_unmapped_management_value_flag", f"{count} schools")
        con.execute("""
            CREATE TABLE reg AS
            SELECT ? AS source, sid AS source_id, ? AS country_iso3, lat, lon,
                   CASE WHEN contains(name, 'PRIMARY') AND regexp_matches(name, 'INTERMEDIATE|SECONDARY')
                            THEN 'multiple'
                        WHEN contains(name, 'PRIMARY') THEN 'primary'
                        WHEN regexp_matches(name, 'INTERMEDIATE|SECONDARY') THEN 'secondary'
                        ELSE 'unknown' END AS level,
                   subtype AS mgmt_type_raw, coalesce(mgmt_type, 'unknown') AS mgmt_type,
                   ?::INTEGER AS year, nullif(name, '') AS name, coalesce(grp, 'unknown') AS "group"
            FROM scoped LEFT JOIN types ON subtype = value WHERE reason IS NULL
        """, [source, META["country_iso3"], META["reference_year"]])
        return write_points(con, "reg", META, log)
