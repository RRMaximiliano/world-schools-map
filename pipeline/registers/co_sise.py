"""Colombia's national SISE download of active education sites."""
from __future__ import annotations

from collections import Counter
import json
import math
import zipfile

import duckdb

from common import DropLog, fetch as fetch_file
from registers import load_crosswalk, raw_dir, write_points

URL = "https://geoportal.dane.gov.co/descargas/sedes-sise/gjs_sedesSISE.zip"
FILE = "sise-georreferenciadas-2026-10-28.zip"
MEMBER = "gjs_sedesSISE/gjs_sedesSISE.geojson"
META = {
    "source": "co_sise",
    "country_iso3": "COL",
    "name": "Sedes Educativas georreferenciadas (Activas), SISE",
    "publisher": "Departamento Administrativo Nacional de Estadística (DANE), Colombia",
    "url": "https://geoportal.dane.gov.co/servicios/descarga-y-metadatos/datos-geoestadisticos/?cod=116",
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "notes": "Use the October 2026 catalogued GeoJSON release. Keep sites with an active basic primary, "
             "basic secondary or media offer. Sites without level are flagged as unknown level. "
             "MAGNA-SIRGAS coordinates use the EPSG:15738 zero-shift transformation to WGS84.",
}

PRIMARY = "EDUCACIÓN BÁSICA PRIMARIA"
SECONDARY = {"EDUCACIÓN BÁSICA SECUNDARIA", "EDUCACIÓN MEDIA"}


def fetch(refresh: bool) -> None:
    fetch_file(URL, raw_dir(META) / FILE, refresh=refresh)


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    with zipfile.ZipFile(raw_dir(META) / FILE) as archive:
        with archive.open(MEMBER) as stream:
            data = json.load(stream)
    assert data["crs"]["properties"]["name"] == "urn:ogc:def:crs:EPSG::4686"

    rows = []
    seen = set()
    unmapped = Counter()
    for feature in data["features"]:
        p = feature["properties"]
        site = (p["COD_DANE"] or "").strip()
        if not site or site in seen:
            raise ValueError(f"{source}: missing or repeated COD_DANE {site!r}")
        seen.add(site)
        if p["ESTADO"] != "ACTIVA":
            log.add(source, site, "register_inactive", p["ESTADO"] or "")
            continue
        offers = {s.strip() for s in (p["NIVEL"] or "").split(",") if s.strip()}
        primary = PRIMARY in offers
        secondary = bool(SECONDARY & offers)
        if offers and not (primary or secondary):
            log.add(source, site, "register_out_of_scope", p["NIVEL"])
            continue
        level = ("multiple" if primary and secondary else "primary" if primary
                 else "secondary" if secondary else "unknown")
        if not offers:
            log.add(source, site, "register_missing_level_flag", "active site without NIVEL")
        geometry = feature["geometry"]
        lon, lat = geometry["coordinates"][:2] if geometry else (None, None)
        if (lat is not None and lon is not None and math.isfinite(lat) and math.isfinite(lon)
                and (lat, lon) != (0, 0) and not (-4.4 <= lat <= 13.6 and -82.1 <= lon <= -66.7)):
            log.add(source, site, "register_coordinates_outside_country", f"{lat},{lon}")
            continue
        raw = f'{p["SECTOR"] or ""}|{p["NATURALEZA"] or ""}'
        mapping = crosswalk.get(raw)
        if mapping is None:
            unmapped[raw] += 1
            mapping = {"mgmt_type": "unknown", "group": "unknown"}
        rows.append((source, site, "COL", lat, lon, level, raw, mapping["mgmt_type"], 2026,
                     p["NOMBRE_INS"], mapping["group"]))

    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} sites")
    with duckdb.connect() as con:
        con.execute('CREATE TABLE points (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, '
                    'lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, '
                    'name VARCHAR, "group" VARCHAR)')
        con.executemany("INSERT INTO points VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        stats = write_points(con, "points", META, log)
    return {**stats, "n_register_sites": len(seen)}
