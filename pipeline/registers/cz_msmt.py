"""Czechia: MŠMT Rejstřík škol a školských zařízení (JSON-LD) joined with ČÚZK RÚIAN address points (WGS84).

Downloads:
  - MŠMT official national school register `RSSZ-cela-CR.jsonld` (CC BY 4.0, updated daily; snapshot 2026-12-03).
  - Official ČÚZK RÚIAN `AdresniMisto` ArcGIS MapServer (CC BY 4.0) queried in deterministic sorted batches of 250
    `kodRUIAN` codes via POST (`outSR=4326`), returning exact WGS84 building coordinates for every teaching site.

Scope. Kept school kinds (`druh`): `B00` (Základní škola, grades 1-9 -> primary), `C00` (Střední škola, general and
vocational secondary -> secondary), `D00` (Konzervatoř -> secondary). Dropped (`register_out_of_scope`): kindergartens
(`A00`), higher vocational colleges (`E00`), after-school art/music/language schools (`F*`), after-school clubs and
leisure centres (`G*`), dormitories (`H*`), children's homes and counselling centres (`J*`, `K*`), and school canteens
(`L*`). Teaching sites (`mistaVyuky`) belonging to the same legal entity (`redIzo`) at the same `kodRUIAN` address
are collapsed to one site (`register_collapsed_to_site`); sites spanning both `B00` and `C00`/`D00` become `multiple`.
"""
from __future__ import annotations

import json
import time

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

SNAPSHOT = "2026-12-03"
URL_RSSZ = "https://lkod-ftp.msmt.gov.cz/00022985/88a7c12b-6084-4e47-8b50-46097c6e683f/RSSZ-cela-CR.jsonld"
RSSZ_FILE = f"RSSZ-cela-CR_{SNAPSHOT}.jsonld"
URL_RUIAN = "https://ags.cuzk.gov.cz/arcgis/rest/services/RUIAN/Prohlizeci_sluzba_nad_daty_RUIAN/MapServer/1/query"
BATCH_SIZE = 250

META = {
    "source": "cz_msmt",
    "country_iso3": "CZE",
    "name": f"Rejstřík škol a školských zařízení (MŠMT, snapshot {SNAPSHOT}) + ČÚZK RÚIAN coordinates",
    "publisher": "Ministry of Education, Youth and Sports (MŠMT); Czech Office for Surveying, Mapping and Cadastre (ČÚZK)",
    "url": "https://data.gov.cz/datov%C3%A1-sada?iri=https%3A%2F%2Fdata.gov.cz%2Fzdroj%2Fdatov%C3%A9-sady%2F00022985%2F238593691",
    "download_urls": [URL_RSSZ, URL_RUIAN],
    "licence": "CC BY 4.0 (MŠMT Open Data and ČÚZK RÚIAN)",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": int(SNAPSHOT[:4]),
    "notes": ("All registered primary/lower-secondary (B00 Základní škola, grades 1-9, coded primary), secondary "
              "(C00 Střední škola) and conservatory (D00) teaching sites in Czechia, geocoded via exact kodRUIAN "
              "lookup against ČÚZK RÚIAN AdresniMisto (WGS84). Kindergartens (A00), tertiary VOŠ (E00), after-school "
              "art/music schools, clubs, dormitories and canteens are dropped. Registered private (5) and church (6) "
              "schools receive state per-pupil funding and are mapped to private_government_dependent."),
}

BBOX = (12.0, 18.9, 48.5, 51.1)   # Czechia (lon_min, lon_max, lat_min, lat_max)
KEEP_DRUH = {"B00": "primary", "C00": "secondary", "D00": "secondary"}


