"""Official school registers, combined with OpenStreetMap.

1. Every module in pipeline/registers downloads (cached) and builds its register in the common schema.
2. In each register country, every OpenStreetMap school is matched to the nearest register school that is within
   MATCH_NEAR_M metres, or within MATCH_FAR_M metres with a name similarity of at least MATCH_NAME (Jaro-Winkler on
   names folded to lower-case letters and digits). A matched OpenStreetMap school is the same school as the register
   record: it is dropped, logged with the register record it matched, and the register's management type is used.
   OpenStreetMap schools without a match stay on the map; they may be schools the register lacks, or schools the
   match missed (a different name and position over MATCH_NEAR_M apart).
3. Where a matched OpenStreetMap school carried an operator:type tag, its class is compared with the register's
   (public against non-state). That agreement rate is a check on OpenStreetMap tags in countries with no register.
4. Where the register has no type for a school but the matched OpenStreetMap school has one, the register record keeps
   the OpenStreetMap type (logged as register_type_from_osm_flag and marked in mgmt_type_raw).
5. Coordinate-free registers match by name within the same administrative area. Approximate registers also add
   unmatched records at generated positions inside that area.

Inputs  data/processed/schools_osm.parquet, pipeline/registers/*.py, pipeline/crosswalks/<source>.csv
Outputs data/processed/schools.parquet        the combined school table every later step reads (not in git)
        data/interim/registers/<source>.parquet
        data/processed/stats_registers.json
        data/logs/drops_registers.csv  register drops (out of scope, inactive, bad coordinates, ...)
        data/logs/drops_matching.csv   one row per OpenStreetMap school matched to a register record
"""
from __future__ import annotations

import argparse
import json
import math
from collections import Counter

import duckdb

from common import INTERIM, PROCESSED, DropLog, manifest_entry, write_json
from registers import modules, out_path

