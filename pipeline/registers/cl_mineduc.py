"""Chile: MINEDUC Directorio Oficial de Establecimientos Educacionales 2026.

The RAR holds a semicolon-delimited CSV (UTF-8 with BOM in the 2026 release, despite older releases being
latin-1), the record layout PDF and a frequency workbook. Coordinates use a decimal comma and are left-padded with
spaces; the layout calls them "solo referencial" (approximate).

Scope. The directory lists every establishment ever given an RBD; ESTADO_ESTAB = 1 (funcionando) are kept and
2 (en receso), 3 (cerrado), 4 (autorizado sin matrícula) are dropped as inactive. ENS_01..ENS_11 list the teaching
codes (Anexo II) with at least one student enrolled on 30 April: an establishment whose only code is 10 (Educación
Parvularia) is pre-primary only and dropped. Functioning establishments with no enrolment have no teaching codes,
so their level cannot be read; they are kept with level unknown and flagged (register_no_enrolment_flag).

Level from the teaching codes: 110-199 (básica, regular and adult) -> primary, 310-999 (media, all tracks) ->
secondary, both -> multiple, otherwise (special education 2xx only, or no codes) unknown. Básica covers grades 1-8,
so "primary" here includes the two lower-secondary grades (ISCED 2) that básica schools teach.
"""
from __future__ import annotations

import shutil
import subprocess

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = "https://datosabiertos.mineduc.cl/wp-content/uploads/2026/12/Directorio-EE-oficial-2026.rar"
RAR = "Directorio-EE-oficial-2026.rar"
CSV_GLOB = "*Directorio_Oficial_EE_2026*.csv"

META = {
    "source": "cl_mineduc",
    "country_iso3": "CHL",
    "name": "Directorio Oficial de Establecimientos Educacionales 2026",
    "publisher": "Centro de Estudios, Ministerio de Educación (MINEDUC), Chile",
    "url": "https://datosabiertos.mineduc.cl/directorio-de-establecimientos-educacionales/",
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "notes": ("Functioning establishments (ESTADO_ESTAB = 1) as of 30 April 2026, minus those whose only enrolled "
              "teaching code is parvularia; about 1,200 functioning establishments without enrolment have no "
              "teaching codes and are kept with level unknown (some are kindergartens). Coordinates are approximate "
              "(referencial), and básica (grades 1-8) is coded primary."),
}

# Rough bounding box of Chile incl. Easter Island, Juan Fernández and Escuela Villa Las Estrellas (RBD 8486) on
# King George Island, Chilean Antarctic Territory (lon_min, lon_max, lat_min, lat_max).
BBOX = (-110.0, -58.0, -63.5, -17.0)
ESTADO = {"1": "Funcionando", "2": "En receso", "3": "Cerrado", "4": "Autorizado sin matrícula"}
ENS = [f"ENS_{i:02d}" for i in range(1, 12)]
PARVULARIA = 10


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / RAR, refresh=refresh,
                 note="MINEDUC Directorio Oficial de Establecimientos Educacionales 2026 (RAR: CSV, layout PDF, "
                      "frequencies xlsx)")


def _extract() -> str:
    """Extract the RAR into a fresh folder next to it and return the CSV path."""
    bsdtar = shutil.which("bsdtar")
    assert bsdtar, "cl_mineduc: bsdtar is needed to extract the RAR archive"
    d = raw_dir(META) / "extracted"
    if d.exists():
        shutil.rmtree(d)
    d.mkdir()
    subprocess.run([bsdtar, "-xf", str(raw_dir(META) / RAR), "-C", str(d)], check=True)
    csvs = sorted(d.rglob(CSV_GLOB))
    assert len(csvs) == 1, f"cl_mineduc: expected one directory CSV in the archive, found {csvs}"
    return str(csvs[0])


