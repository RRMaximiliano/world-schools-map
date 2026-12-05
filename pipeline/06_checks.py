"""Consistency checks. Fails loudly if any count does not reconcile with the drop logs.

Every school record must be accounted for: IDs in QLever = exported rows + no-geometry drops; exported rows =
final schools + invalid-coordinate drops + repeated-ID drops + within-OSM duplicates. Layer A counts are checked
against the site data.
"""
from __future__ import annotations

import csv
import json
from collections import Counter

import duckdb

from common import LOGS, PROCESSED, SITE_DATA, read_json
from registers import modules, out_path


def drops(stage: str, source: str | None = None) -> Counter:
    import gzip
    p = LOGS / f"drops_{stage}.csv"
    f = open(p, encoding="utf-8") if p.exists() else gzip.open(LOGS / f"drops_{stage}.csv.gz", "rt", encoding="utf-8")
    with f:
        return Counter(r["reason"] for r in csv.DictReader(f) if source is None or r["source"] == source)


def check_approximate(stats, schools):
    import shapely

    counts = dict(duckdb.sql(f"SELECT source, count(*) FROM '{schools}' WHERE loc_approx GROUP BY 1").fetchall())
    for module in modules():
        if module.META.get("kind") != "approximate":
            continue
        src = module.META["source"]
        if src not in stats["sources"]:   # skipped in a refresh whose download failed; the gate reports it
            assert counts.pop(src, 0) == 0, f"{src}: approximate points from a skipped register"
            continue
        s = stats["sources"][src]
        n = counts.pop(src, 0)
        assert n == s["n_register_added"], f"{src}: approximate count differs from the number placed"
        assert drops("registers", src)["register_no_locality_polygon"] == s["n_register_no_locality_polygon"]
        m = drops("matching", src)
        assert m["register_matched_by_name"] == s["n_register_matched_by_name"]
        assert m["osm_type_from_register"] == s["n_osm_typed"]
        assert n + s["n_register_no_locality_polygon"] + s["n_register_matched_by_name"] == s["build"]["n_schools"]
        polygons = module.admin_polygons()
        rows = duckdb.sql(f"""SELECT p.source_id, p.lon, p.lat, r.admin_code
            FROM '{schools}' p LEFT JOIN '{out_path(src)}' r USING (source, source_id)
            WHERE p.source = '{src}' AND p.loc_approx ORDER BY p.source_id""").fetchall()
        for sid, lon, lat, code in rows:
            assert code in polygons and shapely.contains_xy(polygons[code], lon, lat), (
                f"{src}:{sid} lies outside its locality ({code})")
    assert not counts, f"unexpected sources with approximate points: {counts}"


