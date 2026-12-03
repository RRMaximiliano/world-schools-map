"""Spain: regional open school directories (Spain has no national open file with coordinates).

Covered: Catalonia (CT), Comunitat Valenciana (VC), Andalucía (AN), Castilla y León (CL), Comunidad de Madrid (MD),
Navarra (NC), Euskadi (PV), Galicia (GA), Aragón (AR), Illes Balears (IB) and Canarias (CN), the regions whose open
directory gives both coordinates and a public/private field. Not covered (reasons in META notes): Cantabria
(non-commercial licence), Extremadura, Asturias, Castilla-La Mancha, Murcia, La Rioja, Ceuta and Melilla.

source_id is '<ISO 3166-2:ES region code>:<centre code>' and mgmt_type_raw is '<region>|<value>', with '|CIF R' or
'|NIF R' appended where the titular's tax ID starts with R (congregaciones e instituciones religiosas), which sets the
group to religious; Catalonia's raw value carries the titularity name instead (its codes 23-25 are religious owners).
Euskadi's raw value carries its undocumented dependencia code (DEPE); it gives no concierto status, so its private
centres are private_unspecified. Illes Balears shows concierto only in a private centre's type, which its raw value
carries.

Scope. Kept: centres teaching primaria, ESO, bachillerato, FP básica or grado medio (upper-secondary vocational), or
special education (educación especial). Dropped as register_out_of_scope: infant-only centres, adult education, official
language schools, music, dance, arts and sports schools (régimen especial), higher education, offices and support teams,
hospital classrooms, second-chance training units (PFI in Catalonia, UFIL in Madrid). How each region shows scope:
  CT  study flags per centre (EPRI; ESO, BATX, CFPM, IFE; EE; ESTR = foreign curriculum, level unknown).
  AN  per-stage enrolment flags by sector (pub_ / priv_c_ concertado / priv_noc_ no concertado).
  NC  'Sí'/'No' flag per study (NC_STAGES); IB  list of stages per centre (IB_STAGES).
  VC, CL, MD, PV, GA, AR, CN  the generic centre type only (TYPES below); a private FP centre may teach grado superior
      only and is kept anyway, because the type does not say which cycles it runs.
Level: primary, secondary, multiple when both; special-education-only and foreign-curriculum centres are unknown, and
so are generic private types (Galicia CPR, Aragón 'varias enseñanzas').
Coordinates: Madrid, Navarra (SITNA), Euskadi and Aragón give ETRS89 UTM zone 30N, converted here with the Krüger
series (sub-millimetre in the zone); the others give WGS84 degrees (Canarias too, so no REGCAN95 conversion is needed).
"""
from __future__ import annotations

import functools
import math

import duckdb
from duckdb.typing import DOUBLE

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

CT_CURS = "2026/2027"
URLS = {
    "CT": ("https://analisi.transparenciacatalunya.cat/resource/kvmv-ahh4.csv?$where=curs%3D%27"
           + CT_CURS.replace("/", "%2F") + "%27&$limit=50000&$order=codi_centre"),
    "VC": ("https://dadesobertes.gva.es/dataset/68eb1d94-76d3-4305-8507-e1aab7717d0e/resource/"
           "1aa53c3a-4639-41aa-ac85-d58254c428c0/download/centros-docentes-de-la-comunitat-valenciana.csv"),
    "AN": ("https://www.juntadeandalucia.es/datosabiertos/portal/dataset/e039df22-4b82-4d0d-9884-0ab5952e24e4/"
           "resource/b5924e81-0b53-4418-9d93-b1f39ba1ef65/download/da_centros.csv"),
    "CL": ("https://analisis.datosabiertos.jcyl.es/api/explore/v2.1/catalog/datasets/directorio-de-centros-docentes/"
           "exports/csv?delimiter=%3B&lang=es"),
    "MD": ("https://datos.comunidad.madrid/dataset/c750856d-3166-4dac-8e80-d1b824c968b5/resource/"
           "28d60557-1d73-4281-ab08-6cfd3b2f5f83/download/centros_educativos.csv"),
    "NC": ("https://datosabiertos.navarra.es/dataset/37044915-b9fe-47f6-8e1e-f6bb9a3e1cc8/resource/"
           "68bf4158-9db6-4dc4-9e37-a45f0bf12fbd/download/centros-educativos-2026-2027.csv"),
    "PV": ("https://opendata.euskadi.eus/contenidos/ds_localizaciones/centros_docentes_no_universit/es_euskadi/"
           "adjuntos/dirgennouniv.csv"),
    "AR": "https://opendata.aragon.es/GA_OD_Core/download?resource_id=167&formato=csv",
    "IB": "https://intranet.caib.es/opendatacataleg/datastore/dump/cebbad85-6531-4e2d-a240-f88465f2070e",
    "CN": ("https://datos.canarias.es/catalogos/general/dataset/f6b15811-014b-46f7-a858-fe48b062ed05/resource/"
           "b5e08adf-841b-4ba5-a599-4339e772d792/download/centros.csv"),
}
# Galicia: the open-data portal's download is the Consellería's search export, one CSV per province.
GA_PROVINCES = ("15", "27", "32", "36")
for _p in GA_PROVINCES:
    URLS[f"GA{_p}"] = ("https://www.edu.xunta.gal/centroseducativos/BuscaCentros.do?campoDeControl=S&centrarMapa=N"
                       f"&concello&provincia={_p}&d-148912-e=1&ensinoPrincipal=0&DIALOG-EVENT-buscar=Buscar"
                       "&listaGpsCentros=&codigo=&plan=&listaGpsXY=&6578706f7274=1&nivelZoom=8&tipoCentro"
                       "&titularidade=&nome=&listaGpsNomes=&rexime=")
FILES = {"CT": "ct_kvmv-ahh4_2026-2027.csv", "VC": "vc_centros-docentes.csv", "AN": "an_da_centros_2024-2025.csv",
         "CL": "cl_directorio-de-centros-docentes.csv", "MD": "md_centros_educativos.csv",
         "NC": "nc_centros-educativos-2026-2027.csv", "PV": "pv_dirgennouniv.csv",
         "AR": "ar_ga_od_core_167.csv", "IB": "ib_directori-centres-educatius.csv", "CN": "cn_centros.csv",
         **{f"GA{p}": f"ga_centros_provincia-{p}.csv" for p in GA_PROVINCES}}
