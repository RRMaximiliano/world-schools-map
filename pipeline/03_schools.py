"""Layer B, step 1: OpenStreetMap school points in the common schema, deduplicated.

Estimand (Layer B): among mapped schools whose management type is known, the share that are private. Not the share
of students, and not the share of all schools: schools without an operator:type tag are 'unknown' and are never
imputed.

Steps
1. Read QLever exports (one row per OSM node/way/relation tagged amenity=school; ways and relations as centroids).
2. Reconcile with the full ID lists: features QLever holds without a geometry are logged and dropped.
3. Drop rows with invalid coordinates (out of range, or exactly 0,0) or a repeated OSM ID (logged). Flag rows
   with latitude equal to longitude (kept).
4. Classify operator:type with pipeline/crosswalks/osm_operator_type.csv (normalised: lower case, spaces, dots and
   hyphens to '_'). Values not in the crosswalk -> 'unknown', logged as flags with their counts.
5. Assign a country: Natural Earth 1:10m polygon containing the point, else nearest within 0.1 degrees; else none
   (kept, flagged).
6. Within-OSM duplicates: the same school is often mapped twice, as a node and as an area. Two records are duplicates
   when their normalised names are equal and non-empty and they lie within DEDUP_RADIUS_M metres. The record kept is
   the area (relation, then way, then node), then the lowest OSM ID. If the kept record has no operator:type and the
   dropped duplicate has one, the kept record takes it (same school, logged as a merge).

Outputs data/processed/schools_osm.parquet   common schema + extras, one row per deduplicated OSM school (not in git);
                                             03b_registers.py combines it with official registers into schools.parquet
        data/processed/stats_schools.json
        data/processed/operator_type_values.csv  every raw operator:type value, its class and count
        data/logs/drops_schools.csv
"""
from __future__ import annotations

import csv
import json

import duckdb
import numpy as np

from common import CROSSWALKS, PROCESSED, RAW, DropLog, write_json
from geo import assign_country, load_ne

DEDUP_RADIUS_M = 250
SOURCE = "osm"


def snapshot() -> tuple[str, int]:
    name = json.loads((RAW / "osm" / "qlever_stats.json").read_text())["name-index"]
    # e.g. "... planet-260921.osm.pbf ..." -> 2026-09-21
    import re
    m = re.search(r"planet-(\d{2})(\d{2})(\d{2})\.osm\.pbf", name)
    assert m, f"cannot parse planet date from {name!r}"
    date = f"20{m[1]}-{m[2]}-{m[3]}"
    return date, int(date[:4])


