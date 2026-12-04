"""Write management-only rows and look up the municipality containing a point."""
from collections import Counter
import json
import re
import unicodedata

import duckdb
import numpy as np
import shapely

from registers import load_crosswalk, write_type_only


def words(text):
    text = unicodedata.normalize("NFKD", str(text or "").casefold())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.findall(r"[^\W_]+", text)


def codes_at(tree, codes, lat, lon):
    """Return the lowest municipality code at a shared boundary."""
    points = shapely.points(lon, lat)
    point_indices, shape_indices = tree.query(points, predicate="intersects")
    out = [None] * len(points)
    for point, code in sorted(zip(point_indices.tolist(), codes[shape_indices].tolist())):
        if out[point] is None:
            out[point] = code
    return out


def build_types(rows, meta, log):
    """Write (id, municipality, name, level, raw management) rows."""
    source = meta["source"]
    crosswalk = load_crosswalk(source)
    unmapped = Counter()
    records = []
    for sid, code, name, level, raw_type in rows:
        classes = crosswalk.get(raw_type)
        if classes is None:
            unmapped[raw_type] += 1
            mgmt, group = "unknown", "unknown"
        else:
            mgmt, group = classes["mgmt_type"], classes["group"]
        records.append((source, sid, meta["country_iso3"], code, name, level, raw_type, mgmt,
                        meta["reference_year"], group))
    for value, count in sorted(unmapped.items()):
        log.add(source, value, "register_unmapped_management_value_flag", f"{count} records; mapped to unknown")
    with duckdb.connect() as con:
        con.execute("""CREATE TABLE reg (
            source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR, name VARCHAR,
            level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR
        )""")
        if records:
            con.executemany("INSERT INTO reg VALUES (?,?,?,?,?,?,?,?,?,?)", records)
        return write_type_only(con, "reg", meta, log)


def polygon_index(features, code_field):
    codes = np.asarray([str(f["properties"][code_field]) for f in features], dtype=object)
    geoms = shapely.from_geojson([json.dumps(f["geometry"]) for f in features])
    return shapely.STRtree(shapely.make_valid(geoms)), codes
