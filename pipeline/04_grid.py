"""Layer B, step 2: grid aggregation, vector tiles, and OSM coverage by country.

Grid: squares of 1 degree (shown at zoom 0-3) and 0.25 degree (zoom 4 and closer). Cell (y, x) = (floor(lat / s),
floor(lon / s)). Each cell carries counts only; the page computes shares from them, so a share is never shown
without its denominator.

  n        all deduplicated schools in the cell
  known    schools whose management type is known (mgmt_type != unknown)
  pub      public
  priv     private, broad: every non-state operator (private, religious, community, NGO/non-profit)
  privn    private, narrow: operator:type values in the 'private' group only (secular private and for-profit)
  rel      religious operator
  com      community or NGO/non-profit operator
  xo, xou  OpenStreetMap schools in a country with a national register that matched no register school
           (all, and those of unknown type), so the page can hide them
  iso      country of most schools in the cell (ties: alphabetical)
  km2      cell area in square kilometres (spherical Earth), for density per 1,000 km^2
  y, x     cell indices; res = '1' or '025'
  top      most common known type: 0 public, 1 private (secular/for-profit), 2 religious, 3 community or NGO;
           4 when no school in the cell has a known type. Ties go to the earlier category in that order.

The 0.25-degree cells are also written as centre points at zoom 0-7 (geometry type Point) for the dot map: one dot per
square, coloured by `top` and sized by the number of schools. This follows the places-of-worship figure in Tristan
Hotham's "Faith on the map" (https://maps.tristanhotham.com/religion-map/, MIT-licensed code), which colours each
quarter-degree square by its most common tagged religion and sizes it by the number of places.

Outputs site/data/schools_grid.pmtiles   (via tippecanoe)
        data/processed/grid_025.csv, grid_1.csv
        data/processed/osm_by_country.csv
        data/processed/stats_grid.json
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess

import duckdb
import numpy as np

from common import INTERIM, PROCESSED, SITE_DATA, read_json, write_json

RES = [  # (name, degrees, minzoom, maxzoom)
    ("1", 1.0, 0, 3),
    ("025", 0.25, 4, 8),
]
MAXZOOM = 8
OVERLAY_RES = "025"  # also written as centre points at zoom 0-7 for the dot map
DOT_MAXZOOM = 7      # individual schools take over from zoom 8 (04b_points.py)
TOP_KEYS = ["pub", "privn", "rel", "com"]  # order also breaks ties


def main() -> None:
    con = duckdb.connect()
    con.execute(f"CREATE VIEW s AS SELECT * FROM '{PROCESSED / 'schools.parquet'}'")
    agg = """count(*) AS n,
        count(*) FILTER (mgmt_type <> 'unknown') AS known,
        count(*) FILTER (mgmt_type = 'public') AS pub,
        count(*) FILTER (mgmt_type LIKE 'private%') AS priv,
        count(*) FILTER (mgmt_type LIKE 'private%' AND osm_group = 'private') AS privn,
        count(*) FILTER (mgmt_type LIKE 'private%' AND osm_group = 'religious') AS rel,
        count(*) FILTER (mgmt_type LIKE 'private%' AND osm_group IN ('community', 'ngo_nonprofit')) AS com,
        count(*) FILTER (osm_only) AS xo,
        count(*) FILTER (osm_only AND mgmt_type = 'unknown') AS xou"""
    stats = {"resolutions": {}}
    tops = {name: [0] * 5 for name, *_ in RES}
    ndjson = INTERIM / "grid.ndjson"
    with open(ndjson, "w", encoding="utf-8") as f:
        for name, deg, zmin, zmax in RES:
            con.execute(f"""CREATE OR REPLACE TABLE g AS
                WITH c AS (SELECT floor(lat / {deg})::INT AS y, floor(lon / {deg})::INT AS x, * FROM s),
                top AS (SELECT y, x, country_iso3 AS iso FROM c WHERE country_iso3 IS NOT NULL
                        GROUP BY y, x, country_iso3 QUALIFY row_number() OVER (PARTITION BY y, x ORDER BY count(*) DESC, country_iso3) = 1)
                SELECT y, x, {agg}, any_value(top.iso) AS iso FROM c LEFT JOIN top USING (y, x)
                GROUP BY y, x ORDER BY y, x""")
            con.execute(f"COPY g TO '{PROCESSED / f'grid_{name}.csv'}' (HEADER)")
            rows = con.execute("SELECT * FROM g ORDER BY y, x").fetchall()
            cols = [d[0] for d in con.description]
            for r in rows:
                p = dict(zip(cols, r))
                y, x = p.pop("y"), p.pop("x")
                w, s_, e, n_ = x * deg, y * deg, (x + 1) * deg, (y + 1) * deg
                n_ = min(n_, 85.0511)
                s_ = max(s_, -85.0511)
                if s_ >= n_:
                    continue
                # Cell area on a sphere (km^2), so the page can show density comparably across latitudes and resolutions.
                km2 = 6371.0088 ** 2 * math.radians(deg) * abs(math.sin(math.radians(n_)) - math.sin(math.radians(s_)))
                counts = [p[k] or 0 for k in TOP_KEYS]
                top = counts.index(max(counts)) if p["known"] else 4
                p = {k: v for k, v in p.items() if v not in (0, None)} | {"n": p["n"], "known": p["known"], "res": name,
                                                                           "y": y, "x": x, "km2": round(km2, 1), "top": top}
                tops[name][top] += 1
                feat = {"type": "Feature", "tippecanoe": {"minzoom": zmin, "maxzoom": zmax}, "properties": p,
                        "geometry": {"type": "Polygon", "coordinates": [[[w, s_], [e, s_], [e, n_], [w, n_], [w, s_]]]}}
                f.write(json.dumps(feat, separators=(",", ":")) + "\n")
                if name == OVERLAY_RES:
                    # The same 0.25-degree cell as a centre point for the dot map (zoom 0-7).
                    pt = {"type": "Feature", "tippecanoe": {"minzoom": 0, "maxzoom": DOT_MAXZOOM}, "properties": p,
                          "geometry": {"type": "Point", "coordinates": [round((w + e) / 2, 4), round((s_ + n_) / 2, 4)]}}
                    f.write(json.dumps(pt, separators=(",", ":")) + "\n")
            st = con.execute("""SELECT count(*), sum(n), count(*) FILTER (known > 0), count(*) FILTER (known >= 5),
                median(n), max(n) FROM g""").fetchone()
            stats["resolutions"][name] = {"degrees": deg, "zoom": [zmin, zmax], "n_cells": st[0], "n_schools": int(st[1]),
                                          "n_cells_with_known_type": st[2], "n_cells_with_5plus_known": st[3],
                                          "median_schools_per_cell": st[4], "max_schools_per_cell": st[5],
                                          "cells_by_top_type": dict(zip(["public", "private", "religious",
                                                                         "community_ngo", "no_known_type"], tops[name]))}

    tc = shutil.which("tippecanoe")
    if not tc:
        raise SystemExit("tippecanoe not found: install it (brew install tippecanoe) and rerun this step")
    out = SITE_DATA / "schools_grid.pmtiles"
    cmd = [tc, "-o", str(out), "--force", "-l", "grid", "-Z0", f"-z{MAXZOOM}", "--no-feature-limit",
           "--no-tile-size-limit", "-r1", "--no-tiny-polygon-reduction", "--no-simplification-of-shared-nodes",
           "--detect-shared-borders", "-n", "OSM schools grid", "-A",
           "© OpenStreetMap contributors (ODbL)", "--quiet", str(ndjson)]
    subprocess.run(cmd, check=True)
    ver = subprocess.run([tc, "--version"], capture_output=True, text=True).stderr.strip() or "unknown"
    stats["tippecanoe"] = ver
    stats["pmtiles_bytes"] = out.stat().st_size

    # Coverage by country, with mapping density per 100,000 people (World Bank population, latest year).
    pop = read_json(INTERIM / "layer_a.json")["population"]
    keys = sorted(pop)
    con.register("popt", {"iso": np.array(keys, dtype=object), "pop": np.array([pop[k]["pop"] for k in keys], dtype=np.int64),
                          "pop_year": np.array([pop[k]["pop_year"] for k in keys], dtype=np.int64),
                          "wb_region": np.array([pop[k]["wb_region"] for k in keys], dtype=object)})
    con.execute(f"""CREATE TABLE bc AS SELECT country_iso3 AS iso, {agg},
        count(*) FILTER (source = 'osm') AS n_osm, count(*) FILTER (source <> 'osm') AS n_register FROM s GROUP BY 1""")
    con.execute(f"""COPY (SELECT bc.*, round(known / n, 4) AS share_known,
            CASE WHEN known > 0 THEN round(priv / known, 4) END AS share_private_broad,
            CASE WHEN known > 0 THEN round(privn / known, 4) END AS share_private_narrow,
            p.pop, p.pop_year, p.wb_region, round(n / p.pop * 1e5, 2) AS schools_per_100k
        FROM bc LEFT JOIN popt p ON bc.iso = p.iso ORDER BY n DESC, bc.iso) TO '{PROCESSED / 'osm_by_country.csv'}' (HEADER)""")
    reg = con.execute("""SELECT p.wb_region, sum(bc.n) n, sum(bc.known) known, sum(p.pop) pop,
            round(sum(bc.n) / sum(p.pop) * 1e5, 1) per100k, round(sum(bc.known) / sum(bc.n), 3) share_known
        FROM bc JOIN popt p ON bc.iso = p.iso GROUP BY 1 ORDER BY 5 DESC""").fetchall()
    stats["by_wb_region"] = [dict(zip(["region", "n_schools", "n_known", "population", "schools_per_100k", "share_known"], r))
                             for r in reg]
    write_json(stats, PROCESSED / "stats_grid.json")
    print(json.dumps(stats, indent=1))


if __name__ == "__main__":
    main()