MATCH_NEAR_M = 75
MATCH_FAR_M = 400
MATCH_NAME = 0.88
# Tier 2, for OpenStreetMap schools tier 1 leaves unmatched: probable duplicates. Chosen on 2026-12-03 by checking
# agreement with OpenStreetMap type tags (97.2% for 250 m / 0.80, 97.8% for 600 m / 0.92, 93% for unnamed within 100 m).
TIER2 = {"near_m": 250, "near_name": 0.80, "far_m": 600, "far_name": 0.92, "unnamed_m": 100}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="re-download every register")
    a = ap.parse_args()

    reg_log, match_log = DropLog("registers", compress=True), DropLog("matching", compress=True)
    stats: dict = {"match_rule": {"near_m": MATCH_NEAR_M, "far_m": MATCH_FAR_M, "name_similarity": MATCH_NAME, "tier2": TIER2},
                   "sources": {}}
    metas, coordinate_free = [], []
    # The previous build's register stats; with data/interim/registers/<source>.parquet (restored from the release in
    # the monthly refresh) they let a refresh keep a point register whose server cannot be reached.
    prev_path = PROCESSED / "stats_registers.json"
    prev = json.loads(prev_path.read_text())["sources"] if prev_path.exists() else {}
    for m in modules():
        meta = m.META
        print(f"== register {meta['source']} ({meta['country_iso3']})", flush=True)
        try:
            m.fetch(a.refresh)
            st = m.build(reg_log)
        except Exception as e:  # noqa: BLE001
            # Only a refresh may go on without a register: its download failed and no earlier copy exists (common.fetch
            # keeps the earlier copy when there is one). The drop log names it and tools/refresh_gate.py stops the
            # build from being published if the loss matters. A normal run still stops here.
            if not a.refresh:
                raise
            src, why = meta["source"], f"{type(e).__name__}: {str(e)[:200]}"
            p = prev.get(src)
            if p and meta.get("kind") not in {"type_only", "approximate"} and out_path(src).exists():
                # A point register's previous build is self-contained, so the refresh keeps it and says so. (Type-only
                # and approximate registers also need their boundary files, so they are skipped instead.)
                print(f"   PREVIOUS BUILD KEPT: {why}", flush=True)
                reg_log.add(src, src, "register_previous_build_kept_flag", why)
                from common import _log_refresh_failure
                _log_refresh_failure(out_path(src), meta.get("url", ""), e, retrieved=p.get("retrieved", ""))
                # Count the rows of the parquet actually kept, not the previous stats, in case the two differ.
                n_kept = duckdb.sql(f"SELECT count(*) FROM '{out_path(src)}'").fetchone()[0]
                stats["sources"][src] = {"meta": meta, "build": {**p["build"], "n_schools": n_kept},
                                         "retrieved": p.get("retrieved", ""), "stale": True}
                metas.append(meta)
                continue
            print(f"   SKIPPED: {why}", flush=True)
            reg_log.add(src, src, "register_skipped_fetch_failed", why)
            continue
        retrieved = sorted({v.get("retrieved_utc", "")[:10] for k, v in
                            ((k, manifest_entry(k)) for k in _manifest_keys(meta["source"])) if v})
        stats["sources"][meta["source"]] = {"meta": meta, "build": st, "retrieved": retrieved[-1] if retrieved else ""}
        if meta.get("kind") in {"type_only", "approximate"}:
            coordinate_free.append(m)
        else:
            metas.append(meta)
        print(f"   {st['n_schools']:,} schools", flush=True)

    con = duckdb.connect()
    con.execute("SET threads TO 4")
    con.execute(f"CREATE TABLE osm AS SELECT * FROM '{PROCESSED / 'schools_osm.parquet'}'")
    parts = " UNION ALL ".join(f"SELECT * FROM '{out_path(me['source'])}'" for me in metas)
    con.execute(f"CREATE TABLE reg AS {parts}" if parts else
                'CREATE TABLE reg AS SELECT *, osm_group AS "group" FROM osm WHERE false')

    norm = r"nullif(regexp_replace(lower(strip_accents(coalesce({x}, ''))), '[^\p{{L}}\p{{N}}]+', '', 'g'), '')"
    con.execute(f"""CREATE TABLE o AS SELECT source_id, country_iso3 AS iso, lat, lon, mgmt_type,
            {norm.format(x='name')} AS nn, floor(lat * 200)::INT AS gy, floor(lon * 200)::INT AS gx
        FROM osm WHERE country_iso3 IN (SELECT DISTINCT country_iso3 FROM reg)""")
    con.execute(f"""CREATE TABLE r AS SELECT source, source_id, country_iso3 AS iso, lat, lon, mgmt_type,
            {norm.format(x='name')} AS nn, floor(lat * 200)::INT AS gy, floor(lon * 200)::INT AS gx FROM reg""")
    # Candidate pairs: same country, register school in the 3x3 block of 0.005-degree cells around the OSM school.
    con.execute(f"""CREATE TABLE pairs AS
        WITH rn AS (SELECT r.*, gy + dy AS jy, gx + dx AS jx FROM r, range(-1, 2) t1(dy), range(-1, 2) t2(dx))
        SELECT o.source_id AS osm_id, rn.source_id AS reg_id, rn.source AS reg_source, o.mgmt_type AS osm_mgmt,
               rn.mgmt_type AS reg_mgmt, o.iso,
               2 * 6371008.8 * asin(sqrt(pow(sin(radians(rn.lat - o.lat) / 2), 2) +
                   cos(radians(o.lat)) * cos(radians(rn.lat)) * pow(sin(radians(rn.lon - o.lon) / 2), 2))) AS dist_m,
               CASE WHEN o.nn IS NULL OR rn.nn IS NULL THEN 0 ELSE jaro_winkler_similarity(o.nn, rn.nn) END AS sim,
               o.nn IS NULL AS osm_unnamed
        FROM o JOIN rn ON o.iso = rn.iso AND o.gy = rn.jy AND o.gx = rn.jx""")
    t2 = TIER2
    con.execute(f"""CREATE TABLE matched AS SELECT *,
            CASE WHEN dist_m <= {MATCH_NEAR_M} OR (dist_m <= {MATCH_FAR_M} AND sim >= {MATCH_NAME}) THEN 1 ELSE 2 END AS tier
        FROM pairs
        WHERE dist_m <= {MATCH_NEAR_M} OR (dist_m <= {MATCH_FAR_M} AND sim >= {MATCH_NAME})
           OR (dist_m <= {t2['near_m']} AND sim >= {t2['near_name']}) OR (dist_m <= {t2['far_m']} AND sim >= {t2['far_name']})
           OR (dist_m <= {t2['unnamed_m']} AND osm_unnamed)
        QUALIFY row_number() OVER (PARTITION BY osm_id ORDER BY
            (dist_m <= {MATCH_NEAR_M} OR (dist_m <= {MATCH_FAR_M} AND sim >= {MATCH_NAME})) DESC,
            (sim >= {MATCH_NAME}) DESC, dist_m, sim DESC, reg_id) = 1""")
    for oid, rid, d, sim, om, rm, tier in con.execute(
            "SELECT osm_id, reg_id, dist_m, sim, osm_mgmt, reg_mgmt, tier FROM matched ORDER BY osm_id").fetchall():
        match_log.add("osm", oid, "osm_matched_to_register",
                      f"tier {tier}; {rid}; {d:.0f} m; name similarity {sim:.2f}; osm type {om}; register type {rm}")

    # Agreement between OSM tags and the register, public against non-state, where OSM had a type.
    agree = con.execute("""SELECT reg_source, count(*) AS n_typed,
            count(*) FILTER ((osm_mgmt = 'public') = (reg_mgmt = 'public')) AS n_agree
        FROM matched WHERE osm_mgmt <> 'unknown' AND reg_mgmt <> 'unknown' GROUP BY 1""").fetchall()
    by_src = dict(con.execute("SELECT reg_source, count(*) FROM matched GROUP BY 1").fetchall())
    osm_in = dict(con.execute("SELECT iso, count(*) FROM o GROUP BY 1").fetchall())
    for me in metas:
        s = stats["sources"][me["source"]]
        s["n_osm_schools_in_country"] = osm_in.get(me["country_iso3"], 0)
        s["n_osm_matched"] = by_src.get(me["source"], 0)
    for src, n_typed, n_agree in agree:
        stats["sources"][src]["osm_tag_agreement"] = {"n_osm_typed_and_matched": n_typed, "n_agree": n_agree,
                                                      "share_agree": round(n_agree / n_typed, 4) if n_typed else None}

    # Where a register has no management type for a school (e.g. German Länder without an ownership field) and a
    # matched OpenStreetMap school does, the register record keeps the OpenStreetMap type, marked in mgmt_type_raw.
    con.execute("""CREATE TABLE fill AS
        SELECT m.reg_source, m.reg_id, o.mgmt_type, o.osm_group, o.mgmt_type_raw AS osm_raw, o.source_id AS osm_id
        FROM matched m JOIN osm o ON o.source_id = m.osm_id
        WHERE m.reg_mgmt = 'unknown' AND m.osm_mgmt <> 'unknown'
        QUALIFY row_number() OVER (PARTITION BY m.reg_source, m.reg_id ORDER BY m.dist_m, o.source_id) = 1""")
    for src, rid, mt, oid in con.execute("SELECT reg_source, reg_id, mgmt_type, osm_id FROM fill ORDER BY 1, 2").fetchall():
        match_log.add(src, rid, "register_type_from_osm_flag", f"register type unknown; took {mt} from {oid}")
    assign, approx_matches = assign_types_from_type_only(con, coordinate_free, stats, match_log)
    con.execute("""CREATE TABLE approx AS SELECT source, source_id, country_iso3, lat, lon, level,
        mgmt_type_raw, mgmt_type, year, name, "group" FROM reg WHERE false""")
    for m in coordinate_free:
        if m.META.get("kind") == "approximate":
            src = m.META["source"]
            add_approximate_schools(con, m, approx_matches[src], stats["sources"][src], reg_log)
    # Countries with a point register covering the whole country: their unmatched OpenStreetMap schools are marked
    # osm_only (not in the official register): no point register matched it and no type-only register typed it.
    # Registers with a META "coverage" note cover only part of a country.
    national = sorted({me["country_iso3"] for me in metas if not me.get("coverage")})
    con.execute("CREATE TABLE national_reg AS SELECT unnest(?::VARCHAR[]) AS iso", [national])
    con.register("assign_df", assign)
    con.execute("CREATE TABLE assign AS SELECT * FROM assign_df")
    con.execute("SET threads TO 1")  # stable Parquet row groups
    con.execute(f"""COPY (
        SELECT source, source_id, country_iso3, lat, lon, level, mgmt_type_raw, mgmt_type, year, osm_group, name, osm_only, loc_approx
        FROM (
          SELECT o.source, o.source_id, o.country_iso3, o.lat, o.lon, o.level,
                 coalesce(a.mgmt_type_raw, o.mgmt_type_raw) AS mgmt_type_raw, coalesce(a.mgmt_type, o.mgmt_type) AS mgmt_type,
                 o.year, coalesce(a.osm_group, o.osm_group) AS osm_group, o.name,
                 a.source_id IS NULL AND o.country_iso3 IN (SELECT iso FROM national_reg) AS osm_only, false AS loc_approx
          FROM osm o LEFT JOIN assign a ON a.source_id = o.source_id
          WHERE o.source_id NOT IN (SELECT osm_id FROM matched)
          UNION ALL
          SELECT r.source, r.source_id, r.country_iso3, r.lat, r.lon, r.level,
                 CASE WHEN f.reg_id IS NULL THEN r.mgmt_type_raw ELSE coalesce(r.mgmt_type_raw, '') || ' | type from OSM operator:type=' || f.osm_raw END,
                 coalesce(f.mgmt_type, r.mgmt_type), r.year, coalesce(f.osm_group, r."group") AS osm_group, r.name,
                 false, false
          FROM reg r LEFT JOIN fill f ON f.reg_source = r.source AND f.reg_id = r.source_id
          UNION ALL
          SELECT source, source_id, country_iso3, lat, lon, level, mgmt_type_raw, mgmt_type, year, "group", name,
                 false, true FROM approx)
        ORDER BY source, source_id) TO '{PROCESSED / 'schools.parquet'}' (FORMAT parquet, COMPRESSION zstd)""")
    q = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
    stats["n_osm"] = q("SELECT count(*) FROM osm")
    stats["n_osm_matched"] = q("SELECT count(*) FROM matched")
    stats["n_osm_matched_tier2"] = q("SELECT count(*) FROM matched WHERE tier = 2")
    stats["n_register_approximate"] = q("SELECT count(*) FROM approx")
    stats["n_register"] = q("SELECT count(*) FROM reg") + stats["n_register_approximate"]
    stats["n_register_type_from_osm"] = q("SELECT count(*) FROM fill")
    stats["n_osm_typed_by_type_only_register"] = sum(
        s["n_osm_typed"] for s in stats["sources"].values() if s["meta"].get("kind") == "type_only")
    stats["n_osm_typed_by_approximate_register"] = sum(
        s["n_osm_typed"] for s in stats["sources"].values() if s["meta"].get("kind") == "approximate")
    stats["n_osm_only_in_register_countries"] = q(f"SELECT count(*) FROM '{PROCESSED / 'schools.parquet'}' WHERE osm_only")
    stats["n_combined"] = stats["n_osm"] - stats["n_osm_matched"] + stats["n_register"]
    stats["register_countries"] = sorted({s["meta"]["country_iso3"] for s in stats["sources"].values()
                                          if s["meta"].get("kind") != "type_only"})
    write_json(stats, PROCESSED / "stats_registers.json")
    reg_log.write()
    match_log.write()
    print(json.dumps({k: v for k, v in stats.items() if k != "sources"}, indent=1))
    for src, s in stats["sources"].items():
        if s["meta"].get("kind") != "approximate":
            print(f"  {src}: {s['build']['n_schools']:,} register schools; {s['n_osm_matched']:,} of "
                  f"{s['n_osm_schools_in_country']:,} OSM schools matched; agreement {s.get('osm_tag_agreement')}")


