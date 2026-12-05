"""Official school registers: one module per source, all writing the common schema.

Contract for a register module, pipeline/registers/<source>.py:

    META = {
        "source": "us_nces",              # short id, also the module name
        "country_iso3": "USA",
        "name": "...", "publisher": "...", "url": "landing page",
        "download_urls": ["..."],         # what fetch() downloads
        "licence": "...", "licence_url": "..." or None,
        "reference_year": 2025,           # year the register describes
        "notes": "one or two sentences on scope and caveats",
    }
    def fetch(refresh: bool) -> None      # download into raw_dir(META) with common.fetch (records the manifest)
    def build(log: DropLog) -> dict       # write the register with write_points(); return its stats dict

Each module translates its own management codes with pipeline/crosswalks/<source>.csv (columns value, mgmt_type,
group, note) loaded through load_crosswalk(), so every classification decision is in a reviewable file.

`group` drives the map colours and takes the same values as the OpenStreetMap layer: public, private, religious,
community (community or NGO), unknown. `mgmt_type` is the UIS/OECD class: public, private_government_dependent,
private_independent, private_unspecified, unknown.
"""
from __future__ import annotations

import csv
import importlib
import pkgutil
from pathlib import Path

import duckdb

from common import CROSSWALKS, INTERIM, RAW, DropLog

# public_inferred: public by the project owner's reading of a register category that does not say "government"
# (Sudan's "normal"); it counts as public everywhere and stays distinguishable in tooltips, cards and downloads.
GROUPS = {"public", "public_inferred", "private", "religious", "community", "unknown"}
MGMT = {"public", "private_government_dependent", "private_independent", "private_unspecified", "unknown"}
COLUMNS = ["source", "source_id", "country_iso3", "lat", "lon", "level", "mgmt_type_raw", "mgmt_type", "year",
           "name", "group"]


def raw_dir(meta: dict) -> Path:
    d = RAW / "registers" / meta["source"]
    d.mkdir(parents=True, exist_ok=True)
    return d


def out_path(source: str) -> Path:
    d = INTERIM / "registers"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{source}.parquet"


def load_crosswalk(source: str) -> dict[str, dict]:
    """value -> {mgmt_type, group, note}; validates every row."""
    path = CROSSWALKS / f"{source}.csv"
    out = {}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            assert r["mgmt_type"] in MGMT, f"{path}: bad mgmt_type {r['mgmt_type']!r}"
            assert r["group"] in GROUPS, f"{path}: bad group {r['group']!r}"
            out[r["value"]] = r
    return out


def write_points(con: duckdb.DuckDBPyConnection, table: str, meta: dict, log: DropLog) -> dict:
    """Validate a register table that has COLUMNS, log and drop bad rows, write it sorted. Returns stats.

    Drops: missing or out-of-range coordinates, exactly (0, 0), repeated source_id (keeps the first by sort order).
    """
    src = meta["source"]
    con.execute("SET threads = 1")   # multi-threaded parquet writes split row groups differently run to run
    cols = [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()]
    missing = [c for c in COLUMNS if c not in cols]
    assert not missing, f"{src}: missing columns {missing}"
    bad = con.execute(f"""SELECT source_id, coalesce(lat::VARCHAR, 'NULL') || ',' || coalesce(lon::VARCHAR, 'NULL')
        FROM {table} WHERE lat IS NULL OR lon IS NULL OR NOT isfinite(lat) OR NOT isfinite(lon)
           OR lat NOT BETWEEN -90 AND 90 OR lon NOT BETWEEN -180 AND 180 OR (abs(lat) < 1e-6 AND abs(lon) < 1e-6)
        ORDER BY 1""").fetchall()
    for sid, d in bad:
        log.add(src, sid, "register_invalid_or_missing_coordinates", d)
    con.execute(f"""CREATE OR REPLACE TABLE _ok AS SELECT * FROM {table}
        WHERE lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180 AND isfinite(lat) AND isfinite(lon)
          AND NOT (abs(lat) < 1e-6 AND abs(lon) < 1e-6)""")
    dups = con.execute("SELECT source_id, count(*) FROM _ok GROUP BY 1 HAVING count(*) > 1 ORDER BY 1").fetchall()
    for sid, n in dups:
        log.add(src, sid, "register_repeated_source_id", f"{n} rows; kept the first")
    con.execute("""CREATE OR REPLACE TABLE _ok AS SELECT * FROM _ok
        QUALIFY row_number() OVER (PARTITION BY source_id ORDER BY lat, lon, name) = 1""")
    bad_class = con.execute("SELECT count(*) FROM _ok WHERE mgmt_type NOT IN ('public','private_government_dependent',"
                            "'private_independent','private_unspecified','unknown') OR \"group\" NOT IN "
                            "('public','private','religious','community','unknown')").fetchone()[0]
    assert bad_class == 0, f"{src}: {bad_class} rows with an unknown mgmt_type or group"
    out = out_path(src)
    con.execute(f"""COPY (SELECT {', '.join('"group"' if c == 'group' else c for c in COLUMNS)} FROM _ok
        ORDER BY source_id) TO '{out}' (FORMAT parquet, COMPRESSION zstd)""")
    n = con.execute("SELECT count(*) FROM _ok").fetchone()[0]
    by = dict(con.execute('SELECT "group", count(*) FROM _ok GROUP BY 1 ORDER BY 2 DESC').fetchall())
    by_m = dict(con.execute("SELECT mgmt_type, count(*) FROM _ok GROUP BY 1 ORDER BY 2 DESC").fetchall())
    return {"n_schools": n, "n_bad_coordinates": len(bad), "n_repeated_ids": len(dups), "by_group": by, "by_mgmt_type": by_m}


