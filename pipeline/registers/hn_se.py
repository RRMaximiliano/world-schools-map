"""Honduras: Secretaría de Educación, coordinates of school sites from SIPLIE (23 March 2020), via HDX.

SIPLIE (Sistema de Planificación de la Infraestructura Educativa) is the Secretaría de Educación's school
infrastructure planning system, run by its Dirección General de Construcciones Escolares y Bienes Inmuebles; OCHA
ROLAC republished its 23 March 2020 extract on HDX (CC BY-IGO). It lists 17,525 centres with department,
municipality, centre code, name, level (nivel), urban/rural zone, address, UTM and geographic coordinates. It has no
management field. It feeds the Plan Maestro de Infraestructura Educativa (planmaestro.se.gob.hn) for the public network,
but nothing in the file or its documentation says it lists only public schools, and a few names suggest private
bilingual schools. So its schools have type unknown: the register adds locations, and a school matched to an
OpenStreetMap school keeps that school's type (see DECISIONS.md, Honduras). The Secretaría's school administration system (SACE) offers no open bulk list.

Scope. Centres whose levels are only pre-basic (Pre-Básica-Jardines, Pre-Básica-CCPREB community pre-school
centres) or only adult basic education (Básica - Adultos) are dropped. Centres with no level (512) are kept with
level unknown and flagged (register_no_level_flag); some may be pre-schools. Level: Básica (grades 1-9) -> primary;
Media -> secondary; both -> multiple.

Coordinates: the Latitud/Longitud columns; rows whose coordinates are blank or near (0, 0) (a placeholder easting
and northing of 1) are left to write_points, and points outside Honduras are dropped.
"""
from __future__ import annotations

import duckdb
import openpyxl

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = ("https://data.humdata.org/dataset/66d49c45-032f-4549-8e34-7261be1c2c61/resource/"
       "7d9ea034-98a6-4b31-860a-345f2902b252/download/coordenadasporcentroeducativo_siplie_23marzo2020.xlsx")
FILE = "coordenadasporcentroeducativo_siplie_23marzo2020.xlsx"

META = {
    "source": "hn_se",
    "country_iso3": "HND",
    "name": "Coordenadas de planteles educativos a nivel nacional (SIPLIE, 23 March 2020)",
    "publisher": "Secretaría de Educación de Honduras (DIGECEBI, SIPLIE); republished by OCHA ROLAC on HDX",
    "url": "https://data.humdata.org/dataset/centros-educativos-de-honduras",
    "download_urls": [URL],
    "licence": "CC BY-IGO (HDX)",
    "licence_url": "https://creativecommons.org/licenses/by/3.0/igo/",
    "reference_year": 2020,
    "coverage": "school sites in the 2020 planning register",
    "notes": ("Third-party copy: OCHA ROLAC's HDX copy of the Secretaría de Educación's SIPLIE school-infrastructure "
              "extract of March 2020. No management field, so types are unknown unless a matched OpenStreetMap school "
              "has one. Pre-basic-only and adult-only centres are dropped; 512 centres without a level are kept."),
}

BBOX = (-89.4, -83.1, 12.9, 17.5)   # Honduras incl. the Bay Islands and Swan Islands
PRE = {"Pre-Básica-Jardines", "Pre-Básica-CCPREB"}
ADULT = {"Básica - Adultos"}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, note="SIPLIE school coordinates, 23 March 2020 (HDX)")


def build(log: DropLog) -> dict:
    src = META["source"]
    ws = openpyxl.load_workbook(raw_dir(META) / FILE, read_only=True).worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    h = next(i for i, r in enumerate(rows) if r and r[0] == "Departamento")
    col = {c: j for j, c in enumerate(rows[h]) if c}
    need = ["CodigoCentro", "NombreCentro", "Nivel", "Latitud", "Longitud"]
    assert all(c in col for c in need), f"{src}: missing columns"
    lon0, lon1, lat0, lat1 = BBOX
    out = []
    for r in sorted((r for r in rows[h + 1:] if r and r[col["CodigoCentro"]]), key=lambda r: str(r[col["CodigoCentro"]])):
        sid = str(r[col["CodigoCentro"]]).strip()
        levels = {s.strip() for s in str(r[col["Nivel"]] or "").split("/") if s.strip()}
        if levels and levels <= PRE:
            log.add(src, sid, "register_out_of_scope", f"pre-basic only: {r[col['Nivel']]}")
            continue
        if levels and levels <= PRE | ADULT and levels & ADULT:
            log.add(src, sid, "register_out_of_scope", f"adult basic education only: {r[col['Nivel']]}")
            continue
        b, m = "Básica" in levels, "Media" in levels
        level = "multiple" if b and m else "primary" if b else "secondary" if m else "unknown"
        if not levels:
            log.add(src, sid, "register_no_level_flag", "no level recorded; kept with level unknown")
        lat, lon = r[col["Latitud"]], r[col["Longitud"]]
        lat = float(lat) if isinstance(lat, (int, float)) else None
        lon = float(lon) if isinstance(lon, (int, float)) else None
        if lat is not None and lon is not None and abs(lat) > 1e-3 and not (lat0 <= lat <= lat1 and lon0 <= lon <= lon1):
            log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
            continue
        if lat is not None and abs(lat) <= 1e-3:   # placeholder easting/northing of 1 -> about (0, -91.5)
            lat = lon = None
        out.append((sid, lat, lon, level, (r[col["NombreCentro"]] or "").strip()))

    xw = load_crosswalk(src)["SIPLIE"]
    con = duckdb.connect()
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
        level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)""")
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(src, o[0], META["country_iso3"], o[1], o[2], o[3], "SIPLIE", xw["mgmt_type"],
                      META["reference_year"], o[4], xw["group"]) for o in out])
    stats = write_points(con, "reg", META, log)
    stats["by_level"] = dict(con.execute("SELECT level, count(*) FROM _ok GROUP BY 1 ORDER BY 2 DESC").fetchall())
    con.close()
    return stats
