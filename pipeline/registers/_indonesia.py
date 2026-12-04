"""Common validation for Indonesian point registers."""
from __future__ import annotations

from collections import Counter
from math import isfinite

import duckdb

from common import DropLog
from registers import load_crosswalk, write_points

LEVELS = {
    "SD": "primary", "MI": "primary", "SMP": "secondary", "MTs": "secondary",
    "SMA": "secondary", "SMK": "secondary", "MA": "secondary", "SLB": "unknown",
    "SPK": "unknown",
}


def write_schools(meta: dict, schools, bbox: tuple, log: DropLog, placeholders=frozenset()) -> dict:
    source = meta["source"]
    crosswalk = load_crosswalk(source)
    lon_min, lon_max, lat_min, lat_max = bbox
    rows = []
    unmapped: Counter[str] = Counter()
    for record_id, sid, name, form, raw, lat, lon in schools:
        if form not in LEVELS:
            log.add(source, record_id, "register_out_of_scope", form)
            continue
        if not sid:
            log.add(source, record_id, "register_missing_school_id", name)
            continue
        if (lat is None or lon is None or not isfinite(lat) or not isfinite(lon)
                or (lat, lon) == (0, 0)):
            log.add(source, record_id, "register_invalid_or_missing_coordinates", f"{lat},{lon}")
            continue
        if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
            log.add(source, record_id, "register_coordinates_outside_country", f"Outside coverage: {lat},{lon}")
            continue
        if (lat, lon) in placeholders:
            log.add(source, record_id, "register_placeholder_coordinates", f"{name}: {lat},{lon}")
            continue
        category = crosswalk.get(raw)
        if category is None:
            unmapped[raw] += 1
            category = {"mgmt_type": "unknown", "group": "unknown"}
        rows.append({"source_id": sid, "name": name, "level": LEVELS[form], "mgmt_type_raw": raw,
                     "lat": lat, "lon": lon, "mgmt_type": category["mgmt_type"], "group": category["group"]})

    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} schools")

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg AS
            SELECT *, ? AS source, ? AS country_iso3, ?::INTEGER AS year
            FROM (SELECT unnest(?::STRUCT(
                source_id VARCHAR, name VARCHAR, level VARCHAR, mgmt_type_raw VARCHAR,
                lat DOUBLE, lon DOUBLE, mgmt_type VARCHAR, "group" VARCHAR
            )[], recursive := true))
        """, [source, meta["country_iso3"], meta["reference_year"], rows])
        return write_points(con, "reg", meta, log)
