"""Nigeria: GRID3 education facilities (version 2, on HDX).

The shapefile lists every school once per thematic layer it belongs to (a level layer such as primary-schools and
a management layer such as public-schools), so 204,513 rows describe about 103,600 schools. Every copy of a school
carries the same attributes and coordinates; build() keeps one row per school and logs the extra copies.
"""
from __future__ import annotations

import duckdb
import numpy as np
import pyogrio.raw
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = ("https://data.humdata.org/dataset/ec228c18-8edc-4f3c-94c9-a6b946af7229/resource/"
       "1a064a21-ffcf-4fb8-a0a6-5cf811d94664/download/nga_education.zip")
ZIP = "nga_education.zip"
LAYER = "NGA_Education.shp"

META = {
    "source": "ng_grid3",
    "country_iso3": "NGA",
    "name": "GRID3 Nigeria education facilities (version 2)",
    "publisher": "GRID3 Nigeria, on the Humanitarian Data Exchange (HDX)",
    "url": "https://data.humdata.org/dataset/nigeria-education-facilities",
    "download_urls": [URL],
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2020,
    "notes": ("Primary, secondary and mixed schools from GRID3's compiled facility list (field collection plus "
              "NMIS, OSGOF and partner surveys; HDX date 2020, file built November 2021); pre-primary, tertiary "
              "and informal (adult or vocational) facilities are dropped. Category 'Other' is kept with level "
              "unknown, and private schools cannot be split into government-aided and independent."),
}

# Rough bounding box of Nigeria (lon_min, lon_max, lat_min, lat_max).
BBOX = (2.6, 14.7, 4.2, 13.9)

# category -> level; categories not listed here are out of scope.
LEVELS = {"Primary": "primary", "Secondary": "secondary", "Mixed": "multiple", "Other": "unknown"}
OUT_OF_SCOPE_CATEGORIES = {"Pre Primary", "Tertiary"}
OUT_OF_SCOPE_EDUCATION = {"Informal"}  # adult classes, skills and vocational centres


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / ZIP, refresh=refresh,
                 note="GRID3 Nigeria education facilities v2, shapefile (HDX resource NGA_Education.zip)")


def _read(con: duckdb.DuckDBPyConnection) -> None:
    path = raw_dir(META) / ZIP
    meta, _fids, geom, fields = pyogrio.raw.read(f"/vsizip/{path}/{LAYER}")
    names = list(meta["fields"])  # pyogrio returns fields in file order
    pts = shapely.from_wkb(geom)
    cols = {c: np.asarray(fields[names.index(c)], dtype=object)
            for c in ("id", "global_id", "name", "category", "subtype", "management", "education", "layer")}
    cols["lon"] = np.asarray(shapely.get_x(pts), dtype=np.float64)
    cols["lat"] = np.asarray(shapely.get_y(pts), dtype=np.float64)
    con.execute("CREATE OR REPLACE TABLE raw AS SELECT * FROM cols")


def build(log: DropLog) -> dict:
    src = META["source"]
    con = duckdb.connect()
    _read(con)

    # One school per id: copies across layers must agree on everything but the layer name.
    attrs = "global_id, name, category, subtype, management, education, lat, lon"
    clash = con.execute(f"SELECT count(*) FROM (SELECT id FROM raw GROUP BY id "
                        f"HAVING count(DISTINCT ({attrs})) > 1)").fetchone()[0]
    assert clash == 0, f"{src}: {clash} ids whose layer copies disagree"
    for sid, n, layers in con.execute("""SELECT id, count(*), string_agg(layer, '+' ORDER BY layer) FROM raw
            GROUP BY id HAVING count(*) > 1 ORDER BY id""").fetchall():
        log.add(src, sid, "register_listed_in_several_layers", f"{n} copies ({layers}); kept one")
    con.execute(f"""CREATE OR REPLACE TABLE s AS SELECT id, {attrs} FROM raw
        QUALIFY row_number() OVER (PARTITION BY id ORDER BY layer) = 1""")
    gid_dups = con.execute("SELECT count(*) - count(DISTINCT global_id) FROM s").fetchone()[0]
    assert gid_dups == 0, f"{src}: global_id is not unique per school"

    # Scope: drop informal programmes, pre-primary-only and tertiary facilities.
    for sid, cat, edu in con.execute("""SELECT global_id, category, education FROM s
            WHERE education IN (SELECT unnest($e)) OR category IN (SELECT unnest($c))
               OR category IS NULL OR category NOT IN (SELECT unnest($k)) ORDER BY global_id""",
                                     {"e": sorted(OUT_OF_SCOPE_EDUCATION), "c": sorted(OUT_OF_SCOPE_CATEGORIES),
                                      "k": sorted(LEVELS)}).fetchall():
        detail = f"education={edu} (category={cat})" if edu in OUT_OF_SCOPE_EDUCATION else f"category={cat}"
        log.add(src, sid, "register_out_of_scope", detail)
    con.execute("""CREATE OR REPLACE TABLE s AS SELECT * FROM s
        WHERE coalesce(education, '') NOT IN (SELECT unnest($e)) AND category IN (SELECT unnest($k))""",
                {"e": sorted(OUT_OF_SCOPE_EDUCATION), "k": sorted(LEVELS)})

    # Coordinates outside Nigeria (missing or (0, 0) points are left to write_points).
    lon0, lon1, lat0, lat1 = BBOX
    outside = f"""lat IS NOT NULL AND lon IS NOT NULL AND NOT (abs(lat) < 1e-6 AND abs(lon) < 1e-6)
        AND NOT (lon BETWEEN {lon0} AND {lon1} AND lat BETWEEN {lat0} AND {lat1})"""
    for sid, lat, lon in con.execute(f"SELECT global_id, lat, lon FROM s WHERE {outside} ORDER BY 1").fetchall():
        log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
    con.execute(f"CREATE OR REPLACE TABLE s AS SELECT * FROM s WHERE NOT ({outside})")

    # Management through the crosswalk; unmapped values become unknown and are flagged once per value.
    xw = load_crosswalk(src)
    con.execute("CREATE OR REPLACE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    for value, n in con.execute("""SELECT coalesce(management, 'NULL'), count(*) FROM s
            WHERE management IS NULL OR management NOT IN (SELECT value FROM xw) GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, value, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")

    lv = ", ".join(f"('{k}', '{v}')" for k, v in sorted(LEVELS.items()))
    con.execute(f"""CREATE OR REPLACE TABLE reg AS
        SELECT '{src}' AS source, s.global_id AS source_id, '{META['country_iso3']}' AS country_iso3,
               s.lat::DOUBLE AS lat, s.lon::DOUBLE AS lon, lv.level, s.management AS mgmt_type_raw,
               coalesce(xw.mgmt_type, 'unknown') AS mgmt_type, {META['reference_year']}::INTEGER AS year,
               nullif(trim(s.name), '') AS name, coalesce(xw.grp, 'unknown') AS "group"
        FROM s
        JOIN (VALUES {lv}) AS lv(category, level) ON s.category = lv.category
        LEFT JOIN xw ON s.management = xw.value
        ORDER BY source_id""")
    con.execute("SET threads = 1")  # single-threaded parquet write gives byte-identical files on rerun
    return write_points(con, "reg", META, log)
