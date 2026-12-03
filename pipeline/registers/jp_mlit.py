"""Japan: MLIT National Land Numerical Information, school data (P29), FY2023.

One point per school campus, from the national GeoJSON in P29-23_GML.zip. Fields used: P29_002 school code,
P29_003 school class (code list SchoolClassCd-v2_0), P29_004 name, P29_006 manager (AdminCd), P29_007 closure
(ClosedSchoolCode: 0 not surveyed, 1 open, 2 closed), P29_008 campus (P29_CampusCode: 00 none, 01 main, 02+ others).

Coordinates are JGD2011 (EPSG:6668), an ITRF-based datum that agrees with WGS84 to well under a metre, so they are
used as WGS84 without a transformation. The closure field holds 0, 1 and an undocumented 9 in this release (no 2);
records with 9 are kept and flagged (register_closure_code_9_flag), since the code list does not define 9.
"""
from __future__ import annotations

import duckdb
import numpy as np
import pyogrio.raw
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = "https://nlftp.mlit.go.jp/ksj/gml/data/P29/P29-23/P29-23_GML.zip"
ZIP = "P29-23_GML.zip"
LAYER = "P29-23_GML/P29-23.geojson"

META = {
    "source": "jp_mlit",
    "country_iso3": "JPN",
    "name": "National Land Numerical Information: school data (P29), FY2023",
    "publisher": "Ministry of Land, Infrastructure, Transport and Tourism (MLIT), Japan",
    "url": "https://nlftp.mlit.go.jp/ksj/gml/datalist/KsjTmplt-P29-2023.html",
    "download_urls": [URL],
    "licence": "CC BY 4.0 (cite: 国土数値情報（学校データ）, MLIT)",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2023,
    "notes": ("Elementary, lower and upper secondary, secondary education, compulsory education and special-needs "
              "schools, one point per campus; kindergartens, 認定こども園, universities, junior colleges, 高専, "
              "専修学校 and 各種学校 are dropped, as are schools flagged closed. Private schools (manager 民間) cannot "
              "be split into government-dependent and independent, and the closure field carries an undocumented "
              "value 9 that is kept and flagged."),
}

# Rough bounding box of Japan including remote islands (lon_min, lon_max, lat_min, lat_max).
BBOX = (122.0, 154.5, 20.0, 46.0)

# School class code (P29_003) -> level; codes not listed are out of scope.
LEVELS = {
    "16001": "primary",     # 小学校 elementary school
    "16002": "secondary",   # 中学校 lower secondary school
    "16003": "secondary",   # 中等教育学校 secondary education school (lower + upper)
    "16004": "secondary",   # 高等学校 upper secondary school
    "16012": "unknown",     # 特別支援学校 special-needs school (departments span levels)
    "16014": "multiple",    # 義務教育学校 compulsory education school (grades 1-9)
}
CLASS_NAMES = {
    "16001": "小学校", "16002": "中学校", "16003": "中等教育学校", "16004": "高等学校", "16005": "高等専門学校",
    "16006": "短期大学", "16007": "大学", "16011": "幼稚園", "16012": "特別支援学校",
    "16013": "幼保連携型認定こども園", "16014": "義務教育学校", "16015": "各種学校", "16016": "専修学校",
}
CLOSED = {"2": "休校中"}   # ClosedSchoolCode values that mean closed
FLAGGED_STATUS = "9"       # present in the data, not in the code list


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / ZIP, refresh=refresh,
                 note="MLIT National Land Numerical Information P29 school data FY2023, national GML/GeoJSON zip")


def _read(con: duckdb.DuckDBPyConnection) -> None:
    path = raw_dir(META) / ZIP
    meta, _fids, geom, fields = pyogrio.raw.read(f"/vsizip/{path}/{LAYER}")
    assert str(meta["crs"]) == "EPSG:6668", f"jp_mlit: unexpected CRS {meta['crs']}"
    names = list(meta["fields"])
    pts = shapely.from_wkb(geom)
    cols = {c: np.asarray(fields[names.index(c)], dtype=object)
            for c in ("P29_002", "P29_003", "P29_004", "P29_006", "P29_007", "P29_008")}
    cols["lon"] = np.asarray(shapely.get_x(pts), dtype=np.float64)
    cols["lat"] = np.asarray(shapely.get_y(pts), dtype=np.float64)
    con.execute("""CREATE OR REPLACE TABLE raw AS SELECT P29_002 AS code, P29_003 AS cls, P29_004 AS name,
            P29_006 AS mgr, P29_007 AS status, P29_008 AS campus, lat, lon,
            P29_002 || '|' || P29_008 AS sid FROM cols""")


