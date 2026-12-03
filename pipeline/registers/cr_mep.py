"""Costa Rica's 2026 SABER school roster and SIGMEP point layers, joined by CODSABER."""
from __future__ import annotations

from collections import Counter
import json
import math
from time import sleep
from urllib.parse import urlencode

import duckdb
import openpyxl

from common import DropLog, fetch as fetch_file
from registers import load_crosswalk, raw_dir, write_points

NOMINA = "https://www.mep.go.cr/sites/default/files/2026-10/CENomina2026.xlsx"
SERVICE = "https://services1.arcgis.com/aWQmxJWy7lM2Qqmo/arcgis/rest/services/CE_Publicos_CR/FeatureServer"

# The hosted layer caps spatial queries at 1,000 rows even when resultRecordCount is higher.
PAGES = [(0, offset) for offset in range(0, 5000, 1000)] + [(1, 0)]


def page_url(layer: int, offset: int) -> str:
    query = urlencode(dict(f="json", where="1=1", outFields="FID,CODSABER,ESTADO", outSR=4326,
                           orderByFields="FID", resultRecordCount=1000, resultOffset=offset))
    return f"{SERVICE}/{layer}/query?{query}"


META = {
    "source": "cr_mep",
    "country_iso3": "CRI",
    "name": "Nómina de Centros Educativos 2026 and SIGMEP school locations",
    "publisher": "Ministerio de Educación Pública, Costa Rica",
    "url": "https://mep.go.cr/acerca-del-mep/analisis-estadistico/estadisticas-educativas",
    "download_urls": [NOMINA, *(page_url(*page) for page in PAGES)],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "notes": "The October 2026 SIGMEP public and private point layers supply WGS84 coordinates. The 2026 "
             "SABER roster supplies sector and grade coverage. Keep primary, secondary (including technical), "
             "and special education. Exclude adult-only centres and preschools.",
}


def page_name(layer: int, offset: int) -> str:
    return f"saber-2026-10-l{layer}-offset{offset}.json"


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    fetch_file(NOMINA, directory / "CENomina2026.xlsx", refresh=refresh)
    for layer, offset in PAGES:
        fetch_file(page_url(layer, offset), directory / page_name(layer, offset), refresh=refresh)
        if refresh:
            sleep(0.3)


def build(log: DropLog) -> dict:
    source = META["source"]
    directory = raw_dir(META)
    crosswalk = load_crosswalk(source)
    coords = {}
    inactive = set()
    for layer, offset in PAGES:
        data = json.loads((directory / page_name(layer, offset)).read_text())
        assert data["spatialReference"]["wkid"] == 4326
        if offset == max(o for layer_id, o in PAGES if layer_id == layer):
            assert not data.get("exceededTransferLimit"), f"{source}: add pages for layer {layer}"
        for point in data["features"]:
            attrs = point["attributes"]
            site = (attrs["CODSABER"] or "").strip()
            if not site:
                log.add(source, f"gis:{layer}:{attrs['FID']}", "register_missing_source_id")
                continue
            if attrs["ESTADO"] != "ACTIVO":
                inactive.add(site)
                continue
            if site in coords:
                raise ValueError(f"{source}: repeated SIGMEP site {site}")
            xy = point.get("geometry") or {}
            coords[site] = xy.get("y"), xy.get("x")

    rows = []
    seen = set()
    unmapped = Counter()
    book = openpyxl.load_workbook(directory / "CENomina2026.xlsx", read_only=True, data_only=True)
    try:
        sheet = book["Listado de Centros Educativos"].iter_rows(min_row=11, values_only=True)
        headers = next(sheet)
        assert headers[:3] == ("CODSABER", "CODPRES", "NOMBRE")
        assert headers[16:22] == (
            "CICLO MATERNO INFANTIL Y CICLO DE TRANSICIÓN", "I Y II CICLOS EDUCACIÓN GENERAL BÁSICA",
            "III CICLO Y EDUCACIÓN DIVERSIFICADA", "EDUCACIÓN TÉCNICA",
            "EDUCACIÓN PARA PERSONAS JÓVENES Y ADULTOS", "EDUCACIÓN ESPECIAL",
        )
        for row in sheet:
            site = row[0]
            if not site:
                continue
            if site in seen:
                raise ValueError(f"{source}: repeated Nómina CODSABER {site}")
            seen.add(site)
            if site in inactive:
                log.add(source, site, "register_inactive")
                continue
            primary, secondary, technical, _, special = (bool(value) for value in row[17:22])
            secondary |= technical
            if not (primary or secondary or special):
                log.add(source, site, "register_out_of_scope", "no primary, secondary or special enrolment")
                continue
            level = ("multiple" if primary and secondary else "primary" if primary
                     else "secondary" if secondary else "unknown")
            lat, lon = coords.get(site, (None, None))
            if (lat is not None and lon is not None and math.isfinite(lat) and math.isfinite(lon)
                    and (lat, lon) != (0, 0) and not (4.9 <= lat <= 11.3 and -88 <= lon <= -82.4)):
                log.add(source, site, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
            raw = (row[5] or "").strip()
            mapping = crosswalk.get(raw)
            if mapping is None:
                unmapped[raw] += 1
                mapping = {"mgmt_type": "unknown", "group": "unknown"}
            rows.append((source, site, "CRI", lat, lon, level, raw, mapping["mgmt_type"], 2026,
                         row[2], mapping["group"]))
    finally:
        book.close()

    for site in sorted((coords.keys() | inactive) - seen):
        log.add(source, site, "register_no_roster_match", "SIGMEP point without a 2026 Nómina record")
    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} sites")
    with duckdb.connect() as con:
        con.execute('CREATE TABLE points (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, '
                    'lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, '
                    'name VARCHAR, "group" VARCHAR)')
        con.executemany("INSERT INTO points VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        stats = write_points(con, "points", META, log)
    return {**stats, "n_roster_rows": len(seen)}