def _ruian_codes_needed() -> list[int]:
    data = json.loads((raw_dir(META) / RSSZ_FILE).read_text(encoding="utf-8"))
    codes = set()
    for ent in data.get("list", []):
        for sk in ent.get("skolyAZarizeni") or []:
            if sk.get("druh") in KEEP_DRUH:
                for m in sk.get("mistaVyuky") or []:
                    kod = (m.get("adresa") or {}).get("kodRUIAN")
                    if kod is not None:
                        try:
                            codes.add(int(kod))
                        except (ValueError, TypeError):
                            pass
    return sorted(codes)


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(URL_RSSZ, d / RSSZ_FILE, refresh=refresh,
                 note=f"MŠMT Rejstřík škol a školských zařízení celá ČR ({SNAPSHOT})")
    codes = _ruian_codes_needed()
    for i in range(0, len(codes), BATCH_SIZE):
        batch = codes[i:i + BATCH_SIZE]
        bnum = i // BATCH_SIZE
        p = d / f"ruian_batch_{bnum:03d}.json"
        existed = p.exists()
        where = "kod IN (" + ",".join(str(c) for c in batch) + ")"
        common.fetch(URL_RUIAN, p, refresh=refresh, method="POST",
                     data={"where": where, "outFields": "kod", "returnGeometry": "true",
                           "outSR": "4326", "f": "json"},
                     note=f"ČÚZK RÚIAN AdresniMisto WGS84 batch {bnum} ({len(batch)} codes)")
        if not existed or refresh:
            time.sleep(0.1)


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    data = json.loads((d / RSSZ_FILE).read_text(encoding="utf-8"))

    # Load all cached RÚIAN address point coordinates.
    coords_by_ruian: dict[int, tuple[float, float]] = {}
    for p in sorted(d.glob("ruian_batch_*.json")):
        j = json.loads(p.read_text(encoding="utf-8"))
        for feat in j.get("features", []):
            kod = (feat.get("attributes") or {}).get("kod")
            geom = feat.get("geometry") or {}
            if kod is not None and geom.get("x") is not None and geom.get("y") is not None:
                coords_by_ruian[int(kod)] = (float(geom["y"]), float(geom["x"]))

    # Extract in-scope teaching sites; collapse multiple services of the same redIzo at the same kodRUIAN.
    sites: dict[str, dict] = {}
    for ent in sorted(data.get("list", []), key=lambda e: str(e.get("redIzo") or "")):
        red = str(ent.get("redIzo") or "").strip()
        tz = str(ent.get("typZrizovatele") or "").strip() or "(missing)"
        ename = (ent.get("uplnyNazev") or ent.get("zkracenyNazev") or "").strip() or None
        for sk in ent.get("skolyAZarizeni") or []:
            dc = (sk.get("druh") or "").strip()
            izo = str(sk.get("izo") or "").strip()
            if dc not in KEEP_DRUH:
                log.add(src, f"{red}:{izo}", "register_out_of_scope", f"druh={dc} {sk.get('uplnyNazev') or ''}")
                continue
            lvl = KEEP_DRUH[dc]
            for m in sk.get("mistaVyuky") or []:
                mid = str(m.get("IDmista") or izo).strip()
                kod_raw = (m.get("adresa") or {}).get("kodRUIAN")
                kod = int(kod_raw) if kod_raw is not None and str(kod_raw).isdigit() else None
                site_key = f"{red}:{kod}" if kod is not None else f"{red}:m{mid}"
                if site_key in sites:
                    prev = sites[site_key]
                    if prev["level"] != lvl:
                        prev["level"] = "multiple"
                    log.add(src, site_key, "register_collapsed_to_site", f"druh={dc} izo={izo} merged into site")
                    continue
                lat, lon = coords_by_ruian.get(kod, (None, None)) if kod is not None else (None, None)
                sites[site_key] = {"sid": site_key, "lat": lat, "lon": lon, "level": lvl, "raw": tz, "name": ename}

    lon0, lon1, lat0, lat1 = BBOX
    kept = []
    for sid, r in sorted(sites.items()):
        lat, lon = r["lat"], r["lon"]
        if lat is not None and lon is not None and not (abs(lat) < 1e-6 and abs(lon) < 1e-6):
            if not (lon0 <= lon <= lon1 and lat0 <= lat <= lat1):
                log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
        kept.append((sid, lat, lon, r["level"], r["raw"], r["name"]))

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