REGION_NAMES = {"CT": "Catalonia", "VC": "Comunitat Valenciana", "AN": "Andalucía", "CL": "Castilla y León",
                "MD": "Comunidad de Madrid", "NC": "Comunidad Foral de Navarra", "PV": "Euskadi", "GA": "Galicia",
                "AR": "Aragón", "IB": "Illes Balears", "CN": "Canarias"}
# Year each file describes (the school year it starts in). NC, PV, GA, IB and CN are current directories downloaded
# in the 2026/27 school year; Aragón's annual layer carries no date and is taken as current.
YEARS = {"CT": 2026, "VC": 2026, "AN": 2024, "CL": 2026, "MD": 2026, "NC": 2026, "PV": 2026, "GA": 2026,
         "AR": 2026, "IB": 2026, "CN": 2026}

META = {
    "source": "es_regions",
    "country_iso3": "ESP",
    "name": "Regional directories of non-university education centres (11 autonomous communities)",
    "publisher": ("Generalitat de Catalunya; Generalitat Valenciana; Junta de Andalucía; Junta de Castilla y León; "
                  "Comunidad de Madrid; Gobierno de Navarra; Gobierno Vasco; Xunta de Galicia; Gobierno de Aragón; "
                  "Govern de les Illes Balears; Gobierno de Canarias (education departments)"),
    "url": "https://analisi.transparenciacatalunya.cat/d/kvmv-ahh4",
    "download_urls": list(URLS.values()),
    "licence": ("Catalonia: 'See Terms of Use' (Generalitat open data terms); Comunitat Valenciana: CC BY; Andalucía: "
                "CC BY 4.0; Castilla y León: CC BY 4.0 ES; Comunidad de Madrid: CC BY 4.0; Navarra: CC BY 4.0; "
                "Euskadi: CC BY 4.0; Galicia: CC BY-SA 4.0; Aragón: CC BY 4.0; Illes Balears: CC BY; "
                "Canarias: CC BY 4.0"),
    "licence_url": None,
    "reference_year": 2026,
    "coverage": ("Catalonia, Comunitat Valenciana, Andalucía, Castilla y León, Comunidad de Madrid, Comunidad Foral de "
                 "Navarra, Euskadi, Galicia, Aragón, Illes Balears and Canarias"),
    "notes": ("Partial coverage of Spain: Catalonia (2026/27), Comunitat Valenciana (Nov 2026), Andalucía (2024/25), "
              "Castilla y León (2026), Comunidad de Madrid (May 2026), Navarra (2026/27), Euskadi (Nov 2026), Galicia "
              "(Dec 2026), Aragón (undated annual layer), Illes Balears (Nov 2026) and Canarias (Nov 2026). Missing: "
              "Cantabria (excluded: non-commercial licence); Extremadura (no single file has both coordinates and "
              "public/private status); Principado de Asturias (the open file has neither coordinates nor "
              "titularity; the map service could not be reached); Castilla-La Mancha (only an HTML search engine, no "
              "file); Región de Murcia (its only directory API, mapaescolar.murciaeduca.es, did not answer); La Rioja "
              "(the IDErioja service could not be reached and dates from 2014); Ceuta and Melilla (the Ministry's "
              "national registry export has no coordinates). Centres teaching primary, ESO, bachillerato, FP básica "
              "or grado medio, or special education. Catalonia and Euskadi do not identify concertado schools, so "
              "their private schools are private_unspecified; religious ownership is marked only where the "
              "titularity field or the titular's tax ID shows it (Catalonia, Comunitat Valenciana, Madrid, Illes "
              "Balears)."),
}

# Rough boxes per region (lon_min, lon_max, lat_min, lat_max).
BBOX = {"CT": (0.1, 3.4, 40.4, 42.9), "VC": (-1.6, 0.6, 37.8, 40.85), "AN": (-7.6, -1.6, 35.9, 38.8),
        "CL": (-7.1, -1.7, 40.0, 43.3), "MD": (-4.6, -3.0, 39.85, 41.2), "NC": (-2.6, -0.7, 41.85, 43.35),
        "PV": (-3.5, -1.7, 42.4, 43.5), "GA": (-9.4, -6.7, 41.8, 43.8), "AR": (-2.2, 0.8, 39.8, 42.95),
        "IB": (1.1, 4.4, 38.6, 40.15), "CN": (-18.2, -13.3, 27.6, 29.5)}

# Catalonia study flags (column names in the Socrata CSV).
CT_PRIMARY = ["epri"]
CT_SECONDARY = ["eso", "batx", "cfpm", "ife"]
CT_OTHER_KEPT = ["ee", "estr"]   # special education; foreign curriculum
CT_ALL = ["einf1c", "einf2c", "epri", "eso", "batx", "aa01", "cfpm", "ppas", "aa03", "cfps", "ee", "ife", "pfi",
          "pa01", "cfam", "pa02", "cfas", "esdi", "escm", "escs", "adr", "crbc", "idi", "dane", "danp", "dans", "muse",
          "musp", "muss", "tegm", "tegs", "estr", "adults"]

# Andalucía stage flags ('S'/'N') of the kept stages: (stage, level, public, concertado, no concertado).
AN_STAGES = [("pri", "primary", "pub_pri", "priv_c_pri", "priv_noc_pri"),
             ("eso", "secondary", "pub_eso", "priv_c_eso", "priv_noc_eso"),
             ("bach", "secondary", "pub_bach_ord", "priv_c_bach_ord", "priv_noc_bach_ord"),
             ("fpb", "secondary", "pub_fpbasica", "priv_c_fpbas", "priv_noc_fpbas"),
             ("fpgm", "secondary", "pub_fpgm_ord", "priv_c_fpgm_ord", "priv_noc_fpgm_ord"),
             ("ee", None, "pub_ee", "priv_c_ee", "priv_noc_ee")]

