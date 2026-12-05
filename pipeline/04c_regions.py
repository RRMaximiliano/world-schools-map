"""Schools by first-level region (state, province, region): counts by operator type for the Tagged share view.

Each school is placed in the Natural Earth 1:10m admin-1 unit of its own country (the country_iso3 that 03_schools.py
and the registers gave it) that contains or touches it, else the nearest unit of that country within 0.05 degrees
(coasts and small islands). A unit's country is Natural Earth's own adm0_a3, mapped to the project's codes through the
admin-0 file, so a border province never takes a neighbour's schools or name. Counts use the same definitions as the
grid squares in 04_grid.py, so the page colours and describes a region exactly as it does a square.

Input   data/processed/schools.parquet, data/raw/naturalearth/ne_10m_admin_1_states_provinces.zip (public domain)
Output  site/data/regions.pmtiles (via tippecanoe; layer "regions")
        data/processed/regions.csv, data/processed/stats_regions.json
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess

import duckdb
import numpy as np
import pyogrio.raw
import shapely

from common import INTERIM, PROCESSED, RAW, SITE_DATA, write_json
from geo import load_ne

ADM1 = RAW / "naturalearth" / "ne_10m_admin_1_states_provinces.zip"
NEAREST_DEG = 0.05
SIMPLIFY_DEG = 0.005   # about 500 m; tippecanoe simplifies further at low zooms
MINZOOM, MAXZOOM = 0, 8   # from zoom 0: the page opens at world view


def main() -> None:
    meta, _f, geom, fields = pyogrio.raw.read(ADM1, columns=["adm1_code", "name", "type_en", "adm0_a3", "admin", "area_sqkm"])
    names = list(meta["fields"])
    col = {n: fields[i] for i, n in enumerate(names)}
    geoms = shapely.from_wkb(geom)
    order = np.argsort(col["adm1_code"].astype(str), kind="stable")   # stable ids; deterministic tie-breaks
    codes = col["adm1_code"].astype(str)[order]
    geoms = geoms[order]
    rname = col["name"][order]
    rtype = col["type_en"][order]
    area = col["area_sqkm"][order]
    recs, _ = load_ne("10m")
    a3_to_iso = {r["ADM0_A3"]: r["iso3"] for r in recs}
    riso = np.array([a3_to_iso.get(a, a) for a in col["adm0_a3"].astype(str)[order]], dtype=object)

    con = duckdb.connect()
    con.execute("SET threads TO 4")
    rows = con.execute(f"""SELECT lon, lat, country_iso3,
            mgmt_type = 'public' AS pub,
            mgmt_type LIKE 'private%' AS priv,
            mgmt_type LIKE 'private%' AND osm_group = 'private' AS privn,
            mgmt_type LIKE 'private%' AND osm_group = 'religious' AS rel,
            mgmt_type LIKE 'private%' AND osm_group IN ('community', 'ngo_nonprofit') AS com
        FROM '{PROCESSED / 'schools.parquet'}' ORDER BY source, source_id""").fetchnumpy()
    pts = shapely.points(rows["lon"], rows["lat"])
    siso = np.array([x or "" for x in rows["country_iso3"]], dtype=object)
    tree = shapely.STRtree(geoms)
    idx = np.full(len(pts), -1, dtype=np.int64)
    # "intersects" also catches points on a shared border, which "within" misses; only units of the school's own
    # country count, and among several the lowest index wins.
    pi, gi = tree.query(pts, predicate="intersects")
    keep = riso[gi] == siso[pi]
    pi, gi = pi[keep], gi[keep]
    o = np.lexsort((gi, pi))
    pi, gi = pi[o], gi[o]
    first = np.unique(pi, return_index=True)[1]
    idx[pi[first]] = gi[first]
    miss = np.where(idx < 0)[0]
    n_within = len(pts) - len(miss)
    if len(miss):
        mi, mg = tree.query(pts[miss], predicate="dwithin", distance=NEAREST_DEG)
        keep = riso[mg] == siso[miss[mi]]
        mi, mg = mi[keep], mg[keep]
        dist = shapely.distance(pts[miss[mi]], geoms[mg])
        o = np.lexsort((mg, dist, mi))   # nearest unit of the same country, then the lowest index
        mi, mg = mi[o], mg[o]
        first = np.unique(mi, return_index=True)[1]
        idx[miss[mi[first]]] = mg[first]
    n_none = int((idx < 0).sum())

    con.register("p", {"r": idx, "iso": rows["country_iso3"], "pub": rows["pub"], "priv": rows["priv"],
                       "privn": rows["privn"], "rel": rows["rel"], "com": rows["com"]})
    agg = con.execute("""SELECT r, count(*) AS n, count(*) FILTER (pub OR priv) AS known,
            count(*) FILTER (pub) AS pub, count(*) FILTER (priv) AS priv, count(*) FILTER (privn) AS privn,
            count(*) FILTER (rel) AS rel, count(*) FILTER (com) AS com,
            any_value(iso) AS iso
        FROM p WHERE r >= 0 GROUP BY r ORDER BY r""").fetchall()

    nd = INTERIM / "regions.ndjson"
    csv_rows = []
    with open(nd, "w", encoding="utf-8") as f:
        for r, n, known, pub, priv, privn, rel, com, iso in agg:
            g = shapely.make_valid(shapely.simplify(geoms[r], SIMPLIFY_DEG, preserve_topology=True))
            km2 = float(area[r]) if area[r] and area[r] > 0 else None
            if km2 is None:   # Natural Earth leaves area_sqkm empty for a few units: approximate from degrees
                lat0 = shapely.centroid(geoms[r]).y
                km2 = max(1.0, shapely.area(geoms[r]) * 111.32 ** 2 * math.cos(math.radians(lat0)))
            assert iso == riso[r], f"{codes[r]}: schools from {iso} in a unit of {riso[r]}"
            p = {"rid": codes[r], "rn": str(rname[r] or codes[r]), "rt": str(rtype[r] or ""), "iso": riso[r],
                 "n": n, "known": known, "pub": pub, "priv": priv, "privn": privn, "rel": rel, "com": com, "km2": round(km2, 1)}
            csv_rows.append(p)
            f.write(json.dumps({"type": "Feature", "properties": p, "geometry": shapely.geometry.mapping(g)},
                               ensure_ascii=False, separators=(",", ":")) + "\n")

    import csv
    with open(PROCESSED / "regions.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(csv_rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(csv_rows)

    tc = shutil.which("tippecanoe")
    if not tc:
        raise SystemExit("tippecanoe not found: install it (brew install tippecanoe) and rerun this step")
    out = SITE_DATA / "regions.pmtiles"
    subprocess.run([tc, "-o", str(out), "--force", "-l", "regions", f"-Z{MINZOOM}", f"-z{MAXZOOM}",
                    "--no-feature-limit", "--no-tile-size-limit", "--detect-shared-borders", "--coalesce-smallest-as-needed",
                    "--quiet", str(nd)], check=True)
    stats = {"n_regions_in_source": len(codes), "n_regions_with_schools": len(agg), "n_schools": len(pts),
             "n_assigned_within": n_within, "n_assigned_nearest": len(pts) - n_within - n_none, "n_no_region": n_none,
             "n_in_regions": int(sum(a[1] for a in agg)), "nearest_max_deg": NEAREST_DEG, "simplify_deg": SIMPLIFY_DEG,
             "pmtiles_bytes": out.stat().st_size}
    assert stats["n_in_regions"] + n_none == len(pts), "region counts do not reconcile"
    write_json(stats, PROCESSED / "stats_regions.json")
    print(json.dumps(stats, indent=1))


if __name__ == "__main__":
    main()