def build(log: DropLog) -> dict:
    src = META["source"]
    con = duckdb.connect()
    _read(con)
    n_null = con.execute("SELECT count(*) FROM raw WHERE code IS NULL OR campus IS NULL").fetchone()[0]
    assert n_null == 0, f"{src}: {n_null} records without a school or campus code"

    # Scope: school classes outside primary and secondary education.
    for sid, cls in con.execute("SELECT sid, cls FROM raw WHERE cls NOT IN (SELECT unnest($k)) OR cls IS NULL "
                                "ORDER BY sid", {"k": sorted(LEVELS)}).fetchall():
        log.add(src, sid, "register_out_of_scope", f"P29_003={cls} {CLASS_NAMES.get(cls, '(not in code list)')}")
    con.execute("CREATE OR REPLACE TABLE s AS SELECT * FROM raw WHERE cls IN (SELECT unnest($k))",
                {"k": sorted(LEVELS)})

    # Closed schools.
    for sid, st in con.execute("SELECT sid, status FROM s WHERE status IN (SELECT unnest($c)) ORDER BY sid",
                               {"c": sorted(CLOSED)}).fetchall():
        log.add(src, sid, "register_inactive", f"P29_007={st} {CLOSED[st]}")
    con.execute("CREATE OR REPLACE TABLE s AS SELECT * FROM s WHERE coalesce(status, '') NOT IN (SELECT unnest($c))",
                {"c": sorted(CLOSED)})
    for sid, cls in con.execute("SELECT sid, cls FROM s WHERE status = $f ORDER BY sid",
                                {"f": FLAGGED_STATUS}).fetchall():
        log.add(src, sid, "register_closure_code_9_flag",
                f"P29_007=9 (not in ClosedSchoolCode); kept; {CLASS_NAMES[cls]}")

    # Coordinates outside Japan (missing or (0, 0) points are left to write_points).
    lon0, lon1, lat0, lat1 = BBOX
    outside = f"""lat IS NOT NULL AND lon IS NOT NULL AND NOT (abs(lat) < 1e-6 AND abs(lon) < 1e-6)
        AND NOT (lon BETWEEN {lon0} AND {lon1} AND lat BETWEEN {lat0} AND {lat1})"""
    for sid, lat, lon in con.execute(f"SELECT sid, lat, lon FROM s WHERE {outside} ORDER BY 1").fetchall():
        log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
    con.execute(f"CREATE OR REPLACE TABLE s AS SELECT * FROM s WHERE NOT ({outside})")

    # Management through the crosswalk; unmapped values become unknown and are flagged once per value.
    xw = load_crosswalk(src)
    con.execute("CREATE OR REPLACE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    for value, n in con.execute("""SELECT coalesce(mgr, 'NULL'), count(*) FROM s
            WHERE mgr IS NULL OR mgr NOT IN (SELECT value FROM xw) GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, value, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")

    lv = ", ".join(f"('{k}', '{v}')" for k, v in sorted(LEVELS.items()))
    con.execute(f"""CREATE OR REPLACE TABLE reg AS
        SELECT '{src}' AS source, s.sid AS source_id, '{META['country_iso3']}' AS country_iso3,
               s.lat::DOUBLE AS lat, s.lon::DOUBLE AS lon, lv.level, s.mgr AS mgmt_type_raw,
               coalesce(xw.mgmt_type, 'unknown') AS mgmt_type, {META['reference_year']}::INTEGER AS year,
               nullif(trim(s.name), '') AS name, coalesce(xw.grp, 'unknown') AS "group"
        FROM s
        JOIN (VALUES {lv}) AS lv(cls, level) ON s.cls = lv.cls
        LEFT JOIN xw ON s.mgr = xw.value
        ORDER BY source_id""")
    return write_points(con, "reg", META, log)
