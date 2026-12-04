"""Spain's national RCD register in the regions without an existing point register."""
import json
import re
from urllib.parse import urlencode

import shapely
from shapely.geometry import shape

import common
from common import DropLog
from registers import _gisco, raw_dir
from registers._point_rows import coordinate
from registers.es_rcd import IGN, REGIONS

PROVINCES = {province: nuts for _, nuts, provinces in REGIONS.values() for province in provinces}
NUTS_CODES = sorted(set(PROVINCES.values()))
BOUNDARIES = {
    code: IGN + "?" + urlencode({"f": "json", "limit": 2000, "codnut2": code, "nationallevelname": "Municipio"})
    for code in NUTS_CODES
}
META = {
    "source": "es_gisco",
    "country_iso3": "ESP",
    "name": "Registro Estatal de Centros Docentes (Eurostat GISCO, eight regions)",
    "publisher": "Spanish Ministry of Education via Eurostat GISCO; boundaries from IGN",
    "url": _gisco.METADATA,
    "download_urls": [_gisco.country_csv("ES", 2026), *BOUNDARIES.values()],
    "licence": "Spanish state public-sector reuse (Royal Decree 1495/2011); IGN CC BY 4.0",
    "licence_url": "https://www.boe.es/eli/es/rd/2011/10/24/1495/con",
    "reference_year": 2026,
    "coverage": "Asturias, Cantabria, Castilla-La Mancha, Extremadura, Murcia, La Rioja, Ceuta and Melilla",
    "notes": ("GISCO's 9 April 2026 snapshot of the Ministry RCD, excluding the eleven regions in es_regions. "
              "Check the RCD centre code and IGN regional geography. Use only facility types that establish school "
              "scope: GISCO mislabels many secondary institutes as tertiary and assigns school levels to language "
              "and music academies. GISCO PUBLIC on a private facility generally denotes concertado, verified "
              "against the national RCD by centre code. Two conflicting codes take the explicit RCD contract status."),
}

BBOX = (-7.6, 0.4, 35.2, 43.9)
CENTRE = re.compile(r"ES_(\d{2})\d{6}")
RCD_CONTRACT_EXCEPTIONS = {"ES_13001728": "RCD NO CONCERTADO", "ES_16010315": "RCD CONCERTADO"}
# Facility type is the RCD's structured category. A join by centre code to
# es_rcd verifies the core categories and GISCO's coding of concertados.
SCHOOL_TYPES = {
    "COLEGIO DE EDUCACIÓN INFANTIL Y PRIMARIA": {"1"},
    "COLEGIO DE EDUCACIÓN PRIMARIA": {"1"},
    "COLEGIO RURAL AGRUPADO": {"1"},
    "COLEGIO PÚBLICO RURAL": {"1"},
    "COLEGIO DE EDUCACIÓN OBLIGATORIA": {"1", "2"},
    "COLEGIO DE EDUCACIÓN INFANTIL, PRIMARIA Y SECUNDARIA": {"1", "2"},
    "COLEGIO DE EDUCACIÓN INFANTIL PRIMARIA Y PRIMER CICLO DE ESO": {"1", "2"},
    "CENTRO DE EDUCACIÓN OBLIGATORIA": {"1", "2"},
    "CENTRO DE EDUCACIÓN ESPECIAL": {"1", "2"},
    "CENTRO PÚBLICO DE EDUCACIÓN BÁSICA": {"1", "2"},
    "INSTITUTO DE EDUCACIÓN SECUNDARIA": {"2", "3"},
    "INSTITUTO DE EDUCACIÓN SECUNDARIA (IES)": {"2", "3"},
    "INSTITUTO DE EDUCACIÓN SECUNDARIA OBLIGATORIA": {"2"},
    "SECCIÓN DE INSTITUTO DE EDUCACIÓN SECUNDARIA": {"2", "3"},
    "CENTRO PÚBLICO INTEGRADO DE FORMACIÓN PROFESIONAL": {"3"},
    "CENTRO INTEGRADO DE FORMACIÓN Y EXPERIENCIAS AGRARIAS": {"3"},
    "CENTRO PRIVADO DE EDUCACIÓN PRIMARIA": {"1"},
    "CENTRO PRIVADO DE EDUCACIÓN INFANTIL Y PRIMARIA": {"1"},
    "CENTRO PRIVADO DE EDUCACIÓN INFANTIL PRIMARIA Y SECUNDARIA": {"1", "2"},
    "CENTRO PRIVADO DE EDUCACIÓN INFANTIL, PRIMARIA Y ESO": {"1", "2"},
    "CENTRO PRIVADO DE EDUCACIÓN INFANTIL, PRIMARIA, SECUNDARIA Y EDUCACIÓN ESPECIAL": {"1", "2"},
    "CENTRO PRIVADO CONCERTADO DE EDUCACIÓN INFANTIL, PRIMARIA, SECUNDARIA Y EDUCACIÓN ESPECIAL": {"1", "2"},
    "CENTRO PRIVADO DE EDUCACIÓN PRIMARIA Y SECUNDARIA": {"1", "2"},
    "CENTRO PRIVADO DE EDUCACIÓN SECUNDARIA": {"2", "3"},
    "CENTRO PRIVADO DE EDUCACIÓN ESPECIAL": {"1", "2"},
    "CENTRO PRIVADO DE FORMACIÓN PROFESIONAL ESPECÍFICA": {"3"},
    "CENTRO PRIVADO DE FORMACIÓN PROFESIONAL": {"3"},
    "CENTRO PRIVADO INTEGRADO DE FORMACIÓN PROFESIONAL": {"3"},
}


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)
    for code, url in BOUNDARIES.items():
        common.fetch(url, raw_dir(META) / f"ign_municipios_{code}.json", refresh=refresh)


def _boundaries():
    boundaries = {}
    for code in NUTS_CODES:
        data = json.loads((raw_dir(META) / f"ign_municipios_{code}.json").read_text(encoding="utf-8"))
        boundaries[code] = shapely.union_all([shapely.make_valid(shape(f["geometry"])) for f in data["features"]])
        if boundaries[code].is_empty:
            raise ValueError(f"No IGN municipality geometries for {code}")
        shapely.prepare(boundaries[code])
    return boundaries


def _exclude(row, boundaries):
    code = CENTRE.fullmatch(row["id"])
    region = PROVINCES.get(code[1]) if code else None
    if not region:
        return "register_outside_coverage", "RCD province outside the eight regions"
    lat, lon = coordinate(row["lat"]), coordinate(row["lon"])
    if lat is not None and lon is not None and not shapely.intersects_xy(boundaries[region], lon, lat):
        return "register_coordinates_outside_coverage", f"{region}: {lat},{lon}"
    return None


def _management(row, raw):
    kind = row["facility_type"]
    if (contract := RCD_CONTRACT_EXCEPTIONS.get(row["id"])):
        return f"{raw}|{contract}"
    if kind.startswith("CENTRO PRIVADO CONCERTADO "):
        return f"{raw}|CONCERTADO"
    if kind.startswith("CENTRO PRIVADO "):
        return f"{raw}|PRIVATE FACILITY"
    return raw


def build(log: DropLog) -> dict:
    boundaries = _boundaries()
    return _gisco.build(
        META, BBOX, log, exclude=lambda row: _exclude(row, boundaries),
        levels_for=lambda row: SCHOOL_TYPES.get(row["facility_type"], set()), management=_management,
    )
