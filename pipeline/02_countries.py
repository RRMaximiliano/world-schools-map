"""Layer A: private share of enrolment by country and level, latest available year.

Estimand: for each country and level of education, the percentage of enrolled students who attend private
institutions (UIS: institutions controlled and managed by a non-governmental organisation, such as a church, a trade
union or a business, whether or not they receive public funding), in the latest school year with a reported value.
The latest year differs across countries. Every value carries its own year, and the map says so.

Primary source: UNESCO Institute for Statistics (UIS), ETOIP.02.PR / ETOIP.1.PR / ETOIP.2T3.PR.
Cross-check: World Bank SE.PRE.PRIV.ZS / SE.PRM.PRIV.ZS / SE.SEC.PRIV.ZS (the World Bank republishes UIS series).
UIS 'year' is the calendar year in which the school year ends.

Inputs  data/raw/uis/*.json, data/raw/worldbank/*.json, data/raw/naturalearth/ne_50m_admin_0_countries.zip
Outputs data/processed/private_enrolment_latest.csv    one row per country/territory with any value
        data/processed/private_enrolment_all_years.csv every UIS country-year-level value
        data/processed/stats_layer_a.json
        data/interim/layer_a.json                     values keyed by Natural Earth iso3, for the site build
        data/logs/drops_layer_a.csv
"""
from __future__ import annotations

import csv
import json

from common import INTERIM, PROCESSED, RAW, DropLog, write_json
from geo import load_ne

LEVELS = {  # key: (UIS indicator, World Bank indicator, label)
    "pre": ("ETOIP.02.PR", "SE.PRE.PRIV.ZS", "Pre-primary"),
    "prm": ("ETOIP.1.PR", "SE.PRM.PRIV.ZS", "Primary"),
    "sec": ("ETOIP.2T3.PR", "SE.SEC.PRIV.ZS", "Secondary"),
}


# A latest value this many percentage points away from the previous observation is flagged on the map as a possible
# reclassification (e.g. the Netherlands 2022 -> 2024) rather than silently shown as a level.
JUMP_PP = 20.0


def year_bin(y: int) -> str:
    return "2020+" if y >= 2020 else "2015-2019" if y >= 2015 else "2010-2014" if y >= 2010 else "before 2010"


def load_uis(ind: str) -> dict[str, dict]:
    """Latest value per geoUnit, with its year, UIS qualifier/magnitude flags and data-source footnote."""
    recs = json.loads((RAW / "uis" / f"{ind}.json").read_text())["records"]
    by: dict[str, list] = {}
    for r in recs:
        if r["value"] is None:
            continue
        by.setdefault(r["geoUnit"], []).append(r)
    out = {}
    for g, rs in by.items():
        rs.sort(key=lambda r: r["year"])
        last = rs[-1]
        src = "; ".join(f["value"] for f in (last.get("footnotes") or []) if f.get("subtype") == "Data sources")
        prev = rs[-2] if len(rs) > 1 else None
        out[g] = {"value": float(last["value"]), "year": int(last["year"]), "qualifier": last["qualifier"] or "",
                  "prev_value": float(prev["value"]) if prev else None, "prev_year": int(prev["year"]) if prev else None,
                  "jump": prev is not None and abs(float(last["value"]) - float(prev["value"])) >= JUMP_PP,
                  "magnitude": last["magnitude"] or "", "source_note": src,
                  "first_year": int(rs[0]["year"]), "n_years": len(rs), "series": [(int(r["year"]), float(r["value"])) for r in rs]}
    return out


def load_wb(ind: str, countries: set[str]) -> dict[str, dict[int, float]]:
    _meta, rows = json.loads((RAW / "worldbank" / f"{ind}.json").read_text())
    out: dict[str, dict[int, float]] = {}
    for r in rows:
        code = r["countryiso3code"]
        if r["value"] is None or code not in countries:
            continue
        out.setdefault(code, {})[int(r["date"])] = float(r["value"])
    return out


