"""United States: NCES EDGE public school geocodes (2024-25) and the Private School Universe Survey (2023-24).

Public schools come from the EDGE geocode file, which covers the CCD universe of operational public schools. It
has no school type or grade span, so every public school is kept and its level is 'unknown'. Private schools come
from the PSS public-use file; kindergarten-terminal schools (GRADE2 = 0) are dropped as pre-primary only. Public
schools in the five inhabited territories are left to pr_, vi_, gu_, as_ and mp_nces (their own country codes).
"""
from __future__ import annotations

import zipfile

import duckdb

from common import DropLog, fetch as _fetch
from registers import load_crosswalk, raw_dir, write_points

META = {
    "source": "us_nces",
    "country_iso3": "USA",
    "name": "NCES EDGE public school locations 2024-25 and Private School Universe Survey 2023-24",
    "publisher": "National Center for Education Statistics (NCES), U.S. Department of Education",
    "url": "https://nces.ed.gov/programs/edge/Geographic/SchoolLocations",
    "download_urls": [
        "https://nces.ed.gov/programs/edge/data/EDGE_GEOCODE_PUBLICSCH_2425.zip",
        "https://nces.ed.gov/surveys/pss/zip/pss2324_pu_csv.zip",
    ],
    "licence": "Public domain (U.S. federal government work)",
    "licence_url": "https://www.usa.gov/government-copyright",
    "reference_year": 2025,
    "notes": "Public schools are every operational school in the EDGE 2024-25 geocode file (no type or grade field, "
             "so pre-K-only, adult and other non-standard public schools cannot be removed and public level is "
             "'unknown'); private schools are PSS 2023-24 schools without kindergarten-terminal ones, with level "
             "from the PSS three-way LEVEL (elementary, secondary, combined).",
}

PUB_ZIP, PUB_TXT = "EDGE_GEOCODE_PUBLICSCH_2425.zip", "EDGE_GEOCODE_PUBLICSCH_2425.TXT"
PRIV_ZIP, PRIV_CSV = "pss2324_pu_csv.zip", "pss2324_pu.csv"
# The EDGE TXT has no header row; the column order is the header of the xlsx in the same zip.
PUB_COLS = ["NCESSCH", "LEAID", "NAME", "OPSTFIPS", "STREET", "CITY", "STATE", "ZIP", "STFIP", "CNTY", "NMCNTY",
            "LOCALE", "LAT", "LON", "CBSA", "NMCBSA", "CBSATYPE", "CSA", "NMCSA", "CD", "SLDL", "SLDU", "SCHOOLYEAR"]
PUB_YEAR, PRIV_YEAR = 2025, 2024
TERRITORIES = ('PR', 'VI', 'GU', 'AS', 'MP')   # built by pr_, vi_, gu_, as_ and mp_nces under their own country codes


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for url in META["download_urls"]:
        _fetch(url, d / url.rsplit("/", 1)[1], refresh=refresh)


def _extract(zip_name: str, member: str):
    d = raw_dir(META)
    out = d / "extract" / member
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(d / zip_name) as z:
        out.write_bytes(z.read(member))
    return out


def build(log: DropLog) -> dict:
    src = META["source"]
    xw = load_crosswalk(src)
    pub = _extract(PUB_ZIP, PUB_TXT)
    priv = _extract(PRIV_ZIP, PRIV_CSV)
    con = duckdb.connect()
    cols = ", ".join(f"'{c}': 'VARCHAR'" for c in PUB_COLS)
    con.execute(f"""CREATE TABLE pub AS SELECT * FROM read_csv('{pub}', delim='|', header=false, quote='"', escape='"', encoding='utf-8',
        columns={{{cols}}})""")
    # Puerto Rico and the US Virgin Islands are separate countries in OpenStreetMap and the map; pr_nces and
    # vi_nces carry their schools under PRI and VIR.
    for sid, st in con.execute(f"SELECT NCESSCH, STATE FROM pub WHERE STATE IN {TERRITORIES} ORDER BY 1").fetchall():
        log.add(src, f"pub:{sid}", "register_in_territory_module", f"STATE={st}; in the territory module {st.lower()}_nces")
    con.execute(f"DELETE FROM pub WHERE STATE IN {TERRITORIES}")
    assert con.execute("SELECT count(*) FROM pub WHERE NCESSCH NOT SIMILAR TO '[0-9]{12}'").fetchone()[0] == 0, \
        "EDGE file: unexpected NCESSCH (header row or column shift?)"
    con.execute(f"CREATE TABLE priv AS SELECT * FROM read_csv('{priv}', header=true, all_varchar=true)")

    # PSS scope: GRADE2 = 0 is NCES's "K-Terminal" category (highest grade kindergarten or below).
    for ppin, hi in con.execute("SELECT PPIN, HIGR2024 FROM priv WHERE GRADE2 = '0' ORDER BY PPIN").fetchall():
        log.add(src, f"priv:{ppin}", "register_out_of_scope", f"PSS GRADE2=0 K-terminal (HIGR2024={hi})")

    con.execute("CREATE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    con.execute(f"""CREATE TABLE pts AS
        WITH u AS (
            SELECT 'pub:' || NCESSCH AS source_id, TRY_CAST(LAT AS DOUBLE) AS lat, TRY_CAST(LON AS DOUBLE) AS lon,
                   'unknown' AS level, 'public' AS mgmt_type_raw, {PUB_YEAR} AS year, trim(NAME) AS name
            FROM pub
            UNION ALL
            SELECT 'priv:' || PPIN, TRY_CAST(LATITUDE24 AS DOUBLE), TRY_CAST(LONGITUDE24 AS DOUBLE),
                   CASE LEVEL WHEN '1' THEN 'primary' WHEN '2' THEN 'secondary' WHEN '3' THEN 'multiple'
                        ELSE 'unknown' END,
                   'private|RELIG=' || coalesce(RELIG, ''), {PRIV_YEAR}, trim(PINST)
            FROM priv WHERE GRADE2 IS DISTINCT FROM '0'
        )
        SELECT '{src}' AS source, u.source_id, '{META["country_iso3"]}' AS country_iso3, u.lat, u.lon, u.level,
               u.mgmt_type_raw, coalesce(x.mgmt_type, 'unknown') AS mgmt_type, u.year::INTEGER AS year, u.name,
               coalesce(x.grp, 'unknown') AS "group"
        FROM u LEFT JOIN xw x ON x.value = u.mgmt_type_raw
        ORDER BY u.source_id""")
    for raw, n in con.execute("""SELECT mgmt_type_raw, count(*) FROM pts
            WHERE mgmt_type_raw NOT IN (SELECT value FROM xw) GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, raw, "register_unmapped_management_value_flag", f"{n} rows")
    stats = write_points(con, "pts", META, log)
    stats["n_public"] = con.execute("SELECT count(*) FROM _ok WHERE source_id LIKE 'pub:%'").fetchone()[0]
    stats["n_private"] = con.execute("SELECT count(*) FROM _ok WHERE source_id LIKE 'priv:%'").fetchone()[0]
    con.close()
    return stats
