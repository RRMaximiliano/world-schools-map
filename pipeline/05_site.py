"""Site data: country GeoJSON (Layer A values + OSM coverage) and meta.json (every number the page states).

Inputs  data/interim/layer_a.json, data/processed/osm_by_country.csv, data/processed/stats_*.json,
        data/raw/naturalearth/ne_50m_admin_0_countries.zip, data/raw/manifest.json
Outputs site/data/countries.geojson, site/data/meta.json, data/processed/summary.json
"""
from __future__ import annotations

import csv
import json

import shapely

from common import INTERIM, PROCESSED, RAW, SITE_DATA, manifest_entry, read_json, write_json
from geo import load_ne


def rnd(coords, nd=3):
    if isinstance(coords[0], (int, float)):
        return [round(coords[0], nd), round(coords[1], nd)]
    return [rnd(c, nd) for c in coords]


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
        p = {"iso": iso, "name": r["NAME_LONG"] or r["NAME"]}
        for lv, d in vals.get(iso, {}).items():
            p[f"{lv}_v"], p[f"{lv}_y"] = d["v"], d["y"]
            if d["f"]:
                p[f"{lv}_f"] = d["f"]
            if "pv" in d:
                p[f"{lv}_pv"], p[f"{lv}_py"] = d["pv"], d["py"]
        o = osm.get(iso)
        if o:
            p |= {"osm_n": int(o["n"]), "osm_known": int(o["known"]), "osm_priv": int(o["priv"]), "osm_privn": int(o["privn"])}
            if o["schools_per_100k"]:
                p["osm_per100k"] = float(o["schools_per_100k"])
        if iso in pop:
            p["pop"], p["pop_y"] = pop[iso]["pop"], pop[iso]["pop_year"]
        geo = json.loads(shapely.to_geojson(g))
        geo["coordinates"] = rnd(geo["coordinates"])
        feats.append({"type": "Feature", "properties": p, "geometry": geo})
    out = SITE_DATA / "countries.geojson"
    write_json({"type": "FeatureCollection", "features": feats}, out, indent=None)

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
