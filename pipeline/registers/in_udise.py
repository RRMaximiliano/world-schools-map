"""India: UDISE+ 'Basic Details of Schools', the India Data Portal copy (about 2021-22).

The file has one row per school with its UDISE+ code, management, school category and coordinates. The portal's
export read the code as a number, so codes from states 01 to 09 lost their leading zero (10 digits instead of 11);
build() restores it so source_id is the official 11-character UDISE+ code.
"""
from __future__ import annotations

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = ("https://ckandev.indiadataportal.com/dataset/f1b2fdba-3b56-47ca-bfc6-819fc64b712a/resource/"
       "457fddf1-982f-4c85-855d-5095578accc1/download/basic-details-of-schools.csv")
CSV = "basic-details-of-schools.csv"

META = {
    "source": "in_udise",
    "country_iso3": "IND",
    "name": "UDISE+ Basic Details of Schools (India Data Portal copy)",
    "publisher": "India Data Portal (ISB Bharti Institute of Public Policy), from UDISE+, Ministry of Education",
    "url": "https://ckandev.indiadataportal.com/dataset/udise/resource/457fddf1-982f-4c85-855d-5095578accc1",
    "download_urls": [URL],
    "licence": "ODC-BY",
    "licence_url": "http://www.opendefinition.org/licenses/odc-by",
    "reference_year": 2022,
    "notes": ("All operational recognised and unrecognised schools in UDISE+ for about 2021-22, every one with "
              "coordinates; the file has no pre-primary-only category, so nothing is dropped for scope. It is a "
              "third-party copy on a development server that is not refreshed, and recognised madrasas cannot be "
              "split into aided and unaided."),
}

# Rough bounding box of India (lon_min, lon_max, lat_min, lat_max).
BBOX = (68.0, 98.0, 6.0, 37.5)

# school_category -> level. Upper primary (classes 6-8), secondary and higher secondary count as secondary;
# a category that also has primary classes is multiple.
LEVELS = {
    "Primary": "primary",
    "Primary with Upper Primary": "multiple",
    "Pri. Upper Pri. and Secondary Only": "multiple",
    "Pri. with Upper Pri. Sec. and H.Sec.": "multiple",
    "Upper Primary only": "secondary",
    "Upper Pri. and Secondary": "secondary",
    "Upper Pri. Secondary and Higher Sec": "secondary",
    "Secondary Only": "secondary",
    "Secondary with Higher Secondary": "secondary",
    "Higher Secondary only/Jr. College": "secondary",
}
IN_SCOPE_STATUS = {"Operational"}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / CSV, refresh=refresh,
                 note="UDISE+ basic details of schools, India Data Portal copy (CSV)")


def build(log: DropLog) -> dict:
    src = META["source"]
    con = duckdb.connect()
    path = raw_dir(META) / CSV
    con.execute(f"""CREATE OR REPLACE TABLE raw AS
        SELECT CASE WHEN regexp_full_match(udise_school_code, '[0-9]{{10}}') THEN '0' || udise_school_code
                    ELSE udise_school_code END AS code, *
        FROM read_csv('{path}', header = true, all_varchar = true)""")
    n_raw, n_codes = con.execute("SELECT count(*), count(DISTINCT code) FROM raw").fetchone()
    assert n_raw == n_codes, f"{src}: UDISE+ codes are not unique after restoring leading zeros"

    # Scope: closed units and categories outside primary and secondary (none of either in this vintage).
    for sid, cat, status in con.execute("""SELECT code, school_category, status FROM raw
            WHERE status IS NULL OR status NOT IN (SELECT unnest($s))
               OR school_category IS NULL OR school_category NOT IN (SELECT unnest($k)) ORDER BY code""",
                                        {"s": sorted(IN_SCOPE_STATUS), "k": sorted(LEVELS)}).fetchall():
        if status not in IN_SCOPE_STATUS:
            log.add(src, sid, "register_not_operational", f"status={status}")
        else:
            log.add(src, sid, "register_out_of_scope", f"category={cat}")
    con.execute("""CREATE OR REPLACE TABLE s AS
        SELECT code, school_name, management, school_category,
               try_cast(latitude AS DOUBLE) AS lat, try_cast(longitude AS DOUBLE) AS lon
        FROM raw WHERE status IN (SELECT unnest($s)) AND school_category IN (SELECT unnest($k))""",
                {"s": sorted(IN_SCOPE_STATUS), "k": sorted(LEVELS)})

    # Coordinates outside India (missing or (0, 0) points are left to write_points).
    lon0, lon1, lat0, lat1 = BBOX
    outside = f"""lat IS NOT NULL AND lon IS NOT NULL AND NOT (abs(lat) < 1e-6 AND abs(lon) < 1e-6)
        AND NOT (lon BETWEEN {lon0} AND {lon1} AND lat BETWEEN {lat0} AND {lat1})"""
    for sid, lat, lon in con.execute(f"SELECT code, lat, lon FROM s WHERE {outside} ORDER BY 1").fetchall():
        log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
    con.execute(f"CREATE OR REPLACE TABLE s AS SELECT * FROM s WHERE NOT ({outside})")

    # Management through the crosswalk; unmapped values become unknown and are flagged once per value.
    xw = load_crosswalk(src)
    con.execute("CREATE OR REPLACE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    for value, n in con.execute("""SELECT coalesce(management, 'NULL'), count(*) FROM s
            WHERE management IS NULL OR management NOT IN (SELECT value FROM xw) GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, value, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")

    con.execute("CREATE OR REPLACE TABLE lv (category VARCHAR, level VARCHAR)")
    con.executemany("INSERT INTO lv VALUES (?, ?)", sorted(LEVELS.items()))
    con.execute(f"""CREATE OR REPLACE TABLE reg AS
        SELECT '{src}' AS source, s.code AS source_id, '{META['country_iso3']}' AS country_iso3,
               s.lat::DOUBLE AS lat, s.lon::DOUBLE AS lon, lv.level, s.management AS mgmt_type_raw,
               coalesce(xw.mgmt_type, 'unknown') AS mgmt_type, {META['reference_year']}::INTEGER AS year,
               nullif(trim(s.school_name), '') AS name, coalesce(xw.grp, 'unknown') AS "group"
        FROM s
        JOIN lv ON s.school_category = lv.category
        LEFT JOIN xw ON s.management = xw.value
        ORDER BY source_id""")
    con.execute("SET threads = 1")  # single-threaded parquet write gives byte-identical files on rerun
    return write_points(con, "reg", META, log)
