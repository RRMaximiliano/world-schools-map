"""Site data: country GeoJSON (Layer A values + OSM coverage) and meta.json (every number the page states).

Inputs  data/interim/layer_a.json, data/processed/osm_by_country.csv, data/processed/stats_*.json,
        data/raw/naturalearth/ne_50m_admin_0_countries.zip, data/raw/manifest.json
        data/raw/naturalearth/ne_10m_populated_places_simple.zip
        pipeline/sources/registry_status.csv
Outputs site/data/countries.geojson, site/data/meta.json, site/data/places.json, site/data/coverage.json,
        data/processed/summary.json

countries.geojson carries, per Natural Earth unit: UIS values by level (v, y, flags), OSM school counts by type
(osm_n, osm_known, osm_pub, osm_privn, osm_rel, osm_com, osm_priv), mapping density, population, and `bb`, the
bounding box of the unit's largest polygon (so "zoom to country" frames mainland France, not its overseas regions).
places.json lists Natural Earth populated places for the page's search: [name, ascii name, iso3, lon, lat, population],
sorted by population then name.
"""
from __future__ import annotations

import csv
import json

import shapely

from common import INTERIM, PROCESSED, RAW, ROOT, SITE_DATA, manifest_entry, read_json, write_json
from geo import load_ne


def rnd(coords, nd=3):
    if isinstance(coords[0], (int, float)):
        return [round(coords[0], nd), round(coords[1], nd)]
    return [rnd(c, nd) for c in coords]


def coverage(recs, vals, osm, pop) -> dict:
    """Per-country coverage table for the page: mapped schools, tag coverage, UIS years, register status."""
    reg = {}
    with open(ROOT / "pipeline" / "sources" / "registry_status.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            reg[r["iso3"]] = {k: v for k, v in r.items() if v and k != "iso3"}
    names = {}
    for r in recs:
        names.setdefault(r["iso3"], r["NAME_LONG"] or r["NAME"])
    rows = []
    for iso in sorted(set(names) | {k for k in osm if k}):
        o, v = osm.get(iso), vals.get(iso, {})
        row = {"iso": iso, "name": names.get(iso, iso)}
        if o:
            n, k = int(o["n"]), int(o["known"])
            row |= {"n": n, "known": k, "priv": int(o["priv"])}
            if o["schools_per_100k"]:
                row["per100k"] = float(o["schools_per_100k"])
        for lv in ("pre", "prm", "sec"):
            if lv in v:
                row[f"{lv}_y"] = v[lv]["y"]
        if iso in pop:
            row["region"] = pop[iso]["wb_region"]
        if iso in reg:
            row["reg"] = reg[iso]
        if "n" in row or any(f"{lv}_y" in row for lv in ("pre", "prm", "sec")):
            rows.append(row)
    return {"rows": rows}


def main() -> None:
    la = read_json(INTERIM / "layer_a.json")
    vals, pop = la["values"], la["population"]
    osm = {}
    with open(PROCESSED / "osm_by_country.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["iso"]:
                osm[r["iso"]] = r

    recs, geoms = load_ne("50m")
    feats = []
    for r, g in sorted(zip(recs, geoms), key=lambda t: (t[0]["iso3"], t[0]["ADM0_A3"])):
        iso = r["iso3"]
        p = {"iso": iso, "a3": r["ADM0_A3"], "name": r["NAME_LONG"] or r["NAME"]}
        for lv, d in vals.get(iso, {}).items():
            p[f"{lv}_v"], p[f"{lv}_y"] = d["v"], d["y"]
            if d["f"]:
                p[f"{lv}_f"] = d["f"]
            if "pv" in d:
                p[f"{lv}_pv"], p[f"{lv}_py"] = d["pv"], d["py"]
        o = osm.get(iso)
        if o:
            p |= {k_out: int(o[k_in]) for k_out, k_in in (("osm_n", "n"), ("osm_known", "known"), ("osm_pub", "pub"),
                  ("osm_priv", "priv"), ("osm_privn", "privn"), ("osm_rel", "rel"), ("osm_com", "com"))}
            if o["schools_per_100k"]:
                p["osm_per100k"] = float(o["schools_per_100k"])
        if iso in pop:
            p["pop"], p["pop_y"] = pop[iso]["pop"], pop[iso]["pop_year"]
        parts = list(g.geoms) if hasattr(g, "geoms") else [g]
        big = max(parts, key=lambda q: q.area)
        p["bb"] = [round(v, 2) for v in big.bounds]
        geo = json.loads(shapely.to_geojson(g))
        geo["coordinates"] = rnd(geo["coordinates"])
        feats.append({"type": "Feature", "properties": p, "geometry": geo})
    out = SITE_DATA / "countries.geojson"
    write_json({"type": "FeatureCollection", "features": feats}, out, indent=None)

    # Place search: Natural Earth populated places.
    import pyogrio.raw
    meta_p, _f, _g, fields = pyogrio.raw.read(RAW / "naturalearth" / "ne_10m_populated_places_simple.zip",
                                              columns=["name", "nameascii", "adm0_a3", "longitude", "latitude", "pop_max"],
                                              read_geometry=False)
    col = {n: fields[i] for i, n in enumerate(meta_p["fields"])}
    places = sorted(
        ([str(col["name"][i]), str(col["nameascii"][i]), str(col["adm0_a3"][i]), round(float(col["longitude"][i]), 3),
          round(float(col["latitude"][i]), 3), int(col["pop_max"][i] or 0)] for i in range(len(col["name"]))),
        key=lambda r: (-r[5], r[0], r[2]))
    write_json(places, SITE_DATA / "places.json", indent=None)

    write_json(coverage(recs, vals, osm, pop), SITE_DATA / "coverage.json", indent=None)

    sa, ss, sg = (read_json(PROCESSED / f"stats_{k}.json") for k in ("layer_a", "schools", "grid"))
    meta = {
        "built_from": {
            "uis_release": f"{sa['uis_version']} ({sa['uis_publication_date'][:10]})",
            "uis_retrieved": manifest_entry("uis/ETOIP.1.PR.json").get("retrieved_utc", "")[:10],
            "osm_snapshot": ss["snapshot_date"],
            "osm_retrieved": manifest_entry("osm/schools_node.tsv").get("retrieved_utc", "")[:10],
            "worldbank_retrieved": manifest_entry("worldbank/SP.POP.TOTL.json").get("retrieved_utc", "")[:10],
        },
        "layer_a": sa["levels"],
        "layer_a_xcheck": sa["uis_vs_worldbank"],
        "schools": {k: ss[k] for k in ("n_ids_in_qlever", "n_no_geometry", "n_duplicates_within_osm",
                                         "n_schools_deduplicated", "n_known_type", "share_known_type",
                                         "share_private_among_known_broad", "share_private_among_known_narrow",
                                         "by_osm_group", "by_mgmt_type", "dedup_radius_m", "n_no_country")},
        "grid": sg["resolutions"],
        "points": read_json(PROCESSED / "stats_points.json")["by_category"],
        "by_region": sg["by_wb_region"],
    }
    write_json(meta, SITE_DATA / "meta.json")
    write_json(meta, PROCESSED / "summary.json")
    print(f"  {out.relative_to(SITE_DATA.parent.parent)}: {len(feats)} features, {out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