def assign_types_from_type_only(con, mods, stats, log) -> tuple[dict, dict[str, set[str]]]:
    """Give OpenStreetMap schools the type of a coordinate-free register school in the same municipality.

    A match needs the same municipality and the same normalised name, and the (municipality, name) key must occur
    exactly once among the register schools and once among the OpenStreetMap schools left after point-register
    matching. Ambiguous keys never match. Returns columns for a DuckDB table: source_id, mgmt_type, osm_group,
    mgmt_type_raw, plus the matched register IDs for each approximate source.
    """
    import numpy as np
    out = {"source_id": [], "mgmt_type": [], "osm_group": [], "mgmt_type_raw": []}
    approx_matches = {}
    for m in mods:
        meta, src = m.META, m.META["source"]
        approximate = meta.get("kind") == "approximate"
        o = con.execute("""SELECT source_id, lat, lon, coalesce(name, '') AS name, mgmt_type, mgmt_type_raw FROM osm
            WHERE country_iso3 = ? AND source_id NOT IN (SELECT osm_id FROM matched) ORDER BY source_id""",
                        [meta["country_iso3"]]).fetchall()
        r = con.execute(f"""SELECT source_id, admin_code, name, mgmt_type, "group", mgmt_type_raw FROM '{out_path(src)}'
            ORDER BY source_id""").fetchall()
        codes = m.admin_codes(np.array([x[1] for x in o], dtype=float), np.array([x[2] for x in o], dtype=float)) if o else []
        # Pass 1 uses the module's normalize(); pass 2, if the module has normalize_loose(), retries the schools still
        # unmatched with a looser key. Each pass needs the key to be unique on both sides.
        keyfuns = [("full", m.normalize)] + ([("loose", m.normalize_loose)] if hasattr(m, "normalize_loose") else [])
        n_typed = n_agree = n_ambiguous = 0
        n = 0
        done_o, done_r = set(), set()
        by_pass = {}
        for pname, kf in keyfuns:
            okey, rkey = {}, {}
            for x, c in zip(o, codes):
                if x[0] in done_o or not c:
                    continue
                k = (c, kf(x[3]))
                if k[1]:
                    okey.setdefault(k, []).append(x)
            for x in r:
                if x[0] in done_r or not x[1]:
                    continue
                k = (x[1], kf(x[2]))
                if k[1]:
                    rkey.setdefault(k, []).append(x)
            for k in sorted(set(okey) & set(rkey)):
                os_, rs = okey[k], rkey[k]
                if len(os_) != 1 or len(rs) != 1:
                    if pname == keyfuns[-1][0]:
                        n_ambiguous += len(os_)
                    continue
                ox, rx = os_[0], rs[0]
                done_o.add(ox[0]); done_r.add(rx[0])
                detail = f"{pname} name key; {rx[0]} '{rx[2]}' in {k[0]}; osm type {ox[4]}; register type {rx[3]}"
                if approximate:
                    log.add(src, rx[0], "register_matched_by_name", f"{ox[0]}; {detail}")
                    if rx[3] == "unknown":
                        continue
                if ox[4] != "unknown":
                    n_typed += 1
                    n_agree += (ox[4] == "public") == (rx[3] == "public")
                out["source_id"].append(ox[0]); out["mgmt_type"].append(rx[3]); out["osm_group"].append(rx[4])
                out["mgmt_type_raw"].append(f"{ox[5] or ''} | type from {src}:{rx[5]}".strip(" |"))
                log.add(src, ox[0], "osm_type_from_register", detail)
                n += 1
                by_pass[pname] = by_pass.get(pname, 0) + 1
        s = stats["sources"][src]
        s.update({"n_osm_schools_in_country": len(o), "n_osm_matched": 0, "n_osm_typed": n, "n_osm_typed_by_pass": by_pass,
                  "n_osm_ambiguous": n_ambiguous,
                  "n_osm_with_municipality": sum(1 for c in codes if c)})
        if approximate:
            approx_matches[src] = done_r
            s["n_register_matched_by_name"] = len(done_r)
        if n_typed:
            s["osm_tag_agreement"] = {"n_osm_typed_and_matched": n_typed, "n_agree": n_agree,
                                      "share_agree": round(n_agree / n_typed, 4)}
        print(f"  {src}: typed {n:,} of {len(o):,} OSM schools; {n_ambiguous:,} ambiguous", flush=True)
    return {k: np.array(v, dtype=object) for k, v in out.items()}, approx_matches