def main() -> None:
    ok = []
    s = read_json(PROCESSED / "stats_schools.json")
    d = drops("schools")
    assert s["n_ids_in_qlever"] == s["n_rows_exported"] + d["no_geometry_in_qlever"], "QLever IDs do not reconcile"
    ok.append(f"QLever IDs {s['n_ids_in_qlever']:,} = exported {s['n_rows_exported']:,} + no geometry {d['no_geometry_in_qlever']}")
    removed = d["invalid_coordinates"] + d["repeated_source_id"] + d["duplicate_within_osm"]
    assert s["n_rows_exported"] - removed == s["n_schools_deduplicated"], "exported rows minus drops != final"
    ok.append(f"exported {s['n_rows_exported']:,} - dropped {removed:,} = schools {s['n_schools_deduplicated']:,}")
    n_osm = duckdb.sql(f"SELECT count(*), count(DISTINCT source_id) FROM '{PROCESSED / 'schools_osm.parquet'}'").fetchone()
    assert n_osm[0] == n_osm[1] == s["n_schools_deduplicated"], "OSM parquet rows or IDs differ from stats"
    ok.append(f"schools_osm.parquet: {n_osm[0]:,} rows, unique source_id")
    r = read_json(PROCESSED / "stats_registers.json")
    assert r["n_osm"] == s["n_schools_deduplicated"], "combine step read a different OSM table"
    assert drops("matching")["osm_matched_to_register"] == r["n_osm_matched"], "match log differs from stats"
    n_reg_files = sum(v["build"]["n_schools"] for v in r["sources"].values()
                      if v["meta"].get("kind") not in {"type_only", "approximate"})
    schools = PROCESSED / "schools.parquet"
    combined = duckdb.sql(f"SELECT count(*), count(DISTINCT (source, source_id)) FROM '{schools}'").fetchone()
    assert combined[0] == combined[1] == r["n_combined"] == r["n_osm"] - r["n_osm_matched"] + r["n_register"], "combined rows do not reconcile"
    ok.append(f"OSM {r['n_osm']:,} - matched to a register {r['n_osm_matched']:,} + register schools {r['n_register']:,} "
              f"= {r['n_combined']:,} schools on the map")
    description = duckdb.sql(f"DESCRIBE SELECT * FROM '{schools}'").fetchall()
    cols = [c[0] for c in description]
    schema = ["source", "source_id", "country_iso3", "lat", "lon", "level", "mgmt_type_raw", "mgmt_type", "year"]
    assert cols[: len(schema)] == schema, f"common schema violated: {cols}"
    ok.append("common schema columns present and ordered")
    assert description[-1][:2] == ("loc_approx", "BOOLEAN")
    n_approx, n_null = duckdb.sql(f"SELECT count_if(loc_approx), count_if(loc_approx IS NULL) FROM '{schools}'").fetchone()
    assert n_null == 0 and n_approx == r["n_register_approximate"]
    assert n_reg_files + n_approx == r["n_register"], "register rows differ from the per-source builds"
    check_approximate(r, schools)
    ok.append(f"all {n_approx:,} approximate points reconcile with their sources and lie inside their localities")
    g = read_json(PROCESSED / "stats_grid.json")
    for res, rr in g["resolutions"].items():
        assert rr["n_schools"] == r["n_combined"], f"grid {res} total differs"
    ok.append("grid totals equal the combined school count at both resolutions")
    rg = read_json(PROCESSED / "stats_regions.json")
    n_csv = duckdb.sql(f"SELECT sum(n) FROM read_csv('{PROCESSED / 'regions.csv'}')").fetchone()[0]
    assert rg["n_in_regions"] == n_csv and rg["n_in_regions"] + rg["n_no_region"] == r["n_combined"], "region totals differ"
    ok.append(f"regions hold {rg['n_in_regions']:,} schools; {rg['n_no_region']:,} lie in no region of their own country")
    bad = duckdb.sql(f"""SELECT iso FROM read_csv('{PROCESSED / 'osm_by_country.csv'}')
        WHERE pub + priv <> known OR privn + rel + com <> priv""").fetchall()
    assert not bad, f"type counts do not add up for {bad[:10]}"
    ok.append("type counts add up in every country: public + non-state = known, private + religious + community = non-state")
    pts = read_json(PROCESSED / "stats_points.json")
    assert pts["n_points"] == r["n_combined"], "point tiles do not hold every school"
    ok.append(f"point tiles hold all {pts['n_points']:,} schools")
    assert pts.get("n_schools_in_locality_features", 0) == r.get("n_register_approximate", 0), "locality rings do not hold every approximate school"
    known = sum(v for k, v in s["by_mgmt_type"].items() if k != "unknown")
    assert known == s["n_known_type"]
    a = read_json(PROCESSED / "stats_layer_a.json")
    geo = json.loads((SITE_DATA / "countries.geojson").read_text())
    for lv, st in a["levels"].items():
        isos = {f["properties"]["iso"] for f in geo["features"] if f"{lv}_v" in f["properties"]}
        assert len(isos) == st["n_units_drawn_on_map"], f"{lv}: site has {len(isos)} units, stats say {st['n_units_drawn_on_map']}"
    ok.append("Layer A units on the map match stats for every level")
    print("\n".join("  ok  " + x for x in ok))


if __name__ == "__main__":
    main()
