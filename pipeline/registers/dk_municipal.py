"""Denmark: Open municipal school registers (point register, partial coverage).

Combines open CC-BY-4.0 municipal school point datasets from Open Data DK (`opendata.dk`) that carry an
explicit public/private or ownership attribute:
  - Københavns Kommune (`wfs-kbhkort.kk.dk`, layer `k101:skoler`, CC BY 4.0): 85 municipal public schools
    (`ejerforhold='Kommunal'`).
  - Randers Kommune (`admin.opendata.dk`, `skoler_randers.kml`, CC BY 4.0): 32 schools with explicit `type`
    (`Off` = public folkeskole, `Specialskole` = public special school, `Privat` = state-subsidised
    friskole/privatskole under Friskoleloven).

Denmark's national STIL Institution Register (`institutionsregisteret.stil.dk`, `uddannelsesstatistik.dk`)
redirects to a bot-validation gate (`security-check.stil.dk`), `data.stil.dk` times out, and
`api.uddannelsesstatistik.dk` returns 401 without an API key. Vejle Kommune's WFS was excluded because it
mixes municipal and private friskoler without a management-type field.
"""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL_KBH = ("https://wfs-kbhkort.kk.dk/k101/ows?service=WFS&version=1.0.0&request=GetFeature"
           "&typeName=k101:skoler&outputFormat=application/json&SRSNAME=EPSG:4326")
FILE_KBH = "dk_kbh_skoler.geojson"

URL_RANDERS = ("https://admin.opendata.dk/dataset/1f630215-c7f3-4bf6-b83a-686baa176ff9/"
               "resource/d6ae752f-3652-4eef-97eb-1f2bf1bfa657/download/skoler_randers.kml")
FILE_RANDERS = "dk_randers_skoler.kml"

META = {
    "source": "dk_municipal",
    "kind": "point",
    "country_iso3": "DNK",
    "name": "Open Data DK municipal school registers (København, Randers)",
    "publisher": "Københavns Kommune; Randers Kommune (via Open Data DK)",
    "url": "https://www.opendata.dk/",
    "download_urls": [URL_KBH, URL_RANDERS],
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2025,
    "coverage": "2 of 98 municipalities (København public schools only; Randers public and private schools)",
    "notes": ("Partial point register combining the two Open Data DK CC-BY-4.0 municipal school datasets with "
              "explicit ownership/management attributes (København k101:skoler WFS and Randers skoler_randers.kml). "
              "Denmark's national STIL register is gated by security-check.stil.dk anti-bot validation and its "
              "API requires a key."),
}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(URL_KBH, d / FILE_KBH, refresh=refresh, note="Københavns Kommune k101:skoler WFS GeoJSON (CC BY 4.0)")
    common.fetch(URL_RANDERS, d / FILE_RANDERS, refresh=refresh, note="Randers Kommune skoler KML (CC BY 4.0)")


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    xw = load_crosswalk(src)
    rows = []

    # 1. København WFS GeoJSON
    kbh = json.loads((d / FILE_KBH).read_text(encoding="utf-8"))
    for feat in sorted(kbh.get("features", []), key=lambda f: str(f["properties"].get("id") or "")):
        p = feat["properties"]
        g = feat.get("geometry") or {}
        coords = g.get("coordinates") or []
        if g.get("type") == "MultiPoint" and coords:
            coords = coords[0]
        sid = f"kbh:{p.get('id')}"
        name = (p.get("enhedsnavn") or "").strip()
        if len(coords) < 2:
            log.add(src, sid, "register_invalid_or_missing_coordinates", name)
            continue
        lon, lat = float(coords[0]), float(coords[1])
        if not (55.5 <= lat <= 55.8 and 12.3 <= lon <= 12.8):
            log.add(src, sid, "register_invalid_or_missing_coordinates", f"lat={lat}, lon={lon}; {name}")
            continue
        mv = f"KBH:{(p.get('ejerforhold') or '').strip()}"
        rows.append((src, sid, META["country_iso3"], name, lat, lon, "multiple",
                     mv, xw[mv]["mgmt_type"], META["reference_year"], xw[mv]["group"]))

    # 2. Randers KML
    root = ET.fromstring((d / FILE_RANDERS).read_bytes())
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    for idx, pm in enumerate(root.findall(".//k:Placemark", ns), start=1):
        sd = {x.attrib["name"]: (x.text or "").strip() for x in pm.findall(".//k:SimpleData", ns)}
        co = pm.find(".//k:coordinates", ns)
        sid = f"randers:{idx}"
        name = sd.get("skole", "")
        if co is None or not (co.text or "").strip():
            log.add(src, sid, "register_invalid_or_missing_coordinates", name)
            continue
        parts = co.text.strip().split(",")
        lon, lat = float(parts[0]), float(parts[1])
        if not (56.2 <= lat <= 56.7 and 9.7 <= lon <= 10.5):
            log.add(src, sid, "register_invalid_or_missing_coordinates", f"lat={lat}, lon={lon}; {name}")
            continue
        mv = f"Randers:{sd.get('type', '')}"
        rows.append((src, sid, META["country_iso3"], name, lat, lon, "multiple",
                     mv, xw[mv]["mgmt_type"], META["reference_year"], xw[mv]["group"]))

    # Deterministic ordering
    rows.sort(key=lambda r: r[1])

    con = duckdb.connect()
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, name VARCHAR,
        lat DOUBLE, lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER,
        "group" VARCHAR)""")
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    stats = write_points(con, "reg", META, log)
    con.close()
    return stats
