"""Guatemala's 2022 MINEDUC education register with geographic locations."""
from __future__ import annotations

from collections import Counter

import duckdb
import openpyxl

from common import DropLog, fetch as fetch_file
from registers import load_crosswalk, raw_dir, write_points

FILE = "establecimientos_2021-2022.xlsx"
URL = ("https://datosabiertos.mineduc.gob.gt/dataset/6daf991d-59fc-4f2c-a64c-35759ee6cba0/"
       "resource/7a77d360-80a7-4ce7-a0b9-9432c3cf27d3/download/" + FILE)
META = {
    "source": "gt_mineduc",
    "country_iso3": "GTM",
    "public_only": True,   # lists public schools only, or mostly (see DECISIONS.md)
    "name": "Información de Establecimientos Educativos con Ubicación (2022)",
    "publisher": "Ministerio de Educación, Guatemala",
    "url": "https://datosabiertos.mineduc.gob.gt/dataset/informacion-de-establecimientos-educativos-del-2013-al-2022",
    "download_urls": [URL],
    "licence": "CC0 1.0",
    "licence_url": "https://creativecommons.org/publicdomain/zero/1.0/",
    "reference_year": 2022,
    # Partial coverage (decision 2026-12-03, DECISIONS.md): nearly every point is a public school, because private
    # schools mostly lack coordinates in the workbook, so unmatched OpenStreetMap schools are not labelled "not in
    # the register".
    "coverage": "public schools with coordinates",
    "notes": "Final preliminary 2022 workbook. The portal's CSV is missing fields on some rows that are complete "
             "in the workbook. Use PRIMARIA, BASICO and DIVERSIFICADO. Collapse official codes when "
             "name, sector, municipal code and point match exactly. Coordinate coverage is particularly sparse "
             "for private schools. The download host may require adding "
             "its missing DigiCert intermediate to the client's certificate bundle.",
}

LEVELS = {"PRIMARIA": "primary", "BASICO": "secondary", "DIVERSIFICADO": "secondary"}


def fetch(refresh: bool) -> None:
    # The host sends only its leaf certificate; common.fetch adds DigiCert's published intermediate (verification on).
    fetch_file(URL, raw_dir(META) / FILE, refresh=refresh,
               extra_ca="http://cacerts.digicert.com/DigiCertG5TLSRSA4096SHA3842021CA1-1.crt")


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    rows = []
    unmapped = Counter()
    n_latest = 0
    seen = set()
    workbook = openpyxl.load_workbook(raw_dir(META) / FILE, read_only=True, data_only=True)
    try:
        sheet = iter(workbook["E-2021-2022"].values)
        headers = next(sheet)
        assert headers[:6] == ("CodDepartamento", "Departamento", "CodMuni", "Municipio",
                               "CodigoEst", "NombreEstablecimiento")
        assert headers[9] == "Nivel"
        assert headers[13:17] == ("Latitud", "Longitud", "Año", "Sector")
        for row_number, row in enumerate(sheet, start=2):
            if not any(row):
                continue
            site = row[4] or f"row:{row_number}"
            year = row[15] or ""
            if not year:
                log.add(source, site, "register_incomplete_row", f"row {row_number} has no year")
                continue
            if not year.startswith("2022 "):
                log.add(source, site, "register_other_vintage", year)
                continue
            n_latest += 1
            if site in seen:
                raise ValueError(f"{source}: repeated 2022 establishment code {site}")
            seen.add(site)
            level = LEVELS.get(row[9])
            if level is None:
                log.add(source, site, "register_out_of_scope", row[9] or "")
                continue
            raw = (row[16] or "").strip()
            mapping = crosswalk.get(raw)
            if mapping is None:
                unmapped[raw] += 1
                mapping = {"mgmt_type": "unknown", "group": "unknown"}
            rows.append((site, str(row[0]) + str(row[2]), (row[5] or "").strip(), row[13], row[14], level, raw,
                         mapping["mgmt_type"], mapping["group"]))
    finally:
        workbook.close()
    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} establishments")

    with duckdb.connect() as con:
        con.execute("""CREATE TABLE raw (id VARCHAR, municipality VARCHAR, name VARCHAR, y VARCHAR, x VARCHAR,
                       level VARCHAR, sector VARCHAR, mgmt_type VARCHAR, grp VARCHAR)""")
        con.executemany("INSERT INTO raw VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        con.execute("""CREATE TABLE coordinates AS SELECT *, try_cast(y AS DOUBLE) AS lat, try_cast(x AS DOUBLE) AS lon
                       FROM raw""")
        outside = ("coalesce(isfinite(lat) AND isfinite(lon) AND (lat <> 0 OR lon <> 0)"
                   " AND NOT (lat BETWEEN 13.5 AND 18 AND lon BETWEEN -92.5 AND -88), false)")
        for site, lat, lon in con.execute(f"SELECT id, lat, lon FROM coordinates WHERE {outside}").fetchall():
            log.add(source, site, "register_coordinates_outside_country", f"{lat},{lon}")
        # No site identifier is published. A literal point match must also agree on name, sector and municipality.
        con.execute(f"""CREATE TABLE ranked AS
            SELECT *, min(id) OVER same_site AS site, count(DISTINCT level) OVER same_site AS levels
            FROM coordinates WHERE NOT ({outside})
            WINDOW same_site AS (PARTITION BY municipality, upper(name), sector, lat, lon,
                CASE WHEN lat IS NULL OR lon IS NULL OR (lat = 0 AND lon = 0) OR name = '' THEN id END)""")
        for site, retained in con.execute("SELECT id, site FROM ranked WHERE id <> site").fetchall():
            log.add(source, site, "register_collapsed_to_site", retained)
        con.execute(f"""CREATE TABLE points AS SELECT '{source}' AS source, id AS source_id, 'GTM' AS country_iso3,
            lat, lon, CASE WHEN levels > 1 THEN 'multiple' ELSE level END AS level, sector AS mgmt_type_raw,
            mgmt_type, 2022 AS year, name, grp AS "group" FROM ranked WHERE id = site""")
        stats = write_points(con, "points", META, log)
    return {**stats, "n_register_rows_2022": n_latest}
