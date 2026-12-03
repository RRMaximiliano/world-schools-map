"""Argentina's active Padrón sites, geocoded by the official Georef release at CUE-anexo level."""
from __future__ import annotations

import csv
import math
from collections import Counter

import duckdb
import openpyxl

from common import DropLog, fetch as fetch_file
from registers import load_crosswalk, raw_dir, write_points

PADRON = "https://www.argentina.gob.ar/sites/default/files/2026.09.07_padron_oficial_establecimientos_educativos_die.xlsx"
GEOREF = "https://apis.datos.gob.ar/georef/api/v2.0/establecimientos-educativos.csv"
FILES = ("padron-2026-09-07.xlsx", "georef-establecimientos.csv")

META = {
    "source": "ar_padron",
    "country_iso3": "ARG",
    "name": "Padrón Oficial de Establecimientos Educativos with Georef coordinates",
    "publisher": "Secretaría de Educación and Georef, Argentina",
    "url": "https://www.datos.gob.ar/es/dataset/educacion-padron-oficial-establecimientos-educativos",
    "download_urls": [PADRON, GEOREF],
    "licence": "CC BY 4.0 (Padrón); Not stated (Georef extract)",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2026,
    "notes": "The September 2026 register supplies active offers and management. Georef's live bulk export "
             "supplies approximate Mapa Educativo Nacional coordinates by nine-digit CUE-anexo. Distinct "
             "registered annexes are separate sites.",
}


def fetch(refresh: bool) -> None:
    for url, filename in zip(META["download_urls"], FILES, strict=True):
        fetch_file(url, raw_dir(META) / filename, refresh=refresh)


def build(log: DropLog) -> dict:
    source = META["source"]
    directory = raw_dir(META)
    crosswalk = load_crosswalk(source)
    with (directory / FILES[1]).open(encoding="utf-8-sig", newline="") as file:
        georef = {}
        for row in csv.DictReader(file):
            site = row["id"]
            if site in georef:
                raise ValueError(f"{source}: repeated Georef CUE-anexo {site}")
            try:
                georef[site] = float(row["centroide_lat"]), float(row["centroide_lon"])
            except ValueError:
                georef[site] = None, None

    rows = []
    seen = set()
    unmapped = Counter()
    n_raw = 0
    book = openpyxl.load_workbook(directory / FILES[0], read_only=True, data_only=True)
    try:
        sheet = iter(book["padron"].values)
        for _ in range(12):
            next(sheet)
        headers = next(sheet)
        assert headers[7:9] == ("Cueanexo", "Nombre")
        assert headers[18:21] == ("Primario", "Secundario", "Secundario - INET")
        assert headers[26:29] == ("Primario", "Secundario", "Integración a la modalidad común/ adultos")
        assert headers[34:37] == ("Inicial", "Primario", "Secundario")
        for row_number, row in enumerate(sheet, start=14):
            site = row[7]
            if site is None and row[8] is None:
                continue
            n_raw += 1
            if site is None:
                log.add(source, f"row:{row_number}", "register_missing_source_id")
                continue
            site = str(site).zfill(9)
            if site in seen:
                raise ValueError(f"{source}: repeated Padrón CUE-anexo {site}")
            seen.add(site)
            primary = 1 in (row[18], row[26], row[35])
            secondary = 1 in (row[19], row[20], row[27], row[36])
            if not (primary or secondary):
                log.add(source, site, "register_out_of_scope", "no active primary or secondary offer")
                continue
            level = "multiple" if primary and secondary else "primary" if primary else "secondary"
            lat, lon = georef.get(site, (None, None))
            if (lat is not None and lon is not None and math.isfinite(lat) and math.isfinite(lon)
                    and (lat, lon) != (0, 0) and not (-56.5 <= lat <= -21 and -74 <= lon <= -52.5)):
                log.add(source, site, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
            raw = str(row[1] or "").strip()
            mapping = crosswalk.get(raw)
            if mapping is None:
                unmapped[raw] += 1
                mapping = {"mgmt_type": "unknown", "group": "unknown"}
            rows.append((source, site, "ARG", lat, lon, level, raw, mapping["mgmt_type"], 2026,
                         row[8], mapping["group"]))
    finally:
        book.close()

    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} sites")
    with duckdb.connect() as con:
        con.execute('CREATE TABLE points (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, '
                    'lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, '
                    'name VARCHAR, "group" VARCHAR)')
        con.executemany("INSERT INTO points VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        stats = write_points(con, "points", META, log)
    return {**stats, "n_register_rows": n_raw}
