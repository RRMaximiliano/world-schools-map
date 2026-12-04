"""Shared build for US territories' public schools from the NCES EDGE geocode file (pr_nces, vi_nces, gu_nces, as_nces, mp_nces).

The EDGE 2024-25 geocode file covers the CCD universe of operational public schools in the states and the
territories. OpenStreetMap places territory schools in their own countries (PRI, VIR, GUM, ASM, MNP), so their register points need
the territory's country code to be matched; us_nces leaves these territories out. EDGE has no school type or grade
span, so every public school is kept with level unknown, as in us_nces.
"""
from __future__ import annotations

import duckdb

from common import DropLog, fetch as _fetch
from registers import load_crosswalk, raw_dir, write_points
from registers.us_nces import PUB_COLS, PUB_TXT, PUB_YEAR, PUB_ZIP

EDGE_URL = "https://nces.ed.gov/programs/edge/data/EDGE_GEOCODE_PUBLICSCH_2425.zip"


def meta(source: str, iso3: str, place: str) -> dict:
    return {
        "source": source,
        "country_iso3": iso3,
        "public_only": True,   # EDGE lists public schools only
        "name": f"NCES EDGE public school locations 2024-25 ({place})",
        "publisher": "National Center for Education Statistics (NCES), U.S. Department of Education",
        "url": "https://nces.ed.gov/programs/edge/Geographic/SchoolLocations",
        "download_urls": [EDGE_URL],
        "licence": "Public domain (U.S. federal government work)",
        "licence_url": "https://www.usa.gov/government-copyright",
        "reference_year": PUB_YEAR,
        "coverage": "public schools only",
        "notes": (f"Every operational public school of {place} in the EDGE 2024-25 geocode file (the CCD universe; no "
                  "type or grade field, so level is unknown). Private schools are not in EDGE."),
    }


def fetch(m: dict, refresh: bool) -> None:
    _fetch(EDGE_URL, raw_dir(m) / PUB_ZIP, refresh=refresh, note="NCES EDGE public school geocodes 2024-25")


def build(m: dict, state: str, bbox: tuple, log: DropLog) -> dict:
    import zipfile
    src = m["source"]
    d = raw_dir(m)
    out = d / "extract" / PUB_TXT
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(d / PUB_ZIP) as z:
        out.write_bytes(z.read(PUB_TXT))
    con = duckdb.connect()
    cols = ", ".join(f"'{c}': 'VARCHAR'" for c in PUB_COLS)
    con.execute(f"""CREATE TABLE pub AS SELECT * FROM read_csv('{out}', delim='|', header=false, quote='"', escape='"',
        encoding='utf-8', columns={{{cols}}}) WHERE STATE = '{state}'""")
    xw = load_crosswalk(src)["public"]
    lon0, lon1, lat0, lat1 = bbox
    con.execute(f"""CREATE TABLE pts AS SELECT '{src}' AS source, 'pub:' || NCESSCH AS source_id,
            '{m['country_iso3']}' AS country_iso3, TRY_CAST(LAT AS DOUBLE) AS lat, TRY_CAST(LON AS DOUBLE) AS lon,
            'unknown' AS level, 'public' AS mgmt_type_raw, '{xw['mgmt_type']}' AS mgmt_type, {PUB_YEAR}::INTEGER AS year,
            trim(NAME) AS name, '{xw['group']}' AS "group" FROM pub ORDER BY source_id""")
    for sid, lat, lon in con.execute(f"""SELECT source_id, lat, lon FROM pts WHERE lat IS NOT NULL AND lon IS NOT NULL
            AND NOT (lon BETWEEN {lon0} AND {lon1} AND lat BETWEEN {lat0} AND {lat1}) ORDER BY 1""").fetchall():
        log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
    con.execute(f"""DELETE FROM pts WHERE lat IS NOT NULL AND lon IS NOT NULL
            AND NOT (lon BETWEEN {lon0} AND {lon1} AND lat BETWEEN {lat0} AND {lat1})""")
    stats = write_points(con, "pts", m, log)
    con.close()
    return stats
