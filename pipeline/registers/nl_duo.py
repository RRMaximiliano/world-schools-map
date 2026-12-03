"""Netherlands: DUO Open Onderwijsdata school branches (BO, SO, VO) joined with RIO onderwijslocaties GPS coordinates.

Downloads the three official active school-branch address registers from DUO (`onderwijsdata.duo.nl`, CC BY):
  - `vestigingenbo.csv` (basisonderwijs: primary schools)
  - `vestigingenso.csv` (speciaal onderwijs: SBAO/SO -> primary, VSO -> secondary, (V)SO -> multiple)
  - `vestigingenvo.csv` (voortgezet onderwijs: secondary schools)
and joins them via `VESTIGINGSCODE` (falling back to exact `POSTCODE` + house number) to DUO's RIO
`onderwijslocaties.csv` table, which supplies official WGS84 `GPS_LATITUDE` and `GPS_LONGITUDE`.

Management. Under Article 23 of the Dutch Constitution, 'bijzonder onderwijs' schools are run by private foundations
(stichtingen) while receiving full state funding; per UIS/OECD they are classified as `private_government_dependent`
(group `religious` for confessional denominations, `private` for non-confessional/samenwerkingsscholen), while
`Openbaar` schools are `public`. Unsubsidised private schools (particulier/B3, ~100 schools) are not in DUO's funded
branch files.
"""
from __future__ import annotations

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URLS = {
    "bo.csv": ("https://onderwijsdata.duo.nl/dataset/786f12ea-6224-42fd-ab72-de4d7d879535/resource/"
               "dcc9c9a5-6d01-410b-967f-810557588ba4/download/vestigingenbo.csv"),
    "so.csv": ("https://onderwijsdata.duo.nl/dataset/033ab279-8e6f-44a2-8455-6ad42147762f/resource/"
               "8f0f1639-712d-4adb-bb59-cabd43730dc8/download/vestigingenso.csv"),
    "vo.csv": ("https://onderwijsdata.duo.nl/dataset/c8e6ffdd-cc2b-44ee-880f-0ff03f72e868/resource/"
               "5187f8d5-ff9c-4284-8e06-4311f0354956/download/vestigingenvo.csv"),
    "loc.csv": ("https://onderwijsdata.duo.nl/dataset/c416acd1-e083-4ec6-9203-3b20f98fe143/resource/"
                "a7e3f323-6e46-4dca-a834-369d9d520aa8/download/onderwijslocaties.csv"),
    "rel.csv": ("https://onderwijsdata.duo.nl/dataset/c416acd1-e083-4ec6-9203-3b20f98fe143/resource/"
                "c18ec7dd-aa4e-4b51-997c-782955f1aa38/download/"
                "relaties_onderwijslocatiegebruiken_vestigingserkenningen.csv"),
}

META = {
    "source": "nl_duo",
    "country_iso3": "NLD",
    "name": "DUO Open Onderwijsdata school branches (BO, SO, VO) and RIO onderwijslocaties",
    "publisher": "Dienst Uitvoering Onderwijs (DUO), Ministry of Education, Culture and Science",
    "url": "https://onderwijsdata.duo.nl/",
    "download_urls": list(URLS.values()),
    "licence": "CC BY 4.0 (Creative Commons Attribution)",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2026,
    "notes": ("All state-funded primary (BO), special (SO/SBAO/VSO) and secondary (VO) school branches in the "
              "Netherlands, joined to DUO RIO onderwijslocaties for WGS84 coordinates. Bijzonder onderwijs schools "
              "(privately governed foundations receiving 100% state funding under Art. 23) are mapped to "
              "private_government_dependent (group religious for confessional denominations, private otherwise). "
              "Unsubsidised B3 private schools (~100) are not in DUO's funded branch files."),
}

