"""Brazil: INEP Catálogo de Escolas, as published by Base dos Dados (table br_bd_diretorios_brasil.escola).

INEP no longer publishes school coordinates in the Censo Escolar microdata (the 2024 file, re-issued in July 2026,
and later years have none) and shows the Catálogo de Escolas only as a dashboard. Base dos Dados, a non-profit data
portal, extracted the Catálogo into a public table and offers it as a one-click download from its public Google Cloud
Storage bucket (no login): one row per school with the INEP code, name, municipality, dependência administrativa,
categoria privada, conveniada com o poder público, operating status, stages offered and latitude/longitude. The file
was last modified on 8 July 2024; its 177,701 operating schools with an offer match the 2023 Censo Escolar total
(about 178,500 basic-education schools), so it describes 2023. Base dos Dados' terms leave the rights with the
original source, and INEP states no licence for the Catálogo, so the licence is recorded as not stated.

Scope. ESCOLA PARALISADA (not operating) is dropped as inactive; schools that only offer complementary activities or
specialised educational support (atendimento educacional especializado) are not schools in the sense used here and
are dropped. Of the rest, schools offering Ensino Fundamental, Ensino Médio or Educação Profissional are kept; those
offering only Educação Infantil (pre-primary) or only Educação de Jovens e Adultos (adult) are dropped. Schools
exclusively for pupils with disabilities are kept when they offer one of those stages. Schools without coordinates
are dropped by write_points. Level: Ensino Fundamental only (9 years, ISCED 1-2) -> primary; Ensino Médio and/or
Educação Profissional only -> secondary; both -> multiple.

Classification (pipeline/crosswalks/br_inep.csv, value "<dependência>|<categoria privada>|conveniada=<Sim/Não>"):
Federal, Estadual and Municipal -> public. Privada -> private_unspecified, group from the private category
(Confessional -> religious; Comunitária and Filantrópica -> community; Particular and Não Informado -> private).
Private schools with an agreement with a public authority (conveniada = Sim, mostly philanthropic schools) stay
private_unspecified: the agreement says nothing about the share of public funding.
"""
from __future__ import annotations

import csv
import gzip

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = ("https://storage.googleapis.com/basedosdados-public/one-click-download/br_bd_diretorios_brasil/escola/"
       "escola.csv.gz")
FILE = "br_bd_diretorios_brasil_escola.csv.gz"
BBOX = (-74.1, -28.6, -33.8, 5.4)   # Brazil incl. Fernando de Noronha (lon_min, lon_max, lat_min, lat_max)

META = {
    "source": "br_inep",
    "country_iso3": "BRA",
    "name": "Catálogo de Escolas (INEP), Base dos Dados table br_bd_diretorios_brasil.escola",
    "publisher": "Instituto Nacional de Estudos e Pesquisas Educacionais Anísio Teixeira (INEP); copy by Base dos Dados",
    "url": "https://basedosdados.org/dataset/33b49786-fb5f-496f-bb7c-9811c985af8e",
    "download_urls": [URL],
    "licence": "Not stated (INEP Catálogo de Escolas; Base dos Dados terms leave rights with the source)",
    "licence_url": "https://basedosdados.org/terms",
    "reference_year": 2023,
    "coverage": "the 81% of schools that have coordinates (the rest give types to existing schools)",
    "notes": ("Third-party copy: Base dos Dados' extract of INEP's Catálogo de Escolas (file of 8 July 2024, Censo "
              "Escolar 2023), because INEP publishes school coordinates only in a dashboard. Operating schools "
              "offering Ensino Fundamental, Ensino Médio or Educação Profissional; about a quarter of all schools "
              "have no coordinates and are dropped. Private schools are private_unspecified, including those with "
              "a public agreement (conveniada)."),
}