# Kept generic centre types -> level, for the regions that give only the type. Any other type is out of scope.
TYPES = {
    "VC": {
        "COLEGIO DE EDUCACIÓN INFANTIL Y PRIMARIA": "primary",
        "COLEGIO DE EDUCACIÓN PRIMARIA": "primary",
        "COLEGIO RURAL AGRUPADO": "primary",
        "CENTRO PRIVADO DE EDUCACIÓN INFANTIL Y PRIMARIA": "primary",
        "CENTRO PRIVADO DE EDUCACIÓN PRIMARIA": "primary",
        "INSTITUTO DE EDUCACIÓN SECUNDARIA": "secondary",
        "CENTRO PRIVADO DE EDUCACIÓN SECUNDARIA": "secondary",
        "CENTRO PRIVADO DE EDUCACIÓN INFANTIL Y SECUNDARIA": "secondary",
        "CENTRO PRIVADO DE BACHILLERATO": "secondary",
        "CENTRO PRIVADO DE FORMACIÓN PROFESIONAL": "secondary",
        "CENTRO INTEGRADO PÚBLICO DE FORMACIÓN PROFESIONAL": "secondary",
        "ESCUELA DE CAPACITACIÓN AGRARIA": "secondary",
        "ESCUELA DE VITICULTURA Y ENOLOGÍA": "secondary",
        "CENTRO PRIVADO DE EDUCACIÓN INFANTIL, PRIMARIA Y SECUNDARIA": "multiple",
        "CENTRO PRIVADO DE EDUCACIÓN PRIMARIA Y SECUNDARIA": "multiple",
        "CENTRO PÚBLICO INTEGRADO": "multiple",
        "ESCUELA EUROPEA": "multiple",
        "CENTRO DE EDUCACIÓN ESPECIAL": "unknown",
        "CENTRO PRIVADO DE EDUCACIÓN ESPECIAL": "unknown",
        "CENTRO DOCENTE PRIVADO EXTRANJERO": "unknown",
        "CENTRO INTEGRADO DE MÚSICA Y ENSEÑANZAS DE RÉGIMEN GENERAL": "unknown",
    },
    "CL": {
        "COLEGIO DE EDUCACION INFANTIL Y PRIMARIA": "primary",
        "COLEGIO DE EDUCACION PRIMARIA": "primary",
        "CENTRO PRIVADO DE EDUCACION INFANTIL Y PRIMARIA": "primary",
        "CENTRO PRIVADO DE EDUCACION PRIMARIA": "primary",
        "INSTITUTO DE EDUCACION SECUNDARIA": "secondary",
        "INSTITUTO DE EDUCACION SECUNDARIA OBLIGATORIA": "secondary",
        "CENTRO PRIVADO DE EDUCACION SECUNDARIA": "secondary",
        "CENTRO PRIVADO DE FORMACION PROFESIONAL ESPECIFICA": "secondary",
        "CENTRO PUBLICO INTEGRADO DE FORMACION PROFESIONAL": "secondary",
        "CENTRO PRIVADO INTEGRADO DE FORMACION PROFESIONAL": "secondary",
        "CENTRO PRIVADO DE EDUCACION INFANTIL PRIMARIA Y SECUNDARIA": "multiple",
        "CENTRO PRIVADO DE EDUCACION PRIMARIA Y SECUNDARIA": "multiple",
        "CENTRO DE EDUCACIÓN OBLIGATORIA": "multiple",
        "COLEGIO DE EDUCACION ESPECIAL": "unknown",
        "CENTRO PRIVADO DE EDUCACION ESPECIAL": "unknown",
        "CENTRO PRIVADO DOCENTE EXTRANJERO EN ESPAÑA": "unknown",
    },
    "MD": {
        "COLEGIO DE EDUCACIÓN INFANTIL Y PRIMARIA": "primary",
        "COLEGIO DE EDUCACIÓN PRIMARIA": "primary",
        "CENTRO PRIVADO DE EDUCACIÓN INFANTIL Y PRIMARIA": "primary",
        "CENTRO PRIVADO DE EDUCACIÓN PRIMARIA": "primary",
        "INSTITUTO DE EDUCACIÓN SECUNDARIA": "secondary",
        "CENTRO PRIVADO DE EDUCACIÓN SECUNDARIA": "secondary",
        "CENTRO PRIVADO DE INFANTIL Y SECUNDARIA": "secondary",
        "CENTRO PRIVADO DE FORMACIÓN PROFESIONAL ESPECÍFICA": "secondary",
        "CENTRO PÚBLICO DE FORMACIÓN PROFESIONAL ESPECÍFICA": "secondary",
        "CENTRO PÚBLICO INTEGRADO DE FORMACIÓN PROFESIONAL": "secondary",
        "CENTRO REGIONAL DE ENSEÑANZAS INTEGRADAS": "secondary",
        "CENTRO INTEGRADO DE ENSEÑANZAS ARTÍSTICAS  PROFESIONALES DE MÚSICA Y EDUCACIÓN SECUNDARIA": "secondary",
        "COLEGIO DE EDUCACIÓN INFANTIL, PRIMARIA Y SECUNDARIA": "multiple",
        "CENTRO PRIVADO DE EDUCACIÓN INFANTIL, PRIMARIA Y SECUNDARIA": "multiple",
        "CENTRO PRIVADO DE EDUCACIÓN PRIMARIA Y SECUNDARIA": "multiple",
        ("CENTRO INTEGRADO DE ENSEÑANZAS ARTÍSTICAS ELEMENTALES Y PROFESIONALES DE MÚSICA, EDUCACIÓN PRIMARIA Y "
         "SECUNDARIA"): "multiple",
        "COLEGIO DE EDUCACIÓN ESPECIAL": "unknown",
        "CENTRO PRIVADO DE EDUCACIÓN ESPECIAL": "unknown",
        "CENTRO EDUCATIVO-TERAPÉUTICO": "unknown",
        "CENTRO DOCENTE EXTRANJERO EN ESPAÑA": "unknown",
    },
    # Euskadi gives the acronym of the generic denomination (DGENRC), spelled out in the Department of Education's
    # list of acronyms; CPIFP and IFP are not in that list (private integrated FP centre; public FP institute).
    "PV": {
        "CEIP": "primary",       # Colegio de Educación Infantil y Primaria
        "CPEIP": "primary",      # Centro Privado de Educación Infantil y Primaria
        "CPEP": "primary",       # Centro Privado de Educación Primaria
        "IES": "secondary",      # Instituto de Educación Secundaria
        "CPES": "secondary",     # Centro Privado de Educación Secundaria
        "CIFP": "secondary",     # Centro Integrado de Formación Profesional
        "CPIFP": "secondary",    # Centro Privado Integrado de Formación Profesional
        "IFP": "secondary",      # Instituto de Formación Profesional
        "IMFPB": "secondary",    # Instituto Municipal de Formación Profesional Básica
        "CPFPB": "secondary",    # Centro Privado de Formación Profesional Básica
        "CPI": "multiple",       # Centro Público Integral
        "CPEIPS": "multiple",    # Centro Privado de Ed. Infantil, Primaria y Secundaria
        "CPEPS": "multiple",     # Centro Privado de Educación Primaria y Secundaria
        "CEE": "unknown",        # Colegio de Educación Especial
        "CPEE": "unknown",       # Centro Privado de Educación Especial
        "CPE": "unknown",        # Centro Privado Extranjero
    },
    # Galicia gives an acronym. CPR (centro privado) is the generic type of every private régimen-general centre, so
    # its level is unknown and it is kept whole (it may include a few infant-only or adult-only private centres).
    # The public FP-only centres (agroforestry, nautical-fishing and aquaculture schools) are kept like VC's.
    "GA": {
        "CEIP": "primary", "CEP": "primary", "CRA": "primary",
        "IES": "secondary", "CIFP": "secondary",
        "EFAG": "secondary",       # Escola Familiar Agraria (FP)
        "CFEA": "secondary",       # Centro de Formación e Experimentación Agroforestal (FP)
        "ESCO": "secondary",       # Escola Oficial Náutico-Pesqueira (FP)
        "INSTITUTO": "secondary",  # Instituto Marítimo Pesqueiro do Atlántico (FP)
        "IGAFA": "secondary",      # Instituto Galego de Formación en Acuicultura (FP)
        "CPI": "multiple",
        "CEE": "unknown", "CEEPR": "unknown", "CPREX": "unknown", "CPR": "unknown",
    },
    # Aragón: 'Centro Privado con varias Enseñanzas de Régimen General' does not say which stages, so level unknown.
    "AR": {
        "Colegio Público": "primary",
        "Colegio de Educación Infantil y Primaria": "primary",
        "Infantil y Primaria": "primary",
        "Centro Privado de Educación Primaria": "primary",
        "Instituto de Educación Secundaria (IES)": "secondary",
        "Instituto de Educación Secundaria": "secondary",
        "Sección de Instituto de Educación Secundaria": "secondary",
        "Instituto de Formación Profesional": "secondary",
        "Centro Público Integrado de Formación Profesional": "secondary",
        "Centro Privado de Educación Secundaria": "secondary",
        "Centro Privado de Formación Profesional Específica": "secondary",
        "Centro Público Integrado": "multiple",
        "Centro Integrado (Varias enseñanzas de Régimen General)": "multiple",
        "Centro Privado con varias Enseñanzas de Régimen General": "unknown",
        "Colegio Público de Educación Especial": "unknown",
        "Centro Privado de Educación  Especial": "unknown",
        "Centro Docente Privado Extranjero en España": "unknown",
    },
    # Canarias: acronym (DesEtapaCentro).
    "CN": {
        "CEIP": "primary", "CEP": "primary", "CPEIP": "primary",
        "IES": "secondary", "CIFP": "secondary", "CIPFP": "secondary", "CPES": "secondary", "CPEIS": "secondary",
        "CPFP": "secondary", "CPFPED": "secondary", "IFPA": "secondary", "IFPMP": "secondary",
        "CEO": "multiple",         # Centro de Educación Obligatoria (infantil to ESO)
        "CPEIPS": "multiple",
        "CEE": "unknown", "CPEE": "unknown",
        "CPDEM": "unknown", "CPDEP": "unknown",   # foreign private centres (mixed, pure)
    },
}

