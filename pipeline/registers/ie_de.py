"""Ireland: Department of Education Primary and Post-Primary School lists (2023/24) via Esri Ireland ArcGIS FeatureServers.

Publishes the official Department of Education POD (Primary Online Database, incl. special schools) and P-POD
(Post-Primary Online Database) 2023/24 annual school census point layers in WGS84. Both layers include only
Department-aided schools; the ~30 wholly private (non-aided) primary schools are not in the Department's aided list.

Classification. Most Irish primary schools (National Schools) and non-fee-paying voluntary secondary schools are
state-funded under church or multi-denominational patrons and are reported as `public` in UIS/OECD statistics.
Fee-paying post-primary schools (`Fee_Paying_School__Y_N_ = 'Y'`, 50 schools) charge tuition while receiving state
funding for teacher salaries and are mapped to `private_government_dependent` (`group = religious` for religious
ethos, `private` otherwise).
"""
from __future__ import annotations

import json

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL_PRIM_BASE = ("https://services6.arcgis.com/MmUrOQU5v1he9gfS/arcgis/rest/services/"
                 "MainstreamPrimarySchoolsIreland/FeatureServer/0/query"
                 "?where=1%3D1&outFields=Roll_Number,Official_Name,School_Latitude,School_Longitude,"
                 "Ethos_Description,Academic_Year__Enrolment_&returnGeometry=false&orderByFields=Roll_Number"
                 "&resultRecordCount=2000&f=json&resultOffset=")
URL_POST = ("https://services6.arcgis.com/MmUrOQU5v1he9gfS/arcgis/rest/services/"
            "Post_Primary_Schools_Ireland/FeatureServer/6/query"
            "?where=1%3D1&outFields=Roll_Number,Official_School_Name,School_Latitude,School_Longitude,"
            "Post_Primary_School_Type,Fee_Paying_School__Y_N_,Ethos_Religion,Academic_Year"
            "&returnGeometry=false&orderByFields=Roll_Number&resultRecordCount=2000&f=json")
PRIM_OFFSETS = (0, 2000)

META = {
    "source": "ie_de",
    "country_iso3": "IRL",
    "name": "Department of Education Primary (POD) and Post-Primary (P-POD) School Locations 2023/24",
    "publisher": "Department of Education, Ireland (hosted via Esri Ireland ArcGIS FeatureServer)",
    "url": "https://www.gov.ie/en/collection/10427c-data-on-individual-schools/",
    "download_urls": [*(f"{URL_PRIM_BASE}{o}" for o in PRIM_OFFSETS), URL_POST],
    "licence": "CC BY 4.0 (Irish Government Open Data / Department of Education, via Esri Ireland)",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2023,
    "notes": ("Third-party ArcGIS host (Esri_Ireland_Content) of the official Department of Education 2023/24 POD "
              "(primary + special) and P-POD (post-primary) aided school censuses. State-funded church-patroned "
              "National Schools and Free Education Scheme post-primary schools are mapped to public; the 50 "
              "fee-paying post-primary schools are mapped to private_government_dependent. About 30 wholly private "
              "(non-aided) primary schools are outside the Department's aided list."),
}

BBOX = (-10.8, -5.8, 51.3, 55.5)   # Republic of Ireland (lon_min, lon_max, lat_min, lat_max)
NON_RELIG_ETHOS = {"MULTI DENOMINATIONAL", "INTER DENOMINATIONAL", "OTHER/UNKNOWN", ""}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for off in PRIM_OFFSETS:
        common.fetch(f"{URL_PRIM_BASE}{off}", d / f"ie_primary_2023_offset_{off}.json", refresh=refresh,
                     note=f"Ireland Department of Education POD 2023/24 primary schools (offset {off})")
    common.fetch(URL_POST, d / "ie_post_primary_2023.json", refresh=refresh,
                 note="Ireland Department of Education P-POD 2023/24 post-primary schools")


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    rows = []

    for off in PRIM_OFFSETS:
        feats = json.loads((d / f"ie_primary_2023_offset_{off}.json").read_text(encoding="utf-8")).get("features", [])
        for feat in feats:
            a = feat["attributes"]
            roll = (a.get("Roll_Number") or "").strip()
            ethos = (a.get("Ethos_Description") or "").strip()
            if not roll or ethos == "Grand Total":
                log.add(src, roll or "SUMMARY", "register_out_of_scope", "POD summary/total row")
                continue
            lat = float(a["School_Latitude"]) if a.get("School_Latitude") is not None else None
            lon = float(a["School_Longitude"]) if a.get("School_Longitude") is not None else None
            rows.append((f"P:{roll}", lat, lon, "primary", f"Primary|{ethos}", (a.get("Official_Name") or "").strip() or None))

    feats = json.loads((d / "ie_post_primary_2023.json").read_text(encoding="utf-8")).get("features", [])
    for feat in feats:
        a = feat["attributes"]
        roll = (a.get("Roll_Number") or "").strip()
        stype = (a.get("Post_Primary_School_Type") or "").strip()
        fee = (a.get("Fee_Paying_School__Y_N_") or "").strip()
        ethos = (a.get("Ethos_Religion") or "").strip().upper()
        if not roll or not stype:
            log.add(src, roll or "SUMMARY", "register_out_of_scope", "P-POD summary/blank row")
            continue
        lat = float(a["School_Latitude"]) if a.get("School_Latitude") is not None else None
        lon = float(a["School_Longitude"]) if a.get("School_Longitude") is not None else None
        if fee == "Y":
            raw_m = f"PostPrimary|{stype}|Y|{'secular' if ethos in NON_RELIG_ETHOS else 'religious'}"
        else:
            raw_m = f"PostPrimary|{stype}|N"
        rows.append((f"S:{roll}", lat, lon, "secondary", raw_m, (a.get("Official_School_Name") or "").strip() or None))

    lon0, lon1, lat0, lat1 = BBOX
    kept = []
    for r in sorted(rows, key=lambda x: x[0]):
        sid, lat, lon = r[0], r[1], r[2]
        if lat is not None and lon is not None and not (abs(lat) < 1e-6 and abs(lon) < 1e-6):
            if not (lon0 <= lon <= lon1 and lat0 <= lat <= lat1):
                log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
        kept.append(r)

    con = duckdb.connect()
    xw = load_crosswalk(src)
    con.execute("CREATE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    con.execute("CREATE TABLE s (sid VARCHAR, lat DOUBLE, lon DOUBLE, level VARCHAR, raw VARCHAR, name VARCHAR)")
    con.executemany("INSERT INTO s VALUES (?, ?, ?, ?, ?, ?)", kept)
    for val, n in con.execute("""SELECT raw, count(*) FROM s WHERE raw NOT IN (SELECT value FROM xw)
            GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, val, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")
    con.execute(f"""CREATE TABLE reg AS SELECT
            '{src}' AS source, s.sid AS source_id, '{META['country_iso3']}' AS country_iso3,
            s.lat, s.lon, s.level, s.raw AS mgmt_type_raw, coalesce(xw.mgmt_type, 'unknown') AS mgmt_type,
            {META['reference_year']}::INTEGER AS year, s.name, coalesce(xw.grp, 'unknown') AS "group"
        FROM s LEFT JOIN xw ON s.raw = xw.value
        ORDER BY source_id""")
    stats = write_points(con, "reg", META, log)
    con.close()
    return stats