OUT_RESTRICTION = {"ESCOLA EXCLUSIVA DE ATIVIDADE COMPLEMENTAR": "only complementary activities",
                   "ESCOLA EXCLUSIVA DE ATENDIMENTO EDUCACIONAL ESPECIALIZADO": "only specialised educational support (AEE)"}
FIELDS = ["id_escola", "nome", "id_municipio", "restricao_atendimento", "dependencia_administrativa",
          "categoria_privada", "conveniada_poder_publico", "etapas_modalidades_oferecidas", "latitude", "longitude"]


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh,
                 note="Base dos Dados br_bd_diretorios_brasil.escola (INEP Catálogo de Escolas), one-click download")


def _num(s: str):
    try:
        return float(s) if s.strip() else None
    except ValueError:
        return None


def build(log: DropLog) -> dict:
    src = META["source"]
    with gzip.open(raw_dir(META) / FILE, "rt", encoding="utf-8", newline="") as f:
        rd = csv.DictReader(f)
        assert not [c for c in FIELDS if c not in rd.fieldnames], f"{src}: missing columns"
        recs = sorted(rd, key=lambda r: r["id_escola"])
    assert len({r["id_escola"] for r in recs}) == len(recs), f"{src}: id_escola is not unique"
    lon0, lon1, lat0, lat1 = BBOX
    out = []
    for r in recs:
        sid, restr = r["id_escola"], r["restricao_atendimento"].strip()
        stages = {s.strip() for s in r["etapas_modalidades_oferecidas"].split(",") if s.strip()}
        if restr == "ESCOLA PARALISADA":
            log.add(src, sid, "register_inactive", restr)
            continue
        if restr in OUT_RESTRICTION:
            log.add(src, sid, "register_out_of_scope", OUT_RESTRICTION[restr])
            continue
        ef, em = "Ensino Fundamental" in stages, bool(stages & {"Ensino Médio", "Educação Profissional"})
        if not (ef or em):
            log.add(src, sid, "register_out_of_scope", f"stages offered: {', '.join(sorted(stages)) or '(none)'}")
            continue
        level = "multiple" if ef and em else "primary" if ef else "secondary"
        lat, lon = _num(r["latitude"]), _num(r["longitude"])
        if lat is not None and lon is not None and not (abs(lat) < 1e-6 and abs(lon) < 1e-6) \
                and not (lat0 <= lat <= lat1 and lon0 <= lon <= lon1):
            log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
            continue
        raw = f"{r['dependencia_administrativa']}|{r['categoria_privada']}|conveniada={r['conveniada_poder_publico']}"
        out.append((sid, lat, lon, level, raw, r["nome"].strip()))

    xw = load_crosswalk(src)
    con = duckdb.connect()
    con.execute("CREATE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    con.execute("CREATE TABLE s (sid VARCHAR, lat DOUBLE, lon DOUBLE, level VARCHAR, raw VARCHAR, name VARCHAR)")
    con.executemany("INSERT INTO s VALUES (?, ?, ?, ?, ?, ?)", out)
    for value, n in con.execute("""SELECT raw, count(*) FROM s WHERE raw NOT IN (SELECT value FROM xw)
            GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, value, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")
    con.execute(f"""CREATE TABLE reg AS
        SELECT '{src}' AS source, s.sid AS source_id, '{META['country_iso3']}' AS country_iso3, s.lat, s.lon, s.level,
               s.raw AS mgmt_type_raw, coalesce(xw.mgmt_type, 'unknown') AS mgmt_type,
               {META['reference_year']}::INTEGER AS year, s.name, coalesce(xw.grp, 'unknown') AS "group"
        FROM s LEFT JOIN xw ON s.raw = xw.value ORDER BY source_id""")
    stats = write_points(con, "reg", META, log)
    stats["n_register_rows"] = len(recs)
    stats["n_in_scope"] = len(out)
    stats["by_level"] = dict(con.execute("SELECT level, count(*) FROM _ok GROUP BY 1 ORDER BY 2 DESC").fetchall())
    con.close()
    return stats