# Illes Balears stage list (nomEtapa, comma-separated): kept stages by level. Adult-education centres and the
# municipal infant schools are out of scope whatever stages they list. The private/public flag is esPublic; concierto
# shows only in the type of a private centre, so the type is part of a private centre's raw value.
IB_STAGES = {"primary": ["Educació primària"],
             "secondary": ["Educació secundària obligatòria", "Batxillerat", "Formació professional de grau bàsic",
                           "Grau mitjà", "Programes de qualificació professional inicial"],
             "special": ["Educació especial: Educació bàsica", "Educació especial: transició a la vida adulta",
                         "Educació especial: Educació infantil"]}
IB_OUT_TYPES = ["Centre d'educació de persones adultes", "Centre privat d'educació de persones adultes",
                "Escola infantil (entitats locals)"]

# Navarra stage flags ('Sí'/'No'), by level. 'Formación Profesional - Especial' is not a kept stage: it marks the
# FP specialisation courses (it is set for higher-only FP and art schools). Every other study flag is listed in the
# drop detail. Private sports schools ('C. Pri. ED ...', enseñanzas deportivas) are flagged as FP grado medio and
# are dropped by that name prefix.
NC_STAGES = {"primary": ["Infantil 2º ciclo y Primaria (4-12 años)"],
             "secondary": ["Educación Secundaria Obligatoria", "Bachillerato", "Formación Profesional - Básica",
                           "Formación Profesional - Grado Medio"],
             "special": ["Educación Especial"]}
NC_OTHER = ["Primer Ciclo de Educación Infantil (0-3 años)", "Formación Profesional - Grado Superior",
            "Formación Profesional - Especial", "Formación Personas Adultas", "Idiomas", "Música", "Danza",
            "Escuela de Arte", "Enseñanzas Superiores de Diseño", "Euskera", "Pruebas de acceso"]


def fetch(refresh: bool) -> None:
    for r in URLS:
        common.fetch(URLS[r], raw_dir(META) / FILES[r], refresh=refresh,
                     note=f"{REGION_NAMES[r[:2]]} directory of education centres")


def utm30_to_lonlat(e: float, n: float) -> tuple[float, float]:
    """ETRS89 / UTM zone 30N (EPSG:25830) -> (lon, lat) in degrees."""
    return utm_to_lonlat(e, n, 30)


