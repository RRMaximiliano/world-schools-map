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


def register_typed() -> dict:
    """Schools per country whose public or private status comes from an official register, using the markers that
    03b_registers.py writes into mgmt_type_raw (see 07_export.py, column type_source)."""
    import duckdb
    rows = duckdb.sql(f"""SELECT country_iso3, count(*) FROM '{PROCESSED / 'schools.parquet'}'
        WHERE mgmt_type <> 'unknown' AND (
              (source <> 'osm' AND coalesce(mgmt_type_raw, '') NOT LIKE '%| type from OSM operator:type=%')
           OR (source = 'osm' AND regexp_matches(coalesce(mgmt_type_raw, ''), '\\| type from [a-z0-9_]+:')))
        GROUP BY 1""").fetchall()
    return {iso: n for iso, n in rows if iso}


def public_inferred() -> dict:
    """Schools per country counted as public by the project owner's reading of a register category (group
    public_inferred, for example Sudan's "normal"); the country card shows them as a sub-level of public."""
    import duckdb
    rows = duckdb.sql(f"""SELECT country_iso3, count(*) FROM '{PROCESSED / 'schools.parquet'}'
        WHERE osm_group = 'public_inferred' GROUP BY 1""").fetchall()
    return {iso: n for iso, n in rows if iso}


