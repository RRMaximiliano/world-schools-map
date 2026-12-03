"""Austria: Statistik Austria Schulatlas WFS (SCHULEN_2024_25).

Downloads the official national school location layer for school year 2024/25 from Statistik Austria's open GeoServer
WFS (`ATLAS_SCHULE_OPEN:SCHULEN_2024_25`, CC BY 4.0) directly in WGS84 (`EPSG:4326`).

Scope. Kept: primary (VS), lower/upper secondary general and vocational (NMSH, NMSA, AHS, PS, BS, BMHST, BMHSK,
BMHSW, BMHSP, BMHSS, LFMS, LFHS, BSTAT), special schools (SS), and general statute schools (ASTAT, e.g. Waldorf and
international schools, level unknown). Dropped as `register_out_of_scope`: healthcare/nursing schools (GKS) and
federal sports academies (LMS).
Management. `ERHALTER` gives `öffentl.` (public) or `privat` (mapped to `private_unspecified` because the WFS does
not separate state-subsidised confessional private schools from unsubsidised private schools).
"""
from __future__ import annotations

import json

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = ("https://www.statistik.at/gs-open/ATLAS_SCHULE_OPEN/ows?service=WFS&version=2.0.0&request=GetFeature"
       "&typeNames=ATLAS_SCHULE_OPEN:SCHULEN_2024_25&outputFormat=application/json&srsName=EPSG:4326")
FILE = "schulen_2024_25.geojson"

META = {
    "source": "at_stat",
    "country_iso3": "AUT",
    "name": "Schulen in Österreich 2024/25 (Statistik Austria Schulatlas WFS)",
    "publisher": "Statistik Austria",
    "url": "https://www.statistik.at/atlas/schulen/",
    "download_urls": [URL],
    "licence": "CC BY 4.0 (Statistik Austria Open Government Data)",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2024,
    "notes": ("All general, vocational and special schools in Austria for school year 2024/25 with WGS84 coordinates "
              "and public/private maintainer (ERHALTER). Nursing/healthcare schools (GKS) and federal sports "
              "academies (LMS) are dropped. Private schools are mapped to private_unspecified because ERHALTER does "
              "not separate publicly subsidised confessional schools from unsubsidised private schools."),
}

BBOX = (9.4, 17.3, 46.3, 49.1)   # Austria (lon_min, lon_max, lat_min, lat_max)
LEVEL_BY_TYP = {
    "VS": "primary",
    "NMSH": "secondary", "NMSA": "secondary", "AHS": "secondary", "PS": "secondary", "BS": "secondary",
    "BMHST": "secondary", "BMHSK": "secondary", "BMHSW": "secondary", "BMHSP": "secondary", "BMHSS": "secondary",
    "LFMS": "secondary", "LFHS": "secondary", "BSTAT": "secondary",
    "SS": "unknown", "ASTAT": "unknown",
}
OUT_OF_SCOPE = {
    "GKS": "healthcare/nursing school (Schule für Gesundheits- und Krankenpflege)",
    "LMS": "federal sports academy (Bundessportakademie)",
}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh,
                 note="Statistik Austria Schulatlas WFS SCHULEN_2024_25 (EPSG:4326)")


def build(log: DropLog) -> dict:
    src = META["source"]
    feats = json.loads((raw_dir(META) / FILE).read_text(encoding="utf-8")).get("features", [])
    lon0, lon1, lat0, lat1 = BBOX
    rows = []
    for feat in sorted(feats, key=lambda f: str((f.get("properties") or {}).get("SKZ") or "")):
        p = feat.get("properties") or {}
        skz = str(p.get("SKZ") or "").strip()
        typ = (p.get("TYP") or "").strip()
        erh = (p.get("ERHALTER") or "").strip()
        name = (p.get("BEZEICHNUNG") or "").strip() or None
        if typ in OUT_OF_SCOPE or typ not in LEVEL_BY_TYP:
            log.add(src, skz, "register_out_of_scope", f"{typ}: {OUT_OF_SCOPE.get(typ, 'unrecognised type')}")
            continue
        geom = feat.get("geometry") or {}
        coords = geom.get("coordinates")
        lat = float(coords[1]) if coords and len(coords) >= 2 else None
        lon = float(coords[0]) if coords and len(coords) >= 2 else None
        if lat is not None and lon is not None and not (abs(lat) < 1e-6 and abs(lon) < 1e-6):
            if not (lon0 <= lon <= lon1 and lat0 <= lat <= lat1):
                log.add(src, skz, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
        rows.append((skz, lat, lon, LEVEL_BY_TYP[typ], erh or "(missing)", name))

    con = duckdb.connect()
    xw = load_crosswalk(src)
    con.execute("CREATE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    con.execute("CREATE TABLE s (sid VARCHAR, lat DOUBLE, lon DOUBLE, level VARCHAR, raw VARCHAR, name VARCHAR)")
    con.executemany("INSERT INTO s VALUES (?, ?, ?, ?, ?, ?)", rows)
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