def main() -> None:
    log = DropLog("schools")
    snap_date, snap_year = snapshot()
    con = duckdb.connect()
    con.execute("SET threads TO 4")

    # 1. Read exports. TSV literals arrive quoted ("..."); strip quotes and unescape.
    parts = []
    for et in ("node", "way", "relation"):
        parts.append(f"""SELECT '{et}' AS etype, * FROM read_csv('{RAW / 'osm' / f'schools_{et}.tsv'}', delim='\t',
            header=true, quote='', escape='', all_varchar=true, columns={{'s':'VARCHAR','lat':'VARCHAR','lon':'VARCHAR',
            'optype':'VARCHAR','isced':'VARCHAR','school':'VARCHAR','name':'VARCHAR','operator':'VARCHAR'}})""")
    con.execute("CREATE MACRO unq(x) AS CASE WHEN x IS NULL OR x = '' THEN NULL ELSE "
                "replace(replace(regexp_replace(x, '^\"(.*)\"(\\^\\^<[^>]*>|@[a-z-]+)?$', '\\1'), '\\\"', '\"'), '\\\\', '\\') END")
    con.execute(f"""CREATE TABLE raw AS
        SELECT etype, regexp_extract(s, '/(node|way|relation)/([0-9]+)>', 2)::BIGINT AS osm_id,
               etype || '/' || regexp_extract(s, '/(node|way|relation)/([0-9]+)>', 2) AS source_id,
               TRY_CAST(unq(lat) AS DOUBLE) AS lat, TRY_CAST(unq(lon) AS DOUBLE) AS lon,
               unq(optype) AS optype, unq(isced) AS isced, unq(school) AS school_tag, unq(name) AS name,
               unq(operator) AS operator
        FROM ({' UNION ALL '.join(parts)})""")
    n_raw = con.execute("SELECT count(*) FROM raw").fetchone()[0]

    # 2. Reconcile with ID lists.
    ids = " UNION ALL ".join(
        f"SELECT '{et}/' || regexp_extract(column0, '/{et}/([0-9]+)>', 1) AS source_id FROM read_csv('{RAW / 'osm' / f'ids_{et}.tsv'}', "
        "delim='\t', header=false, skip=1, quote='', escape='', all_varchar=true)" for et in ("node", "way", "relation"))
    con.execute(f"CREATE TABLE ids AS {ids}")
    n_ids = con.execute("SELECT count(*) FROM ids").fetchone()[0]
    nogeom = con.execute("SELECT source_id FROM ids WHERE source_id NOT IN (SELECT source_id FROM raw) ORDER BY 1").fetchall()
    for (sid,) in nogeom:
        log.add(SOURCE, sid, "no_geometry_in_qlever", "amenity=school feature with no geometry in the QLever index")
    extra = con.execute("SELECT count(*) FROM raw WHERE source_id NOT IN (SELECT source_id FROM ids)").fetchone()[0]
    assert extra == 0, f"{extra} exported rows not in the ID list"

    # 3. Invalid coordinates and repeated IDs.
    bad = con.execute("""SELECT source_id, coalesce(lat::VARCHAR,'NULL') || ',' || coalesce(lon::VARCHAR,'NULL') FROM raw
        WHERE lat IS NULL OR lon IS NULL OR NOT isfinite(lat) OR NOT isfinite(lon)
           OR lat < -90 OR lat > 90 OR lon < -180 OR lon > 180
           OR (abs(lat) < 1e-6 AND abs(lon) < 1e-6) ORDER BY 1""").fetchall()
    for sid, d in bad:
        log.add(SOURCE, sid, "invalid_coordinates", d)
    con.execute("""CREATE TABLE pts AS SELECT * FROM raw WHERE lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180
        AND isfinite(lat) AND isfinite(lon) AND NOT (abs(lat) < 1e-6 AND abs(lon) < 1e-6)""")
    # Kept but flagged: latitude equal to longitude, a common data-entry error in OSM (the point lands elsewhere).
    for sid, la in con.execute("SELECT source_id, lat FROM pts WHERE abs(lat - lon) < 1e-5 ORDER BY 1").fetchall():
        log.add(SOURCE, sid, "suspicious_lat_equals_lon_flag", f"lat = lon = {la:.5f}; kept as mapped")
    dups = con.execute("""SELECT source_id, count(*) FROM pts GROUP BY 1 HAVING count(*) > 1 ORDER BY 1""").fetchall()
    for sid, n in dups:
        log.add(SOURCE, sid, "repeated_source_id", f"{n} rows (multi-valued tag); kept the first by sort order")
    con.execute("""CREATE OR REPLACE TABLE pts AS SELECT * FROM pts
        QUALIFY row_number() OVER (PARTITION BY source_id ORDER BY optype NULLS LAST, isced, school_tag, name, operator) = 1""")

    # 4. Crosswalk.
    con.execute(f"""CREATE TABLE xw AS SELECT * FROM read_csv('{CROSSWALKS / 'osm_operator_type.csv'}', header=true,
        all_varchar=true)""")
    con.execute(r"""CREATE MACRO normv(x) AS regexp_replace(lower(trim(x)), '[\s\-\.]+', '_', 'g')""")
    con.execute("""CREATE OR REPLACE TABLE pts AS
        SELECT p.*, normv(p.optype) AS optype_norm,
               CASE WHEN p.optype IS NULL THEN 'unknown' ELSE coalesce(x.mgmt_type, 'unknown') END AS mgmt_type,
               CASE WHEN p.optype IS NULL THEN 'untagged' ELSE coalesce(x.osm_group, 'unmapped') END AS osm_group
        FROM pts p LEFT JOIN xw x ON normv(p.optype) = x.value""")
    unm = con.execute("""SELECT optype_norm, count(*) FROM pts WHERE osm_group = 'unmapped' GROUP BY 1 ORDER BY 2 DESC, 1""").fetchall()
    for v, n in unm:
        log.add(SOURCE, f"operator:type={v}", "unmapped_operator_type_value_flag",
                f"{n} schools kept as unknown; add to pipeline/crosswalks/osm_operator_type.csv to classify")
    with open(PROCESSED / "operator_type_values.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["value_normalized", "mgmt_type", "osm_group", "n_schools_before_dedup"])
        w.writerows(con.execute("""SELECT optype_norm, mgmt_type, osm_group, count(*) FROM pts WHERE optype IS NOT NULL
            GROUP BY ALL ORDER BY 4 DESC, 1""").fetchall())

    # Level, from isced:level (preferred) or school=*. Kept raw-ish; not used for the first-pass map.
    con.execute(r"""CREATE OR REPLACE TABLE pts AS SELECT *,
        CASE
          WHEN isced IS NOT NULL THEN CASE
            WHEN regexp_full_match(isced, '\s*0\s*') THEN 'pre_primary'
            WHEN regexp_full_match(isced, '\s*1\s*') THEN 'primary'
            WHEN regexp_full_match(isced, '\s*(2|3|2\s*[;,-]\s*3)\s*') THEN 'secondary'
            ELSE 'multiple' END
          WHEN school_tag IS NOT NULL THEN CASE
            WHEN lower(school_tag) IN ('primary','elementary') THEN 'primary'
            WHEN lower(school_tag) IN ('secondary','high','middle','lower_secondary','upper_secondary') THEN 'secondary'
            WHEN lower(school_tag) IN ('kindergarten','preschool','pre_primary') THEN 'pre_primary'
            ELSE 'unknown' END
          ELSE 'unknown' END AS level
        FROM pts""")

    # 5. Countries.
    lat, lon, sid = (con.execute("SELECT lat, lon, source_id FROM pts ORDER BY source_id").fetchnumpy()[k]
                     for k in ("lat", "lon", "source_id"))
    recs, geoms = load_ne("10m")
    iso, method = assign_country(np.asarray(lat), np.asarray(lon), recs, geoms)
    con.register("cty", {"source_id": np.asarray(sid, dtype=object), "country_iso3": iso, "country_method": method})
    con.execute("""CREATE OR REPLACE TABLE pts AS SELECT p.*, nullif(c.country_iso3, '') AS country_iso3, c.country_method
        FROM pts p JOIN cty c USING (source_id)""")
    for s, la, lo in con.execute("SELECT source_id, lat, lon FROM pts WHERE country_method = 'none' ORDER BY 1").fetchall():
        log.add(SOURCE, s, "no_country_match_flag", f"kept without country; {la:.5f},{lo:.5f}")

    # 6. Within-OSM duplicates (same normalised name within DEDUP_RADIUS_M).
    con.execute(r"""CREATE OR REPLACE TABLE pts AS SELECT *,
        nullif(regexp_replace(lower(strip_accents(coalesce(name, ''))), '[^\p{L}\p{N}]+', '', 'g'), '') AS name_norm,
        CASE etype WHEN 'relation' THEN 0 WHEN 'way' THEN 1 ELSE 2 END AS erank,
        floor(lat * 100)::INT AS by, floor(lon * 100)::INT AS bx FROM pts""")
    con.execute(f"""CREATE TABLE pairs AS
        WITH n AS (SELECT source_id, name_norm, erank, osm_id, lat, lon, by, bx, optype, mgmt_type FROM pts WHERE name_norm IS NOT NULL),
        nb AS (SELECT n.*, by + dy AS jy, bx + dx AS jx FROM n, range(-1, 2) t1(dy), range(-1, 2) t2(dx))
        SELECT b.source_id AS drop_id, a.source_id AS keep_id, a.optype AS keep_optype, b.optype AS drop_optype,
               2 * 6371008.8 * asin(sqrt(pow(sin(radians(b.lat - a.lat) / 2), 2) +
                   cos(radians(a.lat)) * cos(radians(b.lat)) * pow(sin(radians(b.lon - a.lon) / 2), 2))) AS dist_m,
               a.erank AS keep_rank, a.osm_id AS keep_osm
        FROM nb a JOIN n b ON a.name_norm = b.name_norm AND a.jy = b.by AND a.jx = b.bx
        WHERE (a.erank, a.osm_id) < (b.erank, b.osm_id)""")
    con.execute(f"DELETE FROM pairs WHERE dist_m > {DEDUP_RADIUS_M}")
    # Best keeper for each dropped record.
    con.execute("""CREATE TABLE dropped AS SELECT * FROM pairs
        QUALIFY row_number() OVER (PARTITION BY drop_id ORDER BY keep_rank, keep_osm, dist_m) = 1""")
    for d, k, dist in con.execute("SELECT drop_id, keep_id, dist_m FROM dropped ORDER BY drop_id").fetchall():
        log.add(SOURCE, d, "duplicate_within_osm", f"same name as {k}, {dist:.0f} m apart; kept {k}")
    # Tag merge: kept record has no operator:type, the duplicate has one, and the kept record survives.
    merges = con.execute("""SELECT d.keep_id, d.drop_id, d.drop_optype FROM dropped d
        WHERE d.keep_optype IS NULL AND d.drop_optype IS NOT NULL AND d.keep_id NOT IN (SELECT drop_id FROM dropped)
        QUALIFY row_number() OVER (PARTITION BY d.keep_id ORDER BY d.drop_id) = 1 ORDER BY 1""").fetchall()
    for k, d, v in merges:
        log.add(SOURCE, k, "operator_type_merged_from_duplicate_flag", f"operator:type={v} taken from {d}")
    con.register("merges", {"keep_id": np.array([m[0] for m in merges], dtype=object),
                            "optype_new": np.array([m[2] for m in merges], dtype=object)})
    con.execute("""CREATE TABLE schools AS
        SELECT p.* REPLACE (coalesce(p.optype, m.optype_new) AS optype),
               m.optype_new IS NOT NULL AS optype_from_duplicate
        FROM pts p LEFT JOIN merges m ON p.source_id = m.keep_id
        WHERE p.source_id NOT IN (SELECT drop_id FROM dropped)""")
    con.execute("""CREATE OR REPLACE TABLE schools AS
        SELECT s.* REPLACE (
                 CASE WHEN s.optype IS NULL THEN 'unknown' ELSE coalesce(x.mgmt_type, 'unknown') END AS mgmt_type,
                 CASE WHEN s.optype IS NULL THEN 'untagged' ELSE coalesce(x.osm_group, 'unmapped') END AS osm_group)
        FROM schools s LEFT JOIN xw x ON normv(s.optype) = x.value""")

    out = PROCESSED / "schools_osm.parquet"
    con.execute(f"""COPY (
        SELECT '{SOURCE}' AS source, source_id, country_iso3, round(lat, 6) AS lat, round(lon, 6) AS lon, level,
               optype AS mgmt_type_raw, mgmt_type, {snap_year} AS year,
               osm_group, etype AS osm_element, name, operator, isced AS isced_level_raw, school_tag AS school_tag_raw,
               country_method, optype_from_duplicate, DATE '{snap_date}' AS snapshot_date
        FROM schools ORDER BY source, source_id) TO '{out}' (FORMAT parquet, COMPRESSION zstd)""")

    q = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
    n_final = q("SELECT count(*) FROM schools")
    stats = {
        "source": "OpenStreetMap amenity=school via QLever", "snapshot_date": snap_date,
        "n_ids_in_qlever": n_ids, "n_rows_exported": n_raw, "n_no_geometry": len(nogeom),
        "n_invalid_coordinates": len(bad), "n_repeated_ids": len(dups),
        "n_duplicates_within_osm": q("SELECT count(*) FROM dropped"),
        "n_operator_type_merged": len(merges),
        "n_schools_deduplicated": n_final,
        "n_no_country": q("SELECT count(*) FROM schools WHERE country_iso3 IS NULL"),
        "n_country_by_nearest": q("SELECT count(*) FROM schools WHERE country_method = 'nearest'"),
        "n_operator_type_tagged": q("SELECT count(*) FROM schools WHERE optype IS NOT NULL"),
        "n_known_type": q("SELECT count(*) FROM schools WHERE mgmt_type <> 'unknown'"),
        "share_known_type": round(q("SELECT avg((mgmt_type <> 'unknown')::INT) FROM schools"), 4),
        "by_mgmt_type": dict(con.execute("SELECT mgmt_type, count(*) FROM schools GROUP BY 1 ORDER BY 2 DESC").fetchall()),
        "by_osm_group": dict(con.execute("SELECT osm_group, count(*) FROM schools GROUP BY 1 ORDER BY 2 DESC").fetchall()),
        "by_level": dict(con.execute("SELECT level, count(*) FROM schools GROUP BY 1 ORDER BY 2 DESC").fetchall()),
        "by_element": dict(con.execute("SELECT etype, count(*) FROM schools GROUP BY 1 ORDER BY 2 DESC").fetchall()),
        "dedup_radius_m": DEDUP_RADIUS_M,
    }
    known = stats["n_known_type"]
    priv = q("SELECT count(*) FROM schools WHERE mgmt_type LIKE 'private%'")
    stats["share_private_among_known_broad"] = round(priv / known, 4)
    stats["share_private_among_known_narrow"] = round(q("SELECT count(*) FROM schools WHERE osm_group = 'private'") / known, 4)
    write_json(stats, PROCESSED / "stats_schools.json")
    log.write()
    print(json.dumps(stats, indent=1))


if __name__ == "__main__":
    main()
