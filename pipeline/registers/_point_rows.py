"""Common validation for registers parsed as individual point records."""
from collections import Counter
from math import isfinite

import duckdb

from registers import load_crosswalk, write_points


def coordinate(value):
    """Parse a numeric cell or a decimal string; leave invalid cells to write_points."""
    try:
        return float(str(value).strip().replace(",", "."))
    except ValueError:
        return None


def build_points(rows, meta, bbox, log):
    """Write (id, name, level, management, latitude, longitude) rows after scope filtering."""
    source = meta["source"]
    crosswalk = load_crosswalk(source)
    unmapped = Counter()
    records = []
    west, east, south, north = bbox
    for sid, name, level, raw_type, lat, lon in rows:
        lat, lon = coordinate(lat), coordinate(lon)
        valid = (lat is not None and lon is not None and isfinite(lat) and isfinite(lon)
                 and -90 <= lat <= 90 and -180 <= lon <= 180
                 and (abs(lat) >= 1e-6 or abs(lon) >= 1e-6))
        if valid and not (west <= lon <= east and south <= lat <= north):
            log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
            continue
        classes = crosswalk.get(raw_type)
        if classes is None:
            unmapped[raw_type] += 1
            mgmt, group = "unknown", "unknown"
        else:
            mgmt, group = classes["mgmt_type"], classes["group"]
        records.append((source, sid, meta["country_iso3"], lat, lon, level, raw_type, mgmt,
                        meta["reference_year"], name, group))
    for value, count in sorted(unmapped.items(), key=lambda item: str(item[0])):
        log.add(source, value, "register_unmapped_management_value_flag", f"{count} records; mapped to unknown")

    with duckdb.connect() as con:
        con.execute("""CREATE TABLE reg (
            source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
            level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR
        )""")
        if records:
            con.executemany("INSERT INTO reg VALUES (?,?,?,?,?,?,?,?,?,?,?)", records)
        return write_points(con, "reg", meta, log)
