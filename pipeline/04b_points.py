"""Layer B, step 3: every deduplicated school as a point, for the close-up view (zoom 8 and closer).

Each point carries:
  c   category: 0 public, 1 private (operator:type in the 'private' group), 2 religious, 3 community or NGO/non-profit,
      4 unknown (untagged, ambiguous or unmapped operator:type)
  id  OSM element, e.g. way/123 (for a link to openstreetmap.org), or the register's own ID
  s   register source id (only for schools from an official register)
  x   1 for an OpenStreetMap school in a country with a national register that matched no register school
  ap  for schools a register lists by locality without coordinates: the number of such schools of this type at this
      point. They share one point inside the locality, so each locality and type is a single feature.
  nm  name (first 80 characters), if any
  op  raw operator:type value, or the register's raw management value (first 40 characters), if any
  lv  level, if known

Input   data/processed/schools.parquet
Output  site/data/schools_points.pmtiles (not in git: rebuilt by this step; ODbL)
        data/processed/stats_points.json
"""
from __future__ import annotations

import json
import shutil
import subprocess

import duckdb

from common import INTERIM, PROCESSED, SITE_DATA, write_json

MINZOOM, MAXZOOM = 8, 9  # shown from zoom 8; overzoomed beyond 9 (positions to about 20 m)
CATS = ["public", "private", "religious", "community_ngo", "unknown"]


def main() -> None:
    con = duckdb.connect()
    con.execute(f"CREATE VIEW s AS SELECT * FROM '{PROCESSED / 'schools.parquet'}'")
    rows = con.execute("""SELECT lon, lat, source_id,
            CASE WHEN mgmt_type = 'public' THEN 0
                 WHEN osm_group = 'private' THEN 1
                 WHEN osm_group = 'religious' THEN 2
                 WHEN osm_group IN ('community', 'ngo_nonprofit') THEN 3
                 ELSE 4 END AS c,
            left(name, 80) AS nm, left(mgmt_type_raw, 40) AS op, nullif(level, 'unknown') AS lv, source, osm_only, loc_approx,
            osm_group = 'public_inferred' AS inf
        FROM s ORDER BY source, source_id""").fetchall()
    ndjson = INTERIM / "points.ndjson"
    counts = [0] * len(CATS)
    loc: dict = {}   # (source, lon, lat, category, inferred) -> [count, first ID]
    with open(ndjson, "w", encoding="utf-8") as f:
        for lon, lat, sid, c, nm, op, lv, src, xo, approx, inf in rows:
            if approx:
                k = (src, lon, lat, c, bool(inf))
                if k not in loc:
                    loc[k] = [0, sid]
                loc[k][0] += 1
                counts[c] += 1
                continue
            p = {"c": c, "id": sid}
            if inf:
                p["inf"] = 1   # public by the project owner's reading of a register category (group public_inferred)
            if xo:
                p["x"] = 1  # OpenStreetMap school in a register country that matched no register school
            if src != "osm":
                p["s"] = src  # register source id; the page names it and drops the OpenStreetMap link
            if nm:
                p["nm"] = nm
            if op:
                p["op"] = op
            if lv:
                p["lv"] = lv
            counts[c] += 1
            f.write(json.dumps({"type": "Feature", "properties": p,
                                "geometry": {"type": "Point", "coordinates": [lon, lat]}},
                               ensure_ascii=False, separators=(",", ":")) + "\n")
        for (src, lon, lat, c, inf), (n, sid) in sorted(loc.items()):
            p = {"c": c, "id": sid, "s": src, "ap": n}
            if inf:
                p["inf"] = 1
            f.write(json.dumps({"type": "Feature", "properties": p, "geometry": {"type": "Point", "coordinates": [lon, lat]}},
                               ensure_ascii=False, separators=(",", ":")) + "\n")
    tc = shutil.which("tippecanoe")
    if not tc:
        raise SystemExit("tippecanoe not found: install it (brew install tippecanoe) and rerun this step")
    out = SITE_DATA / "schools_points.pmtiles"
    subprocess.run([tc, "-o", str(out), "--force", "-l", "schools", f"-Z{MINZOOM}", f"-z{MAXZOOM}", "-r1",
                    "--no-feature-limit", "--no-tile-size-limit", "-n", "OSM schools", "-A",
                    "© OpenStreetMap contributors (ODbL)", "--quiet", str(ndjson)], check=True)
    stats = {"n_points": len(rows), "n_locality_features": len(loc), "n_schools_in_locality_features": sum(v[0] for v in loc.values()),
             "by_category": dict(zip(CATS, counts)), "zoom": [MINZOOM, MAXZOOM],
             "pmtiles_bytes": out.stat().st_size}
    write_json(stats, PROCESSED / "stats_points.json")
    print(json.dumps(stats, indent=1))


if __name__ == "__main__":
    main()