def main() -> None:
    log = DropLog("layer_a")
    wbc = json.loads((RAW / "worldbank" / "countries.json").read_text())[1]
    wb_countries = {c["id"]: c for c in wbc if c["region"]["value"] != "Aggregates"}

    recs, _ = load_ne("50m")
    for r in recs:
        r["wb_code"] = next((c for c in r["wb_candidates"] if c in wb_countries), "")
    ne_iso = {r["iso3"] for r in recs}
    ne_name = {}
    for r in recs:
        ne_name.setdefault(r["iso3"], r["NAME_LONG"] or r["NAME"])

    # Population (World Bank SP.POP.TOTL, latest year) for mapping-density figures, keyed by NE iso3.
    _m, pop_rows = json.loads((RAW / "worldbank" / "SP.POP.TOTL.json").read_text())
    pop_wb: dict[str, tuple[int, float]] = {}
    for r in pop_rows:
        c = r["countryiso3code"]
        if r["value"] is None or c not in wb_countries:
            continue
        if c not in pop_wb or int(r["date"]) > pop_wb[c][0]:
            pop_wb[c] = (int(r["date"]), float(r["value"]))

    uis = {lv: load_uis(v[0]) for lv, v in LEVELS.items()}
    wb = {lv: load_wb(v[1], set(wb_countries)) for lv, v in LEVELS.items()}

    units = sorted(set().union(*[set(u) for u in uis.values()]))
    for g in units:
        if g not in ne_iso:
            has = ",".join(lv for lv in LEVELS if g in uis[lv])
            log.add("uis", g, "uis_unit_without_separate_boundary",
                    f"levels {has}; not drawn (no separate Natural Earth 1:50m polygon, e.g. French overseas "
                    "departments are part of France's polygon, former Netherlands Antilles)")
    for r in recs:
        if not any(r["iso3"] in uis[lv] for lv in LEVELS):
            log.add("naturalearth", r["iso3"], "boundary_without_uis_value",
                    f"{r['NAME']} ({r['TYPE']}); drawn as no data")

    # Cross-check UIS against the World Bank on identical country-years.
    xcheck = {}
    for lv in LEVELS:
        diffs = []
        for g, d in uis[lv].items():
            w = wb[lv].get(g, {})
            for y, v in d["series"]:
                if y in w:
                    diffs.append(abs(v - w[y]))
        diffs.sort()
        xcheck[lv] = {"n_country_years_in_both": len(diffs),
                      "share_within_0.1pp": round(sum(x <= 0.1 for x in diffs) / len(diffs), 4) if diffs else None,
                      "max_abs_diff_pp": round(diffs[-1], 3) if diffs else None}

    layer = {}
    out_rows = []
    for g in units:
        row = {"iso3": g, "name": ne_name.get(g) or wb_countries.get(g, {}).get("name", g), "has_boundary": g in ne_iso}
        for lv in LEVELS:
            d = uis[lv].get(g)
            wl = wb[lv].get(g, {})
            wy = max(wl) if wl else None
            row |= {f"{lv}_private_pct": round(d["value"], 2) if d else "", f"{lv}_year": d["year"] if d else "",
                    f"{lv}_flag": (d["qualifier"] or d["magnitude"]) if d else "",
                    f"{lv}_first_year": d["first_year"] if d else "", f"{lv}_n_years": d["n_years"] if d else "",
                    f"{lv}_prev_pct": round(d["prev_value"], 2) if d and d["prev_value"] is not None else "",
                    f"{lv}_prev_year": d["prev_year"] if d and d["prev_year"] else "",
                    f"{lv}_jump_flag": int(d["jump"]) if d else "",
                    f"{lv}_uis_source_note": d["source_note"] if d else "",
                    f"{lv}_wb_latest_pct": round(wl[wy], 2) if wy else "", f"{lv}_wb_latest_year": wy or ""}
        out_rows.append(row)
        if g in ne_iso:
            layer[g] = {}
            for lv in LEVELS:
                d = uis[lv].get(g)
                if not d:
                    continue
                layer[g][lv] = {"v": round(d["value"], 1), "y": d["year"], "f": d["qualifier"] or d["magnitude"]}
                if d["jump"]:
                    layer[g][lv] |= {"pv": round(d["prev_value"], 1), "py": d["prev_year"]}
    pop_by_iso = {}
    for r in recs:
        if r["wb_code"] in pop_wb and r["iso3"] not in pop_by_iso:
            pop_by_iso[r["iso3"]] = {"pop": int(pop_wb[r["wb_code"]][1]), "pop_year": pop_wb[r["wb_code"]][0],
                                     "wb_code": r["wb_code"], "wb_region": wb_countries[r["wb_code"]]["region"]["value"].strip()}

    with open(PROCESSED / "private_enrolment_latest.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0]))
        w.writeheader()
        w.writerows(out_rows)
    with open(PROCESSED / "private_enrolment_all_years.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["iso3", "level", "year", "private_pct", "uis_indicator"])
        for lv in LEVELS:
            for g in sorted(uis[lv]):
                for y, v in uis[lv][g]["series"]:
                    w.writerow([g, lv, y, round(v, 4), LEVELS[lv][0]])
    write_json({"values": layer, "population": pop_by_iso}, INTERIM / "layer_a.json", indent=None)

    version = json.loads((RAW / "uis" / "version.json").read_text())
    stats = {"source": "UIS", "uis_version": version.get("version"), "uis_publication_date": version.get("publicationDate"),
             "levels": {}, "uis_vs_worldbank": xcheck}
    for lv, (ind, wind, name) in LEVELS.items():
        ys = [d["year"] for d in uis[lv].values()]
        drawn = [g for g in uis[lv] if g in ne_iso]
        dys = sorted(uis[lv][g]["year"] for g in drawn)
        bins: dict[str, int] = {}
        for y in dys:
            bins[year_bin(y)] = bins.get(year_bin(y), 0) + 1
        stats["levels"][lv] = {
            "name": name, "uis_indicator": ind, "worldbank_indicator": wind,
            "n_units_with_data": len(ys), "n_units_drawn_on_map": len(drawn),
            "drawn_latest_year_min": dys[0], "drawn_latest_year_max": dys[-1], "drawn_latest_year_median": dys[len(dys) // 2],
            "drawn_latest_year_bins": dict(sorted(bins.items())),
            "n_flagged_nil_or_na": sum(1 for g in drawn if uis[lv][g]["magnitude"]),
            "n_flagged_estimate": sum(1 for g in drawn if uis[lv][g]["qualifier"]),
            "jump_flagged": sorted(g for g in drawn if uis[lv][g]["jump"]),
            "worldbank_n_countries_with_data": len(wb[lv]),
            "worldbank_latest_year_max": max(max(v) for v in wb[lv].values()),
        }
    write_json(stats, PROCESSED / "stats_layer_a.json")
    log.write()
    for lv, s in stats["levels"].items():
        print(f"  {lv}: {s['n_units_drawn_on_map']} drawn ({s['n_units_with_data']} UIS units), latest year "
              f"{s['drawn_latest_year_min']}-{s['drawn_latest_year_max']} (median {s['drawn_latest_year_median']}) "
              f"{s['drawn_latest_year_bins']}")
    print("  UIS vs World Bank:", xcheck)


if __name__ == "__main__":
    main()
