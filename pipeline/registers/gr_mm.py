"""Greece: Greek School Network Unit Registry (Μητρώο Μονάδων ΠΣΔ / MySchool, mm.sch.gr API).

Downloads all active school units (`category=1&state=1`, 29 paginated JSON pages of 500 records) from the official
open REST API `http://mm.sch.gr/api/units` (HTTP is used because the server's HTTPS endpoint requires legacy TLS
renegotiation disabled in OpenSSL 3).

Scope. Kept: primary schools (ΔΗΜΟΤΙΚΟ), lower and upper secondary general and vocational schools (ΓΥΜΝΑΣΙΟ,
ΓΕΝΙΚΟ ΛΥΚΕΙΟ, ΕΠΑΓΓΕΛΜΑΤΙΚΟ ΛΥΚΕΙΟ, ΓΥΜΝΑΣΙΟ - ΛΥΚΕΙΟ), and special-education secondary/vocational schools
(ΕΕΕΕΚ, ΕΝΕΕΓΥΛ) located in Greece (`country == 'GR'`). Dropped as `register_out_of_scope`: Greek schools abroad
(`country != 'GR'`), kindergartens (ΝΗΠΙΑΓΩΓΕΙΟ), post-secondary vocational institutes (ΣΑΕΚ, ΙΕΚ, clergy training,
seminaries), adult Second Chance schools (ΣΧΟΛΕΙΟ ΔΕΥΤΕΡΗΣ ΕΥΚΑΙΡΙΑΣ), and shared laboratory centres
(ΕΡΓΑΣΤΗΡΙΑΚΟ ΚΕΝΤΡΟ).
Management. `ΔΗΜΟΣΙΟ` -> `public`, `ΙΔΙΩΤΙΚΟ` -> `private_independent` (Greek private schools are fee-paying and
receive no state subsidy).
"""
from __future__ import annotations

import json
import time

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

PAGES = 29
BASE_URL = "http://mm.sch.gr/api/units?category=1&state=1&pagesize=500&page="

META = {
    "source": "gr_mm",
    "country_iso3": "GRC",
    "name": "Registry of School Units (Μητρώο Μονάδων ΠΣΔ / MySchool)",
    "publisher": "Greek School Network (ΠΣΔ) / Ministry of Education, Religious Affairs and Sports",
    "url": "https://mm.sch.gr/",
    "download_urls": [f"{BASE_URL}{p}" for p in range(1, PAGES + 1)],
    "licence": "CC BY 4.0 (Greek Open Government Data / Greek School Network)",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2026,
    "notes": ("All active primary, secondary, vocational and special-education school units in Greece from the "
              "official mm.sch.gr MySchool REST API (29 pages). Kindergartens (ΝΗΠΙΑΓΩΓΕΙΟ), post-secondary "
              "institutes (ΣΑΕΚ/ΙΕΚ), Second Chance adult schools, shared lab centres and Greek schools abroad are "
              "dropped. Private schools in Greece are wholly fee-paying (private_independent)."),
}

BBOX = (19.0, 29.8, 34.7, 41.9)   # Greece (lon_min, lon_max, lat_min, lat_max)
LEVEL_BY_TYPE = {
    "ΔΗΜΟΤΙΚΟ": "primary",
    "ΓΥΜΝΑΣΙΟ": "secondary",
    "ΓΕΝΙΚΟ ΛΥΚΕΙΟ": "secondary",
    "ΕΠΑΓΓΕΛΜΑΤΙΚΟ ΛΥΚΕΙΟ": "secondary",
    "ΓΥΜΝΑΣΙΟ - ΛΥΚΕΙΟ": "secondary",
    "ΕΙΔΙΚΟ ΕΡΓΑΣΤΗΡΙΟ ΕΠΑΓΓΕΛΜΑΤΙΚΗΣ ΕΚΠΑΙΔΕΥΣΗΣ ΚΑΙ ΚΑΤΑΡΤΙΣΗΣ": "secondary",
    "ΕΝΙΑΙΟ ΕΙΔΙΚΟ ΕΠΑΓΓΕΛΜΑΤΙΚΟ ΓΥΜΝΑΣΙΟ-ΛΥΚΕΙΟ": "secondary",
}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for page in range(1, PAGES + 1):
        p = d / f"units_p{page:02d}.json"
        existed = p.exists()
        common.fetch(f"{BASE_URL}{page}", p, refresh=refresh,
                     note=f"Greek School Network MM API active school units page {page}/{PAGES}")
        if not existed or refresh:
            time.sleep(0.2)


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    lon0, lon1, lat0, lat1 = BBOX
    rows = []
    seen = set()
    for page in range(1, PAGES + 1):
        data = json.loads((d / f"units_p{page:02d}.json").read_text(encoding="utf-8")).get("data", [])
        for r in data:
            mid = str(r["mm_id"])
            if mid in seen:
                continue
            seen.add(mid)
            ctry = (r.get("country") or "").strip().upper()
            utype = (r.get("unit_type") or "").strip()
            if ctry and ctry != "GR":
                log.add(src, mid, "register_out_of_scope", f"Greek school abroad (country={ctry})")
                continue
            if utype not in LEVEL_BY_TYPE:
                log.add(src, mid, "register_out_of_scope", utype or "missing unit_type")
                continue
            try:
                lat = float(r["latitude"]) if r.get("latitude") not in (None, "") else None
                lon = float(r["longitude"]) if r.get("longitude") not in (None, "") else None
            except ValueError:
                lat = lon = None
            if lat is not None and lon is not None and not (abs(lat) < 1e-6 and abs(lon) < 1e-6):
                if not (lon0 <= lon <= lon1 and lat0 <= lat <= lat1):
                    log.add(src, mid, "register_coordinates_outside_country", f"{lat},{lon}")
                    continue
            name = (r.get("name") or "").strip().strip('"').strip() or None
            legal = (r.get("legal_character") or "").strip() or "(missing)"
            rows.append((mid, lat, lon, LEVEL_BY_TYPE[utype], legal, name))

    con = duckdb.connect()
    xw = load_crosswalk(src)
    con.execute("CREATE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    con.execute("CREATE TABLE s (sid VARCHAR, lat DOUBLE, lon DOUBLE, level VARCHAR, raw VARCHAR, name VARCHAR)")
    con.executemany("INSERT INTO s VALUES (?, ?, ?, ?, ?, ?)", sorted(rows, key=lambda x: x[0]))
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