BBOX = (3.2, 7.3, 50.7, 53.6)   # European Netherlands (lon_min, lon_max, lat_min, lat_max)


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for fn, url in URLS.items():
        common.fetch(url, d / fn, refresh=refresh, note=f"DUO Open Onderwijsdata {fn}")


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    con = duckdb.connect()
    for tbl in ("bo", "so", "vo", "loc", "rel"):
        con.execute(f"CREATE TABLE {tbl} AS SELECT * FROM read_csv('{d / (tbl + '.csv')}', header=true, all_varchar=true)")

    con.execute("""CREATE TABLE all_schools AS
        SELECT trim(VESTIGINGSCODE) AS sid, trim(VESTIGINGSNAAM) AS name, trim(DENOMINATIE) AS denom,
               'primary' AS level, upper(replace(trim(POSTCODE), ' ', '')) AS pc,
               regexp_extract(trim("HUISNUMMER-TOEVOEGING"), '^([0-9]+)', 1) AS nr
        FROM bo
        UNION ALL
        SELECT trim(VESTIGINGSCODE), trim(VESTIGINGSNAAM), trim(DENOMINATIE),
               CASE trim("SOORT PRIMAIR ONDERWIJS")
                   WHEN 'SBAO' THEN 'primary' WHEN 'SO' THEN 'primary'
                   WHEN 'VSO' THEN 'secondary' WHEN '(V)SO' THEN 'multiple'
                   ELSE 'unknown' END,
               upper(replace(trim(POSTCODE), ' ', '')),
               regexp_extract(trim("HUISNUMMER-TOEVOEGING"), '^([0-9]+)', 1)
        FROM so
        UNION ALL
        SELECT trim(VESTIGINGSCODE), trim(VESTIGINGSNAAM), trim(DENOMINATIE),
               'secondary', upper(replace(trim(POSTCODE), ' ', '')),
               regexp_extract(trim("HUISNUMMER-TOEVOEGING"), '^([0-9]+)', 1)
        FROM vo""")

    # Join to active RIO onderwijslocaties by VESTIGINGSCODE (deterministic first location), then postcode+house fallback.
    con.execute("""CREATE TABLE loc_clean AS
        SELECT trim(ONDERWIJSLOCATIECODE) AS loc_code,
               upper(replace(trim(POSTCODE), ' ', '')) AS pc,
               trim(HUISNUMMER) AS nr,
               try_cast(replace(trim(GPS_LATITUDE), ',', '.') AS DOUBLE) AS lat,
               try_cast(replace(trim(GPS_LONGITUDE), ',', '.') AS DOUBLE) AS lon
        FROM loc
        WHERE GPS_LATITUDE IS NOT NULL AND trim(GPS_LATITUDE) <> ''
          AND GPS_LONGITUDE IS NOT NULL AND trim(GPS_LONGITUDE) <> ''""")
    con.execute("""CREATE TABLE by_vest AS
        SELECT trim(r.VESTIGINGSCODE) AS sid, l.lat, l.lon
        FROM rel r JOIN loc_clean l ON trim(r.ONDERWIJSLOCATIECODE) = l.loc_code
        WHERE r.EINDDATUM IS NULL OR trim(r.EINDDATUM) = '' OR trim(r.EINDDATUM) >= '2026-12-03'
        QUALIFY row_number() OVER (PARTITION BY trim(r.VESTIGINGSCODE) ORDER BY l.loc_code) = 1""")
    con.execute("""CREATE TABLE by_addr AS
        SELECT pc, nr, lat, lon
        FROM loc_clean WHERE pc <> '' AND nr <> ''
        QUALIFY row_number() OVER (PARTITION BY pc, nr ORDER BY loc_code) = 1""")

    con.execute("""CREATE TABLE s AS
        SELECT a.sid, a.name, coalesce(nullif(a.denom, ''), '(missing)') AS mgmt_raw, a.level,
               coalesce(v.lat, ad.lat) AS lat, coalesce(v.lon, ad.lon) AS lon
        FROM all_schools a
        LEFT JOIN by_vest v USING (sid)
        LEFT JOIN by_addr ad ON v.lat IS NULL AND a.pc = ad.pc AND a.nr = ad.nr""")

    lon0, lon1, lat0, lat1 = BBOX
    outside = f"""lat IS NOT NULL AND lon IS NOT NULL AND NOT (abs(lat) < 1e-6 AND abs(lon) < 1e-6)
        AND NOT (lon BETWEEN {lon0} AND {lon1} AND lat BETWEEN {lat0} AND {lat1})"""
    for sid, lat, lon in con.execute(f"SELECT sid, lat, lon FROM s WHERE {outside} ORDER BY sid").fetchall():
        log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
    con.execute(f"CREATE OR REPLACE TABLE s AS SELECT * FROM s WHERE NOT ({outside})")

    xw = load_crosswalk(src)
    con.execute("CREATE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    for val, n in con.execute("""SELECT mgmt_raw, count(*) FROM s WHERE mgmt_raw NOT IN (SELECT value FROM xw)
            GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, val, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")

    con.execute(f"""CREATE TABLE reg AS SELECT
            '{src}' AS source, s.sid AS source_id, '{META['country_iso3']}' AS country_iso3,
            s.lat, s.lon, s.level, s.mgmt_raw AS mgmt_type_raw, coalesce(xw.mgmt_type, 'unknown') AS mgmt_type,
            {META['reference_year']}::INTEGER AS year, nullif(s.name, '') AS name,
            coalesce(xw.grp, 'unknown') AS "group"
        FROM s LEFT JOIN xw ON s.mgmt_raw = xw.value
        ORDER BY source_id""")
    stats = write_points(con, "reg", META, log)
    con.close()
    return stats