def utm_to_lonlat(e: float, n: float, zone: int) -> tuple[float, float]:
    """UTM north zone on GRS80 (ETRS89 EPSG:258zz; REGCAN95 zone 28N, EPSG:4083) -> (lon, lat), Krüger series."""
    a, f, k0 = 6378137.0, 1 / 298.257222101, 0.9996
    nn = f / (2 - f)
    big_a = a / (1 + nn) * (1 + nn ** 2 / 4 + nn ** 4 / 64)
    beta = [nn / 2 - 2 * nn ** 2 / 3 + 37 * nn ** 3 / 96, nn ** 2 / 48 + nn ** 3 / 15, 17 * nn ** 3 / 480]
    delta = [2 * nn - 2 * nn ** 2 / 3 - 2 * nn ** 3, 7 * nn ** 2 / 3 - 8 * nn ** 3 / 5, 56 * nn ** 3 / 15]
    xi, eta = n / (k0 * big_a), (e - 500000.0) / (k0 * big_a)
    xi1 = xi - sum(b * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, b in enumerate(beta, 1))
    eta1 = eta - sum(b * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, b in enumerate(beta, 1))
    chi = math.asin(math.sin(xi1) / math.cosh(eta1))
    lat = chi + sum(d * math.sin(2 * j * chi) for j, d in enumerate(delta, 1))
    lon = math.radians(6.0 * zone - 183.0) + math.atan2(math.sinh(eta1), math.cos(xi1))
    return math.degrees(lon), math.degrees(lat)


def _csv(region: str, **opts) -> str:
    extra = "".join(f", {k}={v}" for k, v in opts.items())
    return f"read_csv('{raw_dir(META) / FILES[region]}', header=true, all_varchar=true{extra})"


def _log_scope(con, log: DropLog, table: str) -> None:
    """Log rows of table (sid, kind, detail) that are not kept, in source_id order."""
    src = META["source"]
    for sid, kind, detail in con.execute(f"SELECT sid, kind, detail FROM {table} WHERE kind <> 'keep' "
                                         "ORDER BY sid").fetchall():
        log.add(src, sid, "register_inactive" if kind == "inactive" else "register_out_of_scope", detail)


def _types_table(con) -> None:
    con.execute("CREATE OR REPLACE TABLE types (region VARCHAR, type VARCHAR, level VARCHAR)")
    con.executemany("INSERT INTO types VALUES (?, ?, ?)",
                    [(r, t, lv) for r, d in sorted(TYPES.items()) for t, lv in sorted(d.items())])


def _catalonia(con, log: DropLog) -> None:
    con.execute(f"CREATE OR REPLACE TABLE ct_raw AS SELECT * FROM {_csv('CT')}")
    cols = {r[0] for r in con.execute("DESCRIBE ct_raw").fetchall()}
    need = {"curs", "codi_centre", "denominaci_completa", "nom_naturalesa", "nom_titularitat", "coordenades_geo_x",
            "coordenades_geo_y", *CT_ALL}
    assert need <= cols, f"es_regions CT: missing columns {sorted(need - cols)}"
    curs = con.execute("SELECT DISTINCT curs FROM ct_raw").fetchall()
    assert curs == [(CT_CURS,)], f"es_regions CT: expected only {CT_CURS}, found {curs}"
    has = lambda cs: " OR ".join(f"{c} IS NOT NULL" for c in cs)  # noqa: E731
    codes = "concat_ws('+', " + ", ".join(f"{c}" for c in CT_ALL) + ")"
    con.execute(f"""CREATE OR REPLACE TABLE ct AS SELECT 'CT:' || trim(codi_centre) AS sid,
            trim(denominaci_completa) AS name,
            'CT|' || trim(nom_naturalesa) || '|' || trim(nom_titularitat) AS raw,
            CASE WHEN ({has(CT_PRIMARY)}) AND ({has(CT_SECONDARY)}) THEN 'multiple'
                 WHEN {has(CT_PRIMARY)} THEN 'primary' WHEN {has(CT_SECONDARY)} THEN 'secondary'
                 ELSE 'unknown' END AS level,
            CASE WHEN {has(CT_PRIMARY + CT_SECONDARY + CT_OTHER_KEPT)} THEN 'keep' ELSE 'out' END AS kind,
            coalesce(nullif({codes}, ''), 'no studies listed') AS detail,
            try_cast(coordenades_geo_y AS DOUBLE) AS lat, try_cast(coordenades_geo_x AS DOUBLE) AS lon
        FROM ct_raw""")
    _log_scope(con, log, "ct")


def _valencia(con, log: DropLog) -> None:
    con.execute(f"""CREATE OR REPLACE TABLE vc AS SELECT 'VC:' || trim(r.codigo) AS sid, trim(r.denominacion) AS name,
            'VC|' || trim(r.regimen) || CASE WHEN upper(trim(r.cif)) LIKE 'R%' THEN '|CIF R' ELSE '' END AS raw,
            coalesce(t.level, 'unknown') AS level, CASE WHEN t.type IS NULL THEN 'out' ELSE 'keep' END AS kind,
            trim(r.denominacion_generica_es) AS detail,
            try_cast(r.latitud AS DOUBLE) AS lat, try_cast(r.longitud AS DOUBLE) AS lon
        FROM {_csv('VC', delim="';'")} r
        LEFT JOIN types t ON t.region = 'VC' AND t.type = trim(r.denominacion_generica_es)""")
    _log_scope(con, log, "vc")


def _castilla_leon(con, log: DropLog) -> None:
    con.execute(f"""CREATE OR REPLACE TABLE cl AS SELECT 'CL:' || trim(r.codigo) AS sid,
            trim(r.denominacion_generica_breve) || ' ' || trim(r.denominacion_especifica) AS name,
            'CL|' || trim(r.naturaleza) || '|concierto=' || trim(r.concierto) AS raw,
            coalesce(t.level, 'unknown') AS level,
            CASE WHEN trim(r.situacion) IS DISTINCT FROM 'ALTA' THEN 'inactive'
                 WHEN t.type IS NULL THEN 'out' ELSE 'keep' END AS kind,
            CASE WHEN trim(r.situacion) IS DISTINCT FROM 'ALTA' THEN 'situacion=' || coalesce(r.situacion, 'NULL')
                 ELSE trim(r.denominacion_generica) END AS detail,
            try_cast(r.coord_latitud AS DOUBLE) AS lat, try_cast(r.coord_longitud AS DOUBLE) AS lon
        FROM {_csv('CL', delim="';'")} r
        LEFT JOIN types t ON t.region = 'CL' AND t.type = trim(r.denominacion_generica)""")
    _log_scope(con, log, "cl")


