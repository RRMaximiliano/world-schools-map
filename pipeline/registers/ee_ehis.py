"""Estonia: EHIS / Haridusportaal school map register (all general and vocational schools with coordinates).

Downloads Estonia's official EHIS-backed school directory from Haridusportaal (`haridusportaal.edu.ee/kool/kaart`,
Ministry of Education and Research / Harno) in two requests (`type=1685` Üldharidusasutus / general education schools
and `type=2364` Kutseõppeasutus / vocational schools). Each school carries its node ID, title, institution types
(`Põhikool`, `Gümnaasium`, `Kutseõppeasutus`), ownership type (`Munitsipaal`, `Riigiomandus`, `Avalik-õiguslik`,
`Eraomand`) and WGS84 site coordinates (`fieldSchoolLocation`).

Scope. Kept: general education schools (`Üldharidusasutus`, `Põhikool`, `Gümnaasium`) and vocational secondary
schools (`Kutseõppeasutus`). Dropped (`register_out_of_scope`): higher-education institutions that also appear
under `Kutseõppeasutus` (`Kõrgkool` / `Rakenduskõrgkool` / `Ülikool`) and adult-education upper-secondary schools
(`Täiskasvanute gümnaasium` / `Täiskasvanute kool`). Schools with multiple teaching locations (`fieldSchoolLocation`)
emit one row per distinct location; locations at identical coordinates (~1 m) for the same school are collapsed
(`register_collapsed_to_site`).

Classification (`pipeline/crosswalks/ee_ehis.csv`): `Munitsipaal`, `Riigiomandus` and `Avalik-õiguslik` are
`public`; `Eraomand` (private schools) are `private_government_dependent` (under Estonia's Private Schools Act,
licensed private general schools receive per-pupil state and municipal funding, and OECD/UIS statistics report
them as government-dependent private).
"""
from __future__ import annotations

import json
import time

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

SNAPSHOT = "2026-12-03"
URL_GEN = "https://api.hp.edu.ee/api/list?_format=json&content_type=school&type=1685&limit=600&offset=0"
URL_VOC = "https://api.hp.edu.ee/api/list?_format=json&content_type=school&type=2364&limit=600&offset=0"
FILE_GEN = f"hp_schools_general_{SNAPSHOT}.json"
FILE_VOC = f"hp_schools_vocational_{SNAPSHOT}.json"

META = {
    "source": "ee_ehis",
    "country_iso3": "EST",
    "name": "Haridusportaal / EHIS School Register (general and vocational schools)",
    "publisher": "Haridus- ja Teadusministeerium / Haridus- ja Noorteamet (Harno)",
    "url": "https://haridusportaal.edu.ee/kool/kaart",
    "download_urls": [URL_GEN, URL_VOC],
    "licence": "Not stated (official government public portal)",
    "licence_url": None,
    "reference_year": 2026,
    "notes": ("All active general-education and vocational schools in Estonia with WGS84 site coordinates and EHIS "
              "ownership type. Undocumented endpoint: GET https://api.hp.edu.ee/api/list?_format=json&content_type="
              "school&type=<1685|2364>&limit=600&offset=0 (the public JSON backend of Haridusportaal's official EHIS "
              "school map; no login; 2 requests). Higher-education institutions and adult-education gymnasiums "
              "(Täiskasvanute gümnaasium) are dropped. Eraomand schools are coded private_government_dependent."),
}

BBOX = (21.5, 28.3, 57.4, 59.9)   # Estonia (lon_min, lon_max, lat_min, lat_max)
HIGHER_ED_TYPES = {"Kõrgkool", "Rakenduskõrgkool", "Ülikool"}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    p1 = d / FILE_GEN
    existed = p1.exists()
    common.fetch(URL_GEN, p1, refresh=refresh, note=f"Haridusportaal EHIS general schools JSON ({SNAPSHOT})")
    if not existed or refresh:
        time.sleep(0.5)
    common.fetch(URL_VOC, d / FILE_VOC, refresh=refresh, note=f"Haridusportaal EHIS vocational schools JSON ({SNAPSHOT})")


def _level(types: set[str]) -> str:
    has_p = "Põhikool" in types
    has_s = bool(types & {"Gümnaasium", "Kutseõppeasutus"})
    if has_p and has_s:
        return "multiple"
    if has_p:
        return "primary"
    if has_s:
        return "secondary"
    return "unknown"


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)

    # Deduplicate entities appearing in both general and vocational queries by nid.
    by_nid: dict[str, dict] = {}
    for fn in (FILE_GEN, FILE_VOC):
        j = json.loads((d / fn).read_text(encoding="utf-8"))
        for ent in j.get("entities", []):
            nid = str(ent.get("nid") or "").strip()
            if nid and nid not in by_nid:
                by_nid[nid] = ent

    lon0, lon1, lat0, lat1 = BBOX
    rows = []
    for nid in sorted(by_nid, key=lambda x: int(x) if x.isdigit() else 0):
        ent = by_nid[nid]
        title = (ent.get("title") or "").strip()
        types = set((ent.get("fieldEducationalInstitutionTy") or {}).values())
        own_vals = sorted((ent.get("fieldOwnershipType") or {}).values())
        mgmt_raw = own_vals[0] if own_vals else ""

        if types & HIGHER_ED_TYPES:
            log.add(src, nid, "register_out_of_scope", f"higher education ({'+'.join(sorted(types))}); {title}")
            continue
        if "täiskasvanu" in title.lower():
            log.add(src, nid, "register_out_of_scope", f"adult education; {title}")
            continue

        lvl = _level(types)
        locs = ent.get("fieldSchoolLocation") or {}
        if not locs:
            rows.append((nid, title, lvl, mgmt_raw, None, None))
            continue

        # Emit one row per distinct coordinate (~1 m) of this school.
        seen_xy: dict[tuple[float, float], str] = {}
        for loc_id in sorted(locs, key=lambda x: int(x) if str(x).isdigit() else 0):
            loc = locs[loc_id] or {}
            fc = loc.get("fieldCoordinates") or {}
            try:
                lat = float(fc["lat"]) if fc.get("lat") not in (None, "") else None
                lon = float(fc["lon"]) if fc.get("lon") not in (None, "") else None
            except (ValueError, TypeError):
                lat = lon = None
            sid = f"{nid}:{loc_id}"
            if lat is not None and lon is not None and not (abs(lat) < 1e-6 and abs(lon) < 1e-6):
                if not (lon0 <= lon <= lon1 and lat0 <= lat <= lat1):
                    log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}; {title}")
                    continue
                xy = (round(lat, 5), round(lon, 5))
                if xy in seen_xy:
                    log.add(src, sid, "register_collapsed_to_site", f"same coordinates as {seen_xy[xy]} ({title})")
                    continue
                seen_xy[xy] = sid
            rows.append((sid, title, lvl, mgmt_raw, lat, lon))

    xw = load_crosswalk(src)
    con = duckdb.connect()
    con.execute("CREATE TABLE s (sid VARCHAR, name VARCHAR, level VARCHAR, mgmt_raw VARCHAR, lat DOUBLE, lon DOUBLE)")
    con.executemany("INSERT INTO s VALUES (?, ?, ?, ?, ?, ?)", rows)
    con.execute("CREATE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    for val, n in con.execute("""SELECT coalesce(nullif(mgmt_raw, ''), '(missing)'), count(*) FROM s
            WHERE mgmt_raw IS NULL OR mgmt_raw NOT IN (SELECT value FROM xw) GROUP BY 1 ORDER BY 1""").fetchall():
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
