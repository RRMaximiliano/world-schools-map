"""Uruguay: ANEP public school centres and offer, 2026 (public schools only).

ANEP (Administración Nacional de Educación Pública) publishes on the national open-data catalogue one centres file and
one offer file per subsystem, each with WGS84 coordinates: DGEIP (inicial y primaria), DGES (secundaria), DGETP
(técnico-profesional, UTU) and CFE (teacher training, not used: higher education). They cover public schools only;
private schools, which ANEP authorises (habilitados), have no open list with locations, so META coverage says so.

Scope. DGEIP: the offer file's tipo_educacion gives the kind of school; COMUN (common primary), ESPECIAL (special
education) and CENTRO (three numbered rural and experimental primary centres) are kept; INICIAL (jardines de
infantes, pre-primary), ARTISTICA (art schools that give complementary workshops to primary pupils), COLONIA (school
holiday colonies) and CAMPAMENTO (camps) are dropped; five centres missing from the offer file are dropped as having
no offer. DGES: every liceo is kept (each offers ciclo básico or bachillerato). DGETP: each row is a site (sede
central or anexo, cod_reparticion); sites with at least one course at educación media básica or media superior are
kept and those offering only tertiary courses, short professional training (capacitaciones, formación profesional)
or nothing are dropped.

Sites. Uruguayan schools often share a building, for example a morning school and an afternoon school with
different numbers at the same address, or a liceo and a primary school. Records with the same coordinates (to 1e-5
degrees, about a metre) are collapsed to one site, keeping the lowest source_id; the level is multiple when the
records span primary and secondary. Level: DGEIP comun -> primary, especial -> unknown; DGES and DGETP -> secondary.
"""
from __future__ import annotations

import csv
from collections import defaultdict

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

BASE = "https://catalogodatos.gub.uy/dataset/"
FILES = {
    "centros_anep-dgeip_2026.csv": "af4f0e4b-426f-431a-bd9a-08b86648cf86/resource/8add800b-48d5-474c-a53e-52406cccf698",
    "oferta_anep-dgeip_2026.csv": "af4f0e4b-426f-431a-bd9a-08b86648cf86/resource/8ae964c3-b31f-4038-a4d3-ebca8a0ea5c6",
    "centros_anep-dges_2026.csv": "4e760c44-fdd3-43cc-a684-3c60f4399e53/resource/ef027c06-3554-450a-8db8-da4a103cac01",
    "centros_anep-dgetp_2026.csv": "45584e9f-6a4a-41ab-9db0-9ab57d01dc8e/resource/f7db39f1-6961-4812-94bd-224f3c8b000d",
    "oferta_anep-dgetp_2026.csv": "45584e9f-6a4a-41ab-9db0-9ab57d01dc8e/resource/638697f2-1935-4b19-8ebc-bf40d8774ac1",
}
URLS = {f: f"{BASE}{path}/download/{f}" for f, path in FILES.items()}

META = {
    "source": "uy_anep",
    "country_iso3": "URY",
    "public_only": True,   # lists public schools only, or mostly (see DECISIONS.md)
    "name": "ANEP centros y oferta educativa 2026 (DGEIP, DGES, DGETP)",
    "publisher": "Administración Nacional de Educación Pública (ANEP), Uruguay",
    "url": "https://catalogodatos.gub.uy/organization/anep",
    "download_urls": list(URLS.values()),
    "licence": "Licencia de Datos Abiertos del Uruguay",
    "licence_url": "https://www.gub.uy/agencia-gobierno-electronico-sociedad-informacion-conocimiento/sites/agencia-gobierno-electronico-sociedad-informacion-conocimiento/files/2019-12/licencia_de_datos_abiertos_0.pdf",
    "reference_year": 2026,
    "coverage": "public schools only (ANEP)",
    "notes": ("Public primary (DGEIP), secondary (DGES) and technical (DGETP, UTU) centres with coordinates; private "
              "schools are not in the files. Kindergartens, art workshops, holiday colonies, camps and UTU sites with "
              "only tertiary or short training courses are dropped; schools sharing a building are collapsed to one "
              "site."),
}

BBOX = (-58.6, -53.0, -35.1, -30.0)   # Uruguay (lon_min, lon_max, lat_min, lat_max)
DGEIP_KEEP = {"COMUN": "primary", "ESPECIAL": "unknown", "CENTRO": "primary"}
DGEIP_OUT = {"INICIAL": "jardín de infantes (pre-primary)", "ARTISTICA": "art school (complementary workshops)",
             "COLONIA": "school holiday colony", "CAMPAMENTO": "school camp"}