def coverage(recs, vals, osm, pop, integrated: dict) -> dict:
    """Per-country coverage table for the page: mapped schools, tag coverage, UIS years, register status."""
    reg_typed, pub_inf = register_typed(), public_inferred()
    reg = {}
    with open(ROOT / "pipeline" / "sources" / "registry_status.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            reg[r["iso3"]] = {k: v for k, v in r.items() if v and k != "iso3"}
    for iso, metas in integrated.items():   # registers in the pipeline override the checked status
        # A country can have several registers. Names are joined, and every point register must have
        # a coverage note for this country's point-register coverage to be marked partial.
        points = [m for m in metas if m.get("kind") not in {"type_only", "approximate"}]
        uniq = lambda xs: "; ".join(dict.fromkeys(xs))  # noqa: E731
        reg[iso] = {**reg.get(iso, {}), "status": "integrated", "register_name": uniq(m["name"] for m in metas),
                    "publisher": uniq(m["publisher"] for m in metas), "register_url": metas[0]["url"],
                    "licence": uniq(m["licence"] for m in metas), "sources": [m["source"] for m in metas]}
        if all(m.get("kind") == "type_only" for m in metas):
            reg[iso]["type_only"] = True
        if any(m.get("public_only") for m in metas):   # lists public schools only: the non-state share is understated
            reg[iso]["public_only"] = True
        if points and all(m.get("coverage") for m in points):   # registers that cover only part of the country
            reg[iso]["coverage"] = uniq(m["coverage"] for m in points)
    names = {}
    for r in recs:
        names.setdefault(r["iso3"], r["NAME_LONG"] or r["NAME"])
    rows = []
    for iso in sorted(set(names) | {k for k in osm if k}):
        o, v = osm.get(iso), vals.get(iso, {})
        row = {"iso": iso, "name": names.get(iso, iso)}
        if o:
            n, k = int(o["n"]), int(o["known"])
            row |= {"n": n, "known": k, "priv": int(o["priv"]), "n_osm": int(o["n_osm"]), "n_register": int(o["n_register"]),
                    "reg_typed": reg_typed.get(iso, 0)}   # typed by an official register, not by an OpenStreetMap tag
            if pub_inf.get(iso):
                row["pub_inferred"] = pub_inf[iso]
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


def source_list(sr: dict) -> list[dict]:
    """Every source behind the page, with version, retrieval date, licence and the rows used."""
    me = manifest_entry
    out = [
        {"kind": "global", "name": "OpenStreetMap, amenity=school", "publisher": "OpenStreetMap contributors, via QLever (University of Freiburg)",
         "url": "https://www.openstreetmap.org/copyright", "licence": "ODbL 1.0", "version": f"planet of {read_json(PROCESSED / 'stats_schools.json')['snapshot_date']}",
         "retrieved": me("osm/schools_node.tsv").get("retrieved_utc", "")[:10],
         "rows": read_json(PROCESSED / "stats_schools.json")["n_schools_deduplicated"], "coverage": "World"},
        {"kind": "global", "name": "UNESCO Institute for Statistics, ETOIP.02.PR, ETOIP.1.PR, ETOIP.2T3.PR", "publisher": "UNESCO Institute for Statistics",
         "url": "https://uis.unesco.org", "licence": "CC BY-SA 3.0 IGO", "version": read_json(PROCESSED / "stats_layer_a.json")["uis_version"],
         "retrieved": me("uis/ETOIP.1.PR.json").get("retrieved_utc", "")[:10], "rows": None, "coverage": "World"},
        {"kind": "global", "name": "World Bank WDI: SE.PRE/PRM/SEC.PRIV.ZS (cross-check), SP.POP.TOTL", "publisher": "World Bank",
         "url": "https://data.worldbank.org", "licence": "CC BY 4.0", "version": "",
         "retrieved": me("worldbank/SP.POP.TOTL.json").get("retrieved_utc", "")[:10], "rows": None, "coverage": "World"},
        {"kind": "global", "name": "Natural Earth admin-0 countries and populated places", "publisher": "Natural Earth",
         "url": "https://www.naturalearthdata.com", "licence": "Public domain", "version": "5.x",
         "retrieved": me("naturalearth/ne_50m_admin_0_countries.zip").get("retrieved_utc", "")[:10], "rows": None, "coverage": "World"},
    ]
    for src, v in sorted(sr["sources"].items(), key=lambda kv: kv[1]["meta"]["country_iso3"]):
        m, ag = v["meta"], v.get("osm_tag_agreement") or {}
        out.append({"kind": "register", "source": src, "country_iso3": m["country_iso3"], "name": m["name"], "publisher": m["publisher"],
                    "url": m["url"], "licence": m["licence"], "licence_url": m.get("licence_url"), "version": str(m["reference_year"]),
                    "retrieved": v.get("retrieved", ""), "rows": v["build"]["n_schools"], "notes": m.get("notes", ""),
                    "osm_matched": v["n_osm_matched"], "osm_in_country": v["n_osm_schools_in_country"],
                    "agreement": ag.get("share_agree"), "agreement_n": ag.get("n_osm_typed_and_matched"),
                    "coverage": m.get("coverage"), "type_only": m.get("kind") == "type_only", "public_only": bool(m.get("public_only")),
                    "osm_typed": v.get("n_osm_typed"), "osm_ambiguous": v.get("n_osm_ambiguous")})
        if m.get("kind") == "approximate":
            out[-1].update(approximate=True, placed=v["n_register_added"], matched_by_name=v["n_register_matched_by_name"],
                           boundaries=m["boundaries"])
    return out


def write_sources_md(sources: list[dict]) -> None:
    hist = list(csv.DictReader(open(ROOT / "pipeline" / "sources" / "history.csv", encoding="utf-8")))
    L = ["# Sources", "", "Generated by `pipeline/05_site.py` from the build. Edit `pipeline/sources/history.csv` to add a history entry.", "",
         "## Global sources", "", "| Source | Publisher | Version | Retrieved | Licence | Rows used |", "|---|---|---|---|---|---:|"]
    for s in sources:
        if s["kind"] == "global":
            rows = "" if s["rows"] is None else f"{s['rows']:,}"
            L.append(f"| [{s['name']}]({s['url']}) | {s['publisher']} | {s['version']} | {s['retrieved']} | {s['licence']} | {rows} |")
    L += ["", "## Official school registers", "",
          "| Country | Register | Publisher | Reference year | Retrieved | Licence | Schools used | OpenStreetMap schools matched | OSM tag agrees with register |",
          "|---|---|---|---|---|---|---:|---:|---:|"]
    for s in sources:
        if s["kind"] == "register":
            ag = f"{100 * s['agreement']:.0f}% of {s['agreement_n']:,}" if s.get("agreement") is not None else ""
            used = (f"{s['rows']:,} listed; types only, no coordinates" if s.get("type_only") else f"{s['rows']:,}")
            matched = (f"{s['osm_typed']:,} of {s['osm_in_country']:,} typed by name" if s.get("type_only")
                       else f"{s['osm_matched']:,} of {s['osm_in_country']:,}")
            if s.get("approximate"):
                used = f"{s['placed']:,} placed within their localities"
                matched = f"{s['matched_by_name']:,} matched by name ({s['osm_typed']:,} typed)"
            L.append(f"| {s['country_iso3']} | [{s['name']}]({s['url']}) | {s['publisher']} | {s['version']} | {s['retrieved']} | "
                     f"{s['licence']} | {used} | {matched} | {ag} |")
    L += ["", "Register notes:", ""] + [f"- **{s['country_iso3']}**: {s['notes']}" for s in sources if s["kind"] == "register" and s.get("notes")]
    for s in sources:
        if s.get("boundaries"):
            b = s["boundaries"]
            L.append(f"- **{s['country_iso3']} locality boundaries**: [{b['name']}]({b['url']}), "
                     f"{b['publisher']} ([{b['licence']}]({b['licence_url']})). Used to generate approximate coordinates.")
    L += ["", "## History", "", "| Date | Change |", "|---|---|"] + [f"| {h['date']} | {h['change']} |" for h in hist]
    (ROOT / "SOURCES.md").write_text("\n".join(L) + "\n", encoding="utf-8")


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

    sr = read_json(PROCESSED / "stats_registers.json")
    integrated: dict[str, list] = {}
    for src in sorted(sr["sources"]):
        integrated.setdefault(sr["sources"][src]["meta"]["country_iso3"], []).append(sr["sources"][src]["meta"])
    write_json(coverage(recs, vals, osm, pop, integrated), SITE_DATA / "coverage.json", indent=None)
    sources = source_list(sr)
    write_sources_md(sources)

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
        "registers": {"n_osm": sr["n_osm"], "n_osm_matched": sr["n_osm_matched"], "n_register": sr["n_register"],
                      "n_combined": sr["n_combined"], "match_rule": sr["match_rule"]},
        "sources": sources,
    }
    write_json(meta, SITE_DATA / "meta.json")
    write_json(meta, PROCESSED / "summary.json")
    print(f"  {out.relative_to(SITE_DATA.parent.parent)}: {len(feats)} features, {out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