def add_approximate_schools(con, module, matched, stats, log):
    src = module.META["source"]
    polygons = module.admin_polygons()
    by_locality = {}
    n_no_polygon = 0
    for sid, code, iso, level, raw, mgmt, year, name, group in con.execute(f"""SELECT source_id, admin_code,
        country_iso3, level, mgmt_type_raw, mgmt_type, year, name, "group" FROM '{out_path(src)}'
        ORDER BY source_id""").fetchall():
        if sid in matched:
            continue
        if code not in polygons:
            log.add(src, sid, "register_no_locality_polygon", code or "missing locality code")
            n_no_polygon += 1
            continue
        by_locality.setdefault(code, []).append((sid, iso, level, raw, mgmt, year, name, group))

    added = []
    for code, rows in sorted(by_locality.items()):
        for (sid, iso, level, raw, mgmt, year, name, group), (lat, lon) in zip(
                rows, locality_positions(polygons[code], len(rows)), strict=True):
            added.append((src, sid, iso, lat, lon, level, raw, mgmt, year, name, group))
    if added:
        con.executemany("INSERT INTO approx VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", added)
    stats["n_register_added"] = len(added)
    stats["n_register_no_locality_polygon"] = n_no_polygon
    stats["approximate_by_mgmt_type"] = dict(sorted(Counter(row[7] for row in added).items()))
    print(f"  {src}: placed {len(added):,}; {len(matched):,} matched by name; {n_no_polygon:,} lack a locality polygon", flush=True)


def locality_positions(polygon, count):
    """Every school of a locality goes to one point inside it, the polygon's point_on_surface.

    Generated positions spread around that point would look like real clusters of schools, so all the locality's
    schools share the one point; 04b_points.py draws them as a single ring sized by their number.
    """
    # Leave a margin for converting coordinates to vector tiles, and round once for the CSV exports.
    interior = polygon.buffer(-0.00035)
    if interior.is_empty:
        interior = polygon
    pt = interior.point_on_surface()
    return [(round(pt.y, 6), round(pt.x, 6))] * count


def _manifest_keys(source: str):
    import json as _j
    from common import MANIFEST
    m = _j.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    return [k for k in m if k.startswith(f"registers/{source}/")]


if __name__ == "__main__":
    main()