DGETP_LEVELS = {"0", "2"}   # educación media básica, media superior


def fetch(refresh: bool) -> None:
    for f, url in URLS.items():
        common.fetch(url, raw_dir(META) / f, refresh=refresh, note=f"ANEP open data, {f}")


def _read(f: str) -> list[dict]:
    with open(raw_dir(META) / f, encoding="utf-8-sig", newline="") as fh:
        return [{k: (v or "").strip() for k, v in r.items()} for r in csv.DictReader(fh)]


def _num(s: str):
    try:
        return float(s)
    except ValueError:
        return None


def build(log: DropLog) -> dict:
    src = META["source"]
    recs = []   # (source_id, lat, lon, level, raw, name)

    tipo = {r["cod_centro"]: r["tipo_educacion"] for r in _read("oferta_anep-dgeip_2026.csv")}
    for r in sorted(_read("centros_anep-dgeip_2026.csv"), key=lambda r: r["cod_centro"]):
        sid, t = f"DGEIP:{r['cod_centro']}", tipo.get(r["cod_centro"])
        if t is None:
            log.add(src, sid, "register_out_of_scope", f"not in the DGEIP offer file; {r['nom_centro']}")
        elif t in DGEIP_OUT:
            log.add(src, sid, "register_out_of_scope", DGEIP_OUT[t])
        elif t in DGEIP_KEEP:
            recs.append((sid, _num(r["lat"]), _num(r["long"]), DGEIP_KEEP[t], f"DGEIP|{t}", r["nom_centro"]))
        else:
            log.add(src, sid, "register_out_of_scope", f"tipo_educacion not in scope: {t}")

    for r in sorted(_read("centros_anep-dges_2026.csv"), key=lambda r: r["ruee"]):
        recs.append((f"DGES:{r['ruee']}", _num(r["lat"]), _num(r["long"]), "secondary", "DGES", r["nom_centro"]))

    levels = defaultdict(set)
    for r in _read("oferta_anep-dgetp_2026.csv"):
        levels[r["cod_reparticion"]].add(r["cod_nivel"])
    for r in sorted(_read("centros_anep-dgetp_2026.csv"), key=lambda r: r["cod_reparticion"]):
        sid, lv = f"DGETP:{r['cod_reparticion']}", levels.get(r["cod_reparticion"], set())
        if not lv & DGETP_LEVELS:
            log.add(src, sid, "register_out_of_scope",
                    f"no educación media offer (levels {','.join(sorted(lv)) or 'none'}); {r['nom_reparticion']}")
            continue
        recs.append((sid, _num(r["lat"]), _num(r["long"]), "secondary", f"DGETP|{r['tipo_reparticion']}",
                     r["nom_reparticion"]))

    lon0, lon1, lat0, lat1 = BBOX
    kept, sites = [], defaultdict(list)
    for rec in recs:
        sid, lat, lon = rec[:3]
        if lat is not None and lon is not None and not (lat0 <= lat <= lat1 and lon0 <= lon <= lon1):
            log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
            continue
        if lat is None or lon is None:
            kept.append(rec)          # write_points logs it
            continue
        sites[(round(lat, 5), round(lon, 5))].append(rec)
    for key in sorted(sites):
        group = sorted(sites[key])
        first = group[0]
        known = {g[3] for g in group} - {"unknown"}     # special schools (unknown) add no level
        level = "multiple" if len(known) > 1 else known.pop() if known else "unknown"
        for g in group[1:]:
            log.add(src, g[0], "register_collapsed_to_site", f"same coordinates as {first[0]}")
        kept.append((first[0], first[1], first[2], level, first[4], first[5]))

    xw = load_crosswalk(src)
    con = duckdb.connect()
    for value in sorted({k[4] for k in kept} - set(xw)):
        log.add(src, value, "register_unmapped_management_value_flag", f"{sum(k[4] == value for k in kept)} schools")
    unk = {"mgmt_type": "unknown", "group": "unknown"}
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
        level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)""")
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(src, k[0], META["country_iso3"], k[1], k[2], k[3], k[4], xw.get(k[4], unk)["mgmt_type"],
                      META["reference_year"], k[5], xw.get(k[4], unk)["group"]) for k in sorted(kept)])
    stats = write_points(con, "reg", META, log)
    stats["by_level"] = dict(con.execute("SELECT level, count(*) FROM _ok GROUP BY 1 ORDER BY 2 DESC").fetchall())
    stats["by_subsystem"] = dict(con.execute("SELECT split_part(source_id, ':', 1), count(*) FROM _ok GROUP BY 1 ORDER BY 1").fetchall())
    con.close()
    return stats