# ---------------------------------------------------------------------------------------------------------------
# Type-only registers: full school lists with public/private status and a municipality, but no coordinates.
# They add no schools. 03b_registers.py gives their type to OpenStreetMap schools in the same municipality whose
# names match closely and uniquely. A type-only module sets META["kind"] = "type_only" and provides:
#     fetch(refresh)                        downloads the register and the municipal boundaries it needs
#     build(log) -> dict                    writes write_type_only(); returns its stats
#     admin_codes(lat, lon) -> list         municipality code for each point (None outside), same codes as the register
#     normalize(name) -> str                core of a school name for matching (generic words such as "school" removed)
# Approximate registers share this contract and provide admin_polygons() -> dict of codes to WGS84 polygons.
TYPE_ONLY_COLUMNS = ["source", "source_id", "country_iso3", "admin_code", "name", "level", "mgmt_type_raw",
                     "mgmt_type", "year", "group"]


def write_type_only(con: duckdb.DuckDBPyConnection, table: str, meta: dict, log: DropLog) -> dict:
    """Write a register without coordinates. Approximate registers can place schools without names."""
    src = meta["source"]
    con.execute("SET threads = 1")
    cols = [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()]
    missing = [c for c in TYPE_ONLY_COLUMNS if c not in cols]
    assert not missing, f"{src}: missing columns {missing}"
    eligible = "true"
    if meta.get("kind") != "approximate":
        eligible = "admin_code IS NOT NULL AND name IS NOT NULL AND trim(name) <> ''"
        for sid, in con.execute(f"SELECT source_id FROM {table} WHERE NOT ({eligible}) ORDER BY 1").fetchall():
            log.add(src, sid, "register_no_municipality_or_name", "")
    con.execute(f"""CREATE OR REPLACE TABLE _ok AS SELECT * FROM {table}
        WHERE {eligible}
        QUALIFY row_number() OVER (PARTITION BY source_id ORDER BY admin_code, name) = 1""")
    out = out_path(src)
    con.execute(f"""COPY (SELECT {', '.join('"group"' if c == 'group' else c for c in TYPE_ONLY_COLUMNS)} FROM _ok
        ORDER BY source_id) TO '{out}' (FORMAT parquet, COMPRESSION zstd)""")
    n = con.execute("SELECT count(*) FROM _ok").fetchone()[0]
    by_m = dict(con.execute("SELECT mgmt_type, count(*) FROM _ok GROUP BY 1 ORDER BY 2 DESC").fetchall())
    return {"n_schools": n, "by_mgmt_type": by_m, "n_municipalities": con.execute("SELECT count(DISTINCT admin_code) FROM _ok").fetchone()[0]}


def modules():
    """All register modules in pipeline/registers, sorted by name."""
    here = Path(__file__).parent
    names = sorted(m.name for m in pkgutil.iter_modules([str(here)]) if not m.name.startswith("_"))
    return [importlib.import_module(f"registers.{n}") for n in names]
