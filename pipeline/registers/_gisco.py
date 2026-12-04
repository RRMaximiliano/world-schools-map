"""Shared reader for Eurostat GISCO's country CSVs of official school locations."""
import csv
import re
from collections import Counter, defaultdict

import common
from registers import raw_dir
from registers._point_rows import build_points, coordinate

BASE = "https://gisco-services.ec.europa.eu/pub/education"
METADATA = f"{BASE}/metadata.pdf"
SCHOOL_LEVELS = {"1", "2", "3"}


def country_csv(iso2, release):
    return f"{BASE}/{release}/csv/{iso2}.csv"


def _raw_path(meta):
    url = meta["download_urls"][0]
    release, _, filename = url.rsplit("/", 3)[-3:]
    return raw_dir(meta) / f"{filename.removesuffix('.csv')}-{release}.csv"


def fetch(meta, refresh):
    common.fetch(meta["download_urls"][0], _raw_path(meta), refresh=refresh)


def _level(levels):
    if levels == {"1"}:
        return "primary"
    return "multiple" if "1" in levels else "secondary"


def _location(row):
    return tuple(" ".join(row[key].casefold().split()) for key in (
        "city", "postcode", "street", "house_number", "address"
    ))


def build(meta, bbox, log, *, exclude=None, in_coverage=None, levels_for=None, management=None, site_key=None):
    """Use ISCED 1–3, keeping separately identified schools that share an address."""
    source = meta["source"]
    iso2 = meta["download_urls"][0].rsplit("/", 1)[1].removesuffix(".csv")
    with _raw_path(meta).open(encoding="utf-8-sig", newline="") as stream:
        rows = sorted(csv.DictReader(stream), key=lambda row: row["id"])
    drop_start = len(log.rows)
    sites = {}
    addresses_at_point = defaultdict(set)
    for row in rows:
        sid = row["id"]
        if row["cntr_id"] != iso2:
            log.add(source, sid, "register_wrong_country_code", row["cntr_id"])
            continue
        # Some releases use semicolons for combinations of levels offered at a site.
        levels = (set(levels_for(row)) if levels_for else
                  SCHOOL_LEVELS.intersection(re.split("[-;]", row["levels"].strip())))
        if not levels:
            log.add(source, sid, "register_out_of_scope", f"ISCED {row['levels']!r}")
            continue
        if exclude and (drop := exclude(row)):
            log.add(source, sid, *drop)
            continue
        if in_coverage and not in_coverage(row):
            log.add(source, sid, "register_outside_coverage", meta["coverage"])
            continue
        if row["geo_qual"] == "-2":
            log.add(source, sid, "register_not_geocoded", row["geo_qual"])
            continue
        name = row["site_name"].strip() or row["name"].strip()
        raw = row["public_private"].strip().upper()
        if management:
            raw = management(row, raw)
        lat, lon = coordinate(row["lat"]), coordinate(row["lon"])
        address = _location(row)
        if address[2] or address[4]:
            addresses_at_point[lat, lon].add(address)
        # Exact duplicates can offer different levels. Avoid collapsing schools across
        # addresses, or mixing distinct operator types at a shared location.
        label = site_key(row) if site_key else name.casefold()
        if label and lat is not None and lon is not None:
            key = (label, address, lat, lon, raw)
        else:
            key = (sid,)
        if key in sites:
            prior = sites[key]
            prior[2].update(levels)
            log.add(source, sid, "register_collapsed_to_site", prior[0])
        else:
            sites[key] = (sid, name, levels, raw, lat, lon)

    records = []
    for sid, name, levels, raw, lat, lon in sites.values():
        if len(addresses_at_point.get((lat, lon), ())) > 1:
            log.add(source, sid, "register_geocode_shared_by_addresses_flag", f"{lat},{lon}")
        records.append((sid, name or None, _level(levels), raw, lat, lon))
    stats = build_points(records, meta, bbox, log)
    stats["n_source_rows"] = len(rows)
    stats["by_log_reason"] = dict(sorted(Counter(row["reason"] for row in log.rows[drop_start:]).items()))
    return stats