def _utm_functions(con) -> None:
    """SQL functions utm30_lon/lat (easting, northing) -> degrees."""
    for z in (30,):
        con.create_function(f"utm{z}_lon", functools.partial(lambda z, e, n: utm_to_lonlat(e, n, z)[0], z),
                            [DOUBLE, DOUBLE], DOUBLE)
        con.create_function(f"utm{z}_lat", functools.partial(lambda z, e, n: utm_to_lonlat(e, n, z)[1], z),
                            [DOUBLE, DOUBLE], DOUBLE)


def _navarra(con, log: DropLog) -> None:
    con.execute(f"CREATE OR REPLACE TABLE nc_raw AS SELECT * FROM {_csv('NC')}")
    cols = {r[0] for r in con.execute("DESCRIBE nc_raw").fetchall()}
    flags = [c for cs in NC_STAGES.values() for c in cs] + NC_OTHER
    need = {"Código", "Naturaleza", "Nombre corto", "Coordenada X (SITNA)", "Coordenada Y (SITNA)", *flags}
    assert need <= cols, f"es_regions NC: missing columns {sorted(need - cols)}"
    q = lambda c: '"' + c + '"'  # noqa: E731
    has = lambda cs: "(" + " OR ".join(f"trim({q(c)}) = 'Sí'" for c in cs) + ")"  # noqa: E731
    prim, sec, ee = has(NC_STAGES["primary"]), has(NC_STAGES["secondary"]), has(NC_STAGES["special"])
    sports = "\"Nombre corto\" LIKE 'C. Pri. ED %'"
    studies = "concat_ws('+', " + ", ".join(f"CASE WHEN trim({q(c)}) = 'Sí' THEN '{c}' END" for c in flags) + ")"
    con.execute(f"""CREATE OR REPLACE TABLE nc AS SELECT 'NC:' || trim("Código") AS sid,
            trim("Nombre corto") AS name, 'NC|' || trim(Naturaleza) AS raw,
            CASE WHEN {prim} AND {sec} THEN 'multiple' WHEN {prim} THEN 'primary' WHEN {sec} THEN 'secondary'
                 ELSE 'unknown' END AS level,
            CASE WHEN ({prim} OR {sec} OR {ee}) AND NOT ({sports}) THEN 'keep' ELSE 'out' END AS kind,
            CASE WHEN {sports} THEN 'private sports school (enseñanzas deportivas): ' ELSE '' END
                || coalesce(nullif({studies}, ''), 'no studies listed') AS detail,
            utm30_lat(try_cast("Coordenada X (SITNA)" AS DOUBLE), try_cast("Coordenada Y (SITNA)" AS DOUBLE)) AS lat,
            utm30_lon(try_cast("Coordenada X (SITNA)" AS DOUBLE), try_cast("Coordenada Y (SITNA)" AS DOUBLE)) AS lon
        FROM nc_raw""")
    _log_scope(con, log, "nc")


def _euskadi(con, log: DropLog) -> None:
    con.execute(f"""CREATE OR REPLACE TABLE pv0 AS SELECT r.*, try_cast(r.COOR_X AS DOUBLE) AS ux,
            try_cast(r.COOR_Y AS DOUBLE) AS uy FROM {_csv('PV', delim="';'", encoding="'latin-1'")} r""")
    con.execute("""CREATE OR REPLACE TABLE pv AS SELECT 'PV:' || trim(r.CCEN) AS sid,
            trim(trim(r.DGENRC) || ' ' || trim(r.NOM)) AS name,
            'PV|' || trim(r.DTITUC) || '|DEPE=' || trim(r.DEPE) AS raw,
            coalesce(t.level, 'unknown') AS level, CASE WHEN t.type IS NULL THEN 'out' ELSE 'keep' END AS kind,
            coalesce(nullif(trim(r.DGENRC), ''), 'no type') || ' ' || trim(r.NOM) AS detail,
            CASE WHEN r.ux > 0 AND r.uy > 0 THEN utm30_lat(r.ux, r.uy) END AS lat,
            CASE WHEN r.ux > 0 AND r.uy > 0 THEN utm30_lon(r.ux, r.uy) END AS lon
        FROM pv0 r LEFT JOIN types t ON t.region = 'PV' AND t.type = trim(r.DGENRC)""")
    _log_scope(con, log, "pv")


def _galicia(con, log: DropLog) -> None:
    files = ", ".join(f"'{raw_dir(META) / FILES['GA' + p]}'" for p in GA_PROVINCES)
    con.execute(f"""CREATE OR REPLACE TABLE ga0 AS SELECT r.*, try_cast(r.COORDENADA_X AS DOUBLE) AS cx,
            try_cast(r.COORDENADA_Y AS DOUBLE) AS cy
        FROM read_csv([{files}], header=true, all_varchar=true, delim=',') r""")
    # The columns are labelled X and Y but hold latitude and longitude, in either order: latitude is the one inside
    # Galicia's latitude band. Rows where neither is (placeholders 0/0 and -13.49/0) get no point.
    con.execute("""CREATE OR REPLACE TABLE ga AS SELECT 'GA:' || trim(r."Código") AS sid, trim(r.Nome) AS name,
            'GA|' || trim(r.TITULARIDADE) || '|concertado=' || trim(r.ENSINO_CONCERTADO) AS raw,
            coalesce(t.level, 'unknown') AS level, CASE WHEN t.type IS NULL THEN 'out' ELSE 'keep' END AS kind,
            trim(r."Tipo de centro") || ' ' || trim(r.Nome) AS detail,
            CASE WHEN r.cx BETWEEN 41.5 AND 44 THEN r.cx WHEN r.cy BETWEEN 41.5 AND 44 THEN r.cy END AS lat,
            CASE WHEN r.cx BETWEEN 41.5 AND 44 THEN r.cy WHEN r.cy BETWEEN 41.5 AND 44 THEN r.cx END AS lon
        FROM ga0 r LEFT JOIN types t ON t.region = 'GA' AND t.type = trim(r."Tipo de centro")""")
    _log_scope(con, log, "ga")