def build(log: DropLog) -> dict:
    src = META["source"]
    con = duckdb.connect()
    path = _extract()
    con.execute(f"""CREATE OR REPLACE TABLE raw AS SELECT * FROM read_csv('{path}', delim=';', header=true,
        all_varchar=true, encoding='utf-8', quote='', strict_mode=true)""")
    missing = [c for c in ["RBD", "NOM_RBD", "COD_DEPE2", "LATITUD", "LONGITUD", "ESTADO_ESTAB", *ENS]
               if c not in [r[0] for r in con.execute("DESCRIBE raw").fetchall()]]
    assert not missing, f"{src}: missing columns {missing}"
    ens = ", ".join(f"try_cast(trim({c}) AS INTEGER)" for c in ENS)
    con.execute(f"""CREATE OR REPLACE TABLE raw AS SELECT trim(RBD) AS sid, trim(NOM_RBD) AS name,
            trim(COD_DEPE2) AS depe2, trim(ESTADO_ESTAB) AS estado, trim(MATRICULA) AS matricula,
            try_cast(replace(trim(LATITUD), ',', '.') AS DOUBLE) AS lat,
            try_cast(replace(trim(LONGITUD), ',', '.') AS DOUBLE) AS lon,
            list_sort(list_filter([{ens}], x -> x IS NOT NULL AND x > 0)) AS ens
        FROM raw""")
    n_null = con.execute("SELECT count(*) FROM raw WHERE sid IS NULL OR sid = ''").fetchone()[0]
    assert n_null == 0, f"{src}: {n_null} rows without RBD"

    # Inactive establishments.
    for sid, st in con.execute("SELECT sid, estado FROM raw WHERE estado IS DISTINCT FROM '1' "
                               "ORDER BY sid::INTEGER").fetchall():
        log.add(src, sid, "register_inactive", f"ESTADO_ESTAB={st} {ESTADO.get(st, '(not in layout)')}")
    con.execute("CREATE OR REPLACE TABLE s AS SELECT * FROM raw WHERE estado = '1'")

    # Scope: pre-primary only (every enrolled teaching code is 10, Educación Parvularia).
    parv_only = f"len(ens) > 0 AND list_bool_and(list_transform(ens, x -> x = {PARVULARIA}))"
    for sid, in con.execute(f"SELECT sid FROM s WHERE {parv_only} ORDER BY sid::INTEGER").fetchall():
        log.add(src, sid, "register_out_of_scope", "parvularia only (ENS code 10)")
    con.execute(f"CREATE OR REPLACE TABLE s AS SELECT * FROM s WHERE NOT ({parv_only})")
    # Functioning but with no teaching codes. Those reporting no enrolment this year (MATRICULA <> 1) teach no
    # students, so they are dropped (decision 2026-12-03, DECISIONS.md); any with enrolment are kept, level unknown.
    for sid, mat, name in con.execute("SELECT sid, matricula, name FROM s WHERE len(ens) = 0 "
                                      "ORDER BY sid::INTEGER").fetchall():
        if mat == "1":
            log.add(src, sid, "register_no_teaching_codes_flag", f"MATRICULA={mat}; kept with level unknown; {name}")
        else:
            log.add(src, sid, "register_no_enrolment", f"MATRICULA={mat}; no teaching codes; {name}")
    con.execute("CREATE OR REPLACE TABLE s AS SELECT * FROM s WHERE NOT (len(ens) = 0 AND matricula IS DISTINCT FROM '1')")

    # Coordinates outside Chile (missing or (0, 0) points are left to write_points).
    lon0, lon1, lat0, lat1 = BBOX
    outside = f"""lat IS NOT NULL AND lon IS NOT NULL AND NOT (abs(lat) < 1e-6 AND abs(lon) < 1e-6)
        AND NOT (lon BETWEEN {lon0} AND {lon1} AND lat BETWEEN {lat0} AND {lat1})"""
    for sid, lat, lon in con.execute(f"SELECT sid, lat, lon FROM s WHERE {outside} ORDER BY sid::INTEGER").fetchall():
        log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
    con.execute(f"CREATE OR REPLACE TABLE s AS SELECT * FROM s WHERE NOT ({outside})")

    # Management through the crosswalk; unmapped values become unknown and are flagged once per value.
    xw = load_crosswalk(src)
    con.execute("CREATE OR REPLACE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    for value, n in con.execute("""SELECT coalesce(depe2, 'NULL'), count(*) FROM s
            WHERE depe2 IS NULL OR depe2 NOT IN (SELECT value FROM xw) GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, value, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")

    con.execute(f"""CREATE OR REPLACE TABLE reg AS
        WITH lv AS (SELECT *, list_bool_or(list_transform(ens, x -> x BETWEEN 110 AND 199)) AS has_p,
                              list_bool_or(list_transform(ens, x -> x BETWEEN 310 AND 999)) AS has_s FROM s)
        SELECT '{src}' AS source, lv.sid AS source_id, '{META['country_iso3']}' AS country_iso3,
               lv.lat::DOUBLE AS lat, lv.lon::DOUBLE AS lon,
               CASE WHEN has_p AND has_s THEN 'multiple' WHEN has_p THEN 'primary' WHEN has_s THEN 'secondary'
                    ELSE 'unknown' END AS level,
               lv.depe2 AS mgmt_type_raw, coalesce(xw.mgmt_type, 'unknown') AS mgmt_type,
               {META['reference_year']}::INTEGER AS year, nullif(lv.name, '') AS name,
               coalesce(xw.grp, 'unknown') AS "group"
        FROM lv LEFT JOIN xw ON lv.depe2 = xw.value
        ORDER BY source_id""")
    return write_points(con, "reg", META, log)
