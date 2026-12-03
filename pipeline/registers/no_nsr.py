"""Norway: Nasjonalt skoleregister (NSR) via Utdanningsdirektoratet / Geonorge WFS.

Downloads both layers of the official Geonorge WFS service (`wfs.geonorge.no/skwms1/wfs.grunnskoler_vgs`):
  - `app:Grunnskole` (primary and lower-secondary schools, grades 1-10)
  - `app:VideregåendeSkole` (upper-secondary schools, grades 11-13)
Coordinates are published directly in ETRS89 decimal degrees (EPSG:4258, equivalent to WGS84 at <1 m).

Scope. Only operating schools (`iDrift = 'true'`) are kept; non-operating records are dropped as `register_inactive`.
Combined schools appearing in both layers with the same `organisasjonsnummer` are collapsed to one record with
`level = 'multiple'` (`register_collapsed_to_site`). Level for Grunnskole uses `lavesteTrinn`/`høyesteTrinn`:
grades <= 7 -> primary, >= 8 -> secondary, spanning both -> multiple, blank -> unknown; VideregåendeSkole -> secondary.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

WFS = "https://wfs.geonorge.no/skwms1/wfs.grunnskoler_vgs"
URL_GS = f"{WFS}?service=WFS&version=2.0.0&request=GetFeature&typeNames=app:Grunnskole"
URL_VGS = f"{WFS}?service=WFS&version=2.0.0&request=GetFeature&typeNames=app:Videreg%C3%A5endeSkole"

META = {
    "source": "no_nsr",
    "country_iso3": "NOR",
    "name": "Nasjonalt skoleregister (NSR) — Grunnskoler og videregående skoler (Geonorge WFS)",
    "publisher": "Utdanningsdirektoratet (via Geonorge / Kartverket)",
    "url": "https://nsr.udir.no/",
    "download_urls": [URL_GS, URL_VGS],
    "licence": "NLOD 2.0 (Norwegian Licence for Open Government Data)",
    "licence_url": "https://data.norge.no/nlod/en/2.0",
    "reference_year": 2026,
    "notes": ("Operating primary, lower-secondary (grunnskole) and upper-secondary (videregående skole) schools from "
              "NSR via the official Geonorge WFS. Private schools in Norway are approved under the Private Schools Act "
              "(privatskolelova) with ~85% state funding and are mapped to private_government_dependent."),
}

# Rough bounding box for mainland Norway + Svalbard (lon_min, lon_max, lat_min, lat_max).
BBOX = (4.0, 32.0, 57.5, 80.0)


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(URL_GS, d / "nsr_grunnskoler_2026-12-03.gml", refresh=refresh,
                 note="Utdanningsdirektoratet Grunnskoler WFS (Geonorge)")
    common.fetch(URL_VGS, d / "nsr_vgs_2026-12-03.gml", refresh=refresh,
                 note="Utdanningsdirektoratet Videregående skoler WFS (Geonorge)")


def _parse_gml(path, layer: str) -> list[dict]:
    root = ET.parse(path).getroot()
    rows = []
    for m in root:
        if not m.tag.endswith("member"):
            continue
        feat = list(m)[0]
        rec = {"layer": layer, "orgnr": "", "name": "", "eier": "", "idrift": "", "lo": "", "hi": "", "lat": None, "lon": None}
        for el in feat.iter():
            tag = el.tag.split("}")[-1]
            txt = (el.text or "").strip()
            if tag == "organisasjonsnummer" and not rec["orgnr"]:
                rec["orgnr"] = txt
            elif tag == "skolenavn":
                rec["name"] = txt
            elif tag == "eierforhold":
                rec["eier"] = txt
            elif tag == "iDrift":
                rec["idrift"] = txt
            elif tag == "lavesteTrinn":
                rec["lo"] = txt
            elif tag == "høyesteTrinn":
                rec["hi"] = txt
            elif tag == "pos" and txt:
                parts = txt.split()
                if len(parts) >= 2:
                    try:
                        rec["lat"], rec["lon"] = float(parts[0]), float(parts[1])
                    except ValueError:
                        pass
        rows.append(rec)
    return rows


def _level(r: dict) -> str:
    if r["layer"] == "vgs":
        return "secondary"
    try:
        lo, hi = int(r["lo"]), int(r["hi"])
    except ValueError:
        return "unknown"
    if hi <= 7:
        return "primary"
    if lo >= 8:
        return "secondary"
    return "multiple"


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    raw_rows = _parse_gml(d / "nsr_grunnskoler_2026-12-03.gml", "gs") + _parse_gml(d / "nsr_vgs_2026-12-03.gml", "vgs")

    by_org: dict[str, dict] = {}
    for r in sorted(raw_rows, key=lambda x: (x["orgnr"], x["layer"])):
        org = r["orgnr"]
        if r["idrift"].lower() != "true":
            log.add(src, org, "register_inactive", f"{r['layer']} iDrift={r['idrift']}")
            continue
        lvl = _level(r)
        if org in by_org:
            prev = by_org[org]
            if prev["level"] != lvl:
                prev["level"] = "multiple"
            if prev["lat"] is None and r["lat"] is not None:
                prev["lat"], prev["lon"] = r["lat"], r["lon"]
            log.add(src, org, "register_collapsed_to_site", f"combined {prev['layer']}+{r['layer']} school")
            continue
        by_org[org] = {**r, "level": lvl}

    lon0, lon1, lat0, lat1 = BBOX
    kept = []
    for org, r in sorted(by_org.items()):
        lat, lon = r["lat"], r["lon"]
        if lat is not None and lon is not None and not (abs(lat) < 1e-6 and abs(lon) < 1e-6):
            if not (lon0 <= lon <= lon1 and lat0 <= lat <= lat1):
                log.add(src, org, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
        kept.append((org, lat, lon, r["level"], r["eier"] or "(missing)", r["name"] or None))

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