def _aragon(con, log: DropLog) -> None:
    # xcen/ycen are ETRS89 UTM 30N (srs 25830, or blank or 0 with values in the same range; the one row labelled
    # 23030 has the publisher's own lon/lat computed as ETRS89 too). The file's longitud/latitud are not used: they
    # equal this conversion except for one school that carries another centre's point.
    con.execute(f"""CREATE OR REPLACE TABLE ar AS SELECT 'AR:' || trim(r.idcentrorc) AS sid,
            trim(r.nombre_cen) AS name, 'AR|' || trim(r.naturaleza) AS raw,
            coalesce(t.level, 'unknown') AS level, CASE WHEN t.type IS NULL THEN 'out' ELSE 'keep' END AS kind,
            trim(r.tipo_centr) AS detail,
            utm30_lat(try_cast(r.xcen AS DOUBLE), try_cast(r.ycen AS DOUBLE)) AS lat,
            utm30_lon(try_cast(r.xcen AS DOUBLE), try_cast(r.ycen AS DOUBLE)) AS lon
        FROM {_csv('AR', delim="','")} r
        LEFT JOIN types t ON t.region = 'AR' AND t.type = trim(r.tipo_centr)""")
    _log_scope(con, log, "ar")


def _balears(con, log: DropLog) -> None:
    # strict_mode=false: DuckDB's sniffer rejects this CKAN dump although every row has the 19 columns (checked
    # against Python's csv reader: identical values).
    con.execute(f"""CREATE OR REPLACE TABLE ib0 AS SELECT r.*,
            list_transform(string_split(coalesce(r.nomEtapa, ''), ','), x -> trim(x)) AS stages
        FROM {_csv('IB', delim="','", quote="'\"'", escape="'\"'", strict_mode='false')} r""")
    has = lambda cs: "list_has_any(stages, [" + ", ".join("'" + c.replace("'", "''") + "'" for c in cs) + "])"  # noqa: E731
    prim, sec, ee = has(IB_STAGES["primary"]), has(IB_STAGES["secondary"]), has(IB_STAGES["special"])
    out_types = ", ".join("'" + t.replace("'", "''") + "'" for t in IB_OUT_TYPES)
    con.execute(f"""CREATE OR REPLACE TABLE ib AS SELECT 'IB:' || trim(codiOficial) AS sid, trim(nom) AS name,
            'IB|esPublic=' || trim(esPublic) || CASE WHEN trim(esPublic) = 'True' THEN ''
                ELSE '|' || trim(tipusCentreNomCa) END
                || CASE WHEN upper(trim(cif)) LIKE 'R%' THEN '|CIF R' ELSE '' END AS raw,
            CASE WHEN {prim} AND {sec} THEN 'multiple' WHEN {prim} THEN 'primary' WHEN {sec} THEN 'secondary'
                 ELSE 'unknown' END AS level,
            CASE WHEN ({prim} OR {sec} OR {ee}) AND trim(tipusCentreNomCa) NOT IN ({out_types}) THEN 'keep'
                 ELSE 'out' END AS kind,
            trim(tipusCentreNomCa) || ': ' || coalesce(nullif(trim(nomEtapa), ''), 'no stages listed') AS detail,
            try_cast(latitud AS DOUBLE) AS lat, try_cast(longitud AS DOUBLE) AS lon
        FROM ib0""")
    _log_scope(con, log, "ib")


def _canarias(con, log: DropLog) -> None:
    # Longitud/Latitud are WGS84 degrees (not REGCAN95 UTM), so no conversion is needed.
    con.execute(f"""CREATE OR REPLACE TABLE cn AS SELECT 'CN:' || trim(r.Codigo) AS sid, trim(r.Denominacion) AS name,
            'CN|' || trim(r.Naturaleza) || '|' || trim(r.Concierto) AS raw,
            coalesce(t.level, 'unknown') AS level, CASE WHEN t.type IS NULL THEN 'out' ELSE 'keep' END AS kind,
            trim(r.DescripcionEtapaCentro) AS detail,
            try_cast(r.Latitud AS DOUBLE) AS lat, try_cast(r.Longitud AS DOUBLE) AS lon
        FROM {_csv('CN', delim="','")} r
        LEFT JOIN types t ON t.region = 'CN' AND t.type = trim(r.DesEtapaCentro)""")
    _log_scope(con, log, "cn")


def _madrid(con, log: DropLog) -> None:
    con.execute(f"""CREATE OR REPLACE TABLE md0 AS SELECT r.*, try_cast(r.UTM_X AS DOUBLE) AS ux,
            try_cast(r.UTM_Y AS DOUBLE) AS uy FROM {_csv('MD', delim="';'", encoding="'utf-8'")} r""")
    con.execute("""CREATE OR REPLACE TABLE md AS SELECT 'MD:' || trim(r.CODIGO) AS sid,
            trim(r.TIPO_ABRV) || ' ' || trim(r.CENTRO) AS name,
            'MD|' || trim(r.TITULARIDAD) || CASE WHEN upper(trim(r.NIF_TITULAR)) LIKE 'R%' THEN '|NIF R' ELSE '' END
                AS raw,
            coalesce(t.level, 'unknown') AS level,
            CASE WHEN trim(r."SITUACIÓN") IS DISTINCT FROM 'ALTA' THEN 'inactive'
                 WHEN t.type IS NULL THEN 'out' ELSE 'keep' END AS kind,
            CASE WHEN trim(r."SITUACIÓN") IS DISTINCT FROM 'ALTA' THEN 'SITUACIÓN=' || coalesce(r."SITUACIÓN", 'NULL')
                 ELSE trim(r.TIPO_EXT) END AS detail,
            CASE WHEN r.ux > 0 AND r.uy > 0 THEN utm30_lat(r.ux, r.uy) END AS lat,
            CASE WHEN r.ux > 0 AND r.uy > 0 THEN utm30_lon(r.ux, r.uy) END AS lon
        FROM md0 r LEFT JOIN types t ON t.region = 'MD' AND t.type = trim(r.TIPO_EXT)""")
    _log_scope(con, log, "md")


