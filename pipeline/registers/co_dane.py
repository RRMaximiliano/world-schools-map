"""Colombia's DANE Sistema de Identificación de Sedes Educativas, 2026."""
from __future__ import annotations

import csv
import io
from zipfile import ZipFile

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = "https://geoportal.dane.gov.co/descargas/sedes-sise/CSV_sedesSISE.zip"
FILE = "CSV_sedesSISE.zip"
MEMBER = "CSV_sedesSISE/CSV_sedesSISE.csv"

META = {
    "source": "co_dane",
    "country_iso3": "COL",
    "name": "SISE active educational sites, October 2026",
    "publisher": "Departamento Administrativo Nacional de Estadística (DANE)",
    "url": "https://geoportal.dane.gov.co/servicios/descarga-y-metadatos/datos-geoestadisticos/?cod=116",
    "download_urls": [URL],
    "licence": "CC BY 4.0",
    "licence_url": "https://geoportal.dane.gov.co/acerca-del-geoportal/licencia-y-condiciones-de-uso/",
    "reference_year": 2026,
    "notes": ("One row per active site code. Keeps primary and secondary sites and flags records with no "
              "recorded level. SISE includes schools located by local education secretariats and the 0/0 "
              "sentinel for sites without coordinates. The management fields do not specify private funding."),
}

PRIMARY = "EDUCACIÓN BÁSICA PRIMARIA"
SECONDARY = {"EDUCACIÓN BÁSICA SECUNDARIA", "EDUCACIÓN MEDIA"}
BBOX = (-82.2, -66.6, -4.5, 14.0)  # includes San Andrés and Providencia


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, note=META["name"])


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    unmapped = {}
    fields = ("source_id", "name", "lat", "lon", "level", "raw", "mgmt_type", "grp")
    columns = {field: [] for field in fields}
    west, east, south, north = BBOX
    with ZipFile(raw_dir(META) / FILE) as archive, archive.open(MEMBER) as member:
        for row in csv.DictReader(io.TextIOWrapper(member, encoding="utf-8-sig", newline="")):
            sid = row["COD_DANE"].strip()
            assert sid.isdecimal(), f"{source}: expected a numeric school identifier"
            if row["ESTADO"] != "ACTIVA":
                log.add(source, sid, "register_inactive", row["ESTADO"])
                continue
            raw_level = row["NIVEL"].strip()
            levels = {value.strip() for value in raw_level.split(",")}
            primary = PRIMARY in levels
            secondary = bool(SECONDARY & levels)
            unknown = raw_level in {"", "NULL"}
            if not (primary or secondary or unknown):
                log.add(source, sid, "register_out_of_scope", raw_level)
                continue
            level = "multiple" if primary and secondary else "primary" if primary else "secondary" if secondary else "unknown"
            lat, lon = (float(row[key]) if row[key] not in {"", "NULL"} else None for key in ("LATITUD", "LONGITUD"))
            if lat is not None and lon is not None and (lat, lon) != (0, 0):
                if not (west <= lon <= east and south <= lat <= north):
                    log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                    continue
                if unknown:
                    log.add(source, sid, "register_missing_level_flag", "Active site without a reported level")
            raw = f"{row['SECTOR']}|{row['NATURALEZA']}"
            mapping = crosswalk.get(raw)
            if mapping is None:
                unmapped[raw] = unmapped.get(raw, 0) + 1
                mapping = {"mgmt_type": "unknown", "group": "unknown"}
            values = (sid, row["NOMBRE_INS"], lat, lon, level, raw, mapping["mgmt_type"], mapping["group"])
            for column, value in zip(columns.values(), values):
                column.append(value)

    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} schools; mapped to unknown")
    with duckdb.connect() as con:
        con.execute("""CREATE TABLE reg AS
            SELECT $source AS source, 'COL' AS country_iso3, $year::INTEGER AS year,
                   unnest($source_id::VARCHAR[]) AS source_id, unnest($name::VARCHAR[]) AS name,
                   unnest($lat::DOUBLE[]) AS lat, unnest($lon::DOUBLE[]) AS lon,
                   unnest($level::VARCHAR[]) AS level, unnest($raw::VARCHAR[]) AS mgmt_type_raw,
                   unnest($mgmt_type::VARCHAR[]) AS mgmt_type, unnest($grp::VARCHAR[]) AS "group"
            """, {"source": source, "year": META["reference_year"], **columns})
        return write_points(con, "reg", META, log)