def _andalucia(con, log: DropLog) -> None:
    con.execute(f"CREATE OR REPLACE TABLE an_raw AS SELECT * FROM {_csv('AN', delim="';'")}")
    cols = {r[0] for r in con.execute("DESCRIBE an_raw").fetchall()}
    need = {c for st in AN_STAGES for c in st[2:]} | {"curso", "codigo", "D_DENOMINA", "D_ESPECIFICA", "D_TIPO",
                                                      "N_LATITUD", "N_LONGITUD"}
    assert need <= cols, f"es_regions AN: missing columns {sorted(need - cols)}"
    assert con.execute("SELECT DISTINCT curso FROM an_raw").fetchall() == [("24",)], "es_regions AN: expected 2024/25"
    s = lambda c: f"(trim({c}) = 'S')"  # noqa: E731
    pub = " OR ".join(s(st[2]) for st in AN_STAGES)
    conc = " OR ".join(s(st[3]) for st in AN_STAGES)
    noc = " OR ".join(s(st[4]) for st in AN_STAGES)
    prim = " OR ".join(s(c) for st in AN_STAGES if st[1] == "primary" for c in st[2:])
    sec = " OR ".join(s(c) for st in AN_STAGES if st[1] == "secondary" for c in st[2:])
    con.execute(f"""CREATE OR REPLACE TABLE an AS SELECT 'AN:' || trim(codigo) AS sid,
            trim(D_DENOMINA) || ' ' || trim(D_ESPECIFICA) AS name,
            'AN|' || trim(D_TIPO) || '|' || concat_ws('+', CASE WHEN {pub} THEN 'público' END,
                CASE WHEN {conc} THEN 'concertado' END, CASE WHEN {noc} THEN 'no concertado' END) AS raw,
            CASE WHEN ({prim}) AND ({sec}) THEN 'multiple' WHEN {prim} THEN 'primary' WHEN {sec} THEN 'secondary'
                 ELSE 'unknown' END AS level,
            CASE WHEN {pub} OR {conc} OR {noc} THEN 'keep' ELSE 'out' END AS kind,
            trim(D_DENOMINA) || ' (no primaria, ESO, bachillerato, FP básica or grado medio, or special education)'
                AS detail,
            try_cast(replace(trim(N_LATITUD), ',', '.') AS DOUBLE) AS lat,
            try_cast(replace(trim(N_LONGITUD), ',', '.') AS DOUBLE) AS lon
        FROM an_raw""")
    _log_scope(con, log, "an")


def build(log: DropLog) -> dict:
    src = META["source"]
    con = duckdb.connect()
    _types_table(con)
    _utm_functions(con)
    parts = {"CT": _catalonia, "VC": _valencia, "AN": _andalucia, "CL": _castilla_leon, "MD": _madrid,
             "NC": _navarra, "PV": _euskadi, "GA": _galicia, "AR": _aragon, "IB": _balears, "CN": _canarias}
    for region, fn in parts.items():
        fn(con, log)
    union = " UNION ALL ".join(f"SELECT '{r}' AS region, {YEARS[r]} AS year, sid, name, raw, level, lat, lon "
                               f"FROM {r.lower()} WHERE kind = 'keep'" for r in parts)
    con.execute(f"CREATE OR REPLACE TABLE s AS {union}")
    n_region_in = dict(con.execute("SELECT region, count(*) FROM s GROUP BY 1 ORDER BY 1").fetchall())

    # Coordinates outside the region's rough box (missing or (0, 0) points are left to write_points).
    con.execute("CREATE OR REPLACE TABLE bbox (region VARCHAR, lon0 DOUBLE, lon1 DOUBLE, lat0 DOUBLE, lat1 DOUBLE)")
    con.executemany("INSERT INTO bbox VALUES (?, ?, ?, ?, ?)", [(r, *b) for r, b in sorted(BBOX.items())])
    outside = """s.lat IS NOT NULL AND s.lon IS NOT NULL AND NOT (abs(s.lat) < 1e-6 AND abs(s.lon) < 1e-6)
        AND NOT (s.lon BETWEEN b.lon0 AND b.lon1 AND s.lat BETWEEN b.lat0 AND b.lat1)"""
    for sid, lat, lon, region in con.execute(f"SELECT s.sid, s.lat, s.lon, s.region FROM s JOIN bbox b USING (region) "
                                             f"WHERE {outside} ORDER BY s.sid").fetchall():
        log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon} outside the {region} box")
    con.execute(f"""CREATE OR REPLACE TABLE s AS SELECT s.* FROM s JOIN bbox b USING (region)
        WHERE NOT ({outside})""")

    # Management through the crosswalk; unmapped values become unknown and are flagged once per value.
    xw = load_crosswalk(src)
    con.execute("CREATE OR REPLACE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    for value, n in con.execute("""SELECT coalesce(raw, 'NULL'), count(*) FROM s
            WHERE raw IS NULL OR raw NOT IN (SELECT value FROM xw) GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, value, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")

    con.execute(f"""CREATE OR REPLACE TABLE reg AS
        SELECT '{src}' AS source, s.sid AS source_id, '{META['country_iso3']}' AS country_iso3,
               s.lat::DOUBLE AS lat, s.lon::DOUBLE AS lon, s.level, s.raw AS mgmt_type_raw,
               coalesce(xw.mgmt_type, 'unknown') AS mgmt_type, s.year::INTEGER AS year, nullif(s.name, '') AS name,
               coalesce(xw.grp, 'unknown') AS "group", s.region
        FROM s LEFT JOIN xw ON s.raw = xw.value
        ORDER BY source_id""")
    stats = write_points(con, "reg", META, log)
    stats["n_kept_before_checks_by_region"] = n_region_in
    stats["by_region"] = dict(con.execute("SELECT split_part(source_id, ':', 1), count(*) FROM _ok "
                                          "GROUP BY 1 ORDER BY 1").fetchall())
    stats["by_level"] = dict(con.execute("SELECT level, count(*) FROM _ok GROUP BY 1 ORDER BY 2 DESC").fetchall())
    con.close()
    return stats
