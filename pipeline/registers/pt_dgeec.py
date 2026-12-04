"""Portugal: DGEEC InfoEscolas 2025 school directories (Continental Portugal, type-only).

Downloads the ten official 2025 InfoEscolas Excel workbooks from DGEEC (Direção-Geral de Estatísticas da Educação
e Ciência, Ministério da Educação): `DadosPorEscola` and `DadosPorUO` for all five teaching cycles in Continental
Portugal (1.º Ciclo, 2.º Ciclo, 3.º Ciclo, Secundário Científico-Humanístico, Secundário Profissional).

Each `DadosPorEscola` workbook lists every active school with its unique 6–7 digit DGEEC school code (`Código
Escola DGEEC`), name (`Nome da Escola`) and municipality (`Município`). Each `DadosPorUO` workbook lists every
organisational unit (Unidade Orgânica) with its `Natureza da Unidade` (`Pública` / `Privada`): every private
school is its own organisational unit with its `Código da Escola` listed as `Privada`, while all remaining schools
in `DadosPorEscola` belong to a public agrupamento or non-grouped public school (`Pública`). Schools appearing in
multiple cycles are collapsed by `Código Escola DGEEC` with combined level (`primary`, `secondary`, or `multiple`).

Municipal boundaries: geoBoundaries gbOpen PRT ADM2 (CC0 1.0, 308 municípios). Seven spelling quirks in
geoBoundaries (`Alcanenena`, `Alijezur`, `Barriero`, `Ferriera do Alentejo`, `Povoa de Lanhosa`, `Setubul`,
`Server do Vouga`) are mapped explicitly. Coverage is Continental Portugal (Azores and Madeira publish separately).
"""
from __future__ import annotations

import json
import re
import unicodedata

import duckdb
import numpy as np
import openpyxl
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only

BASE = "https://infoescolas.medu.pt/docs/2025/"
CYCLES = [
    ("1Ciclo", "primary"),
    ("2Ciclo", "primary"),
    ("3Ciclo", "secondary"),
    ("Secundario_CH", "secondary"),
    ("Secundario_Profissional", "secondary"),
]
URL_BOUNDS = ("https://www.geoboundaries.org/data/snapshots/"
              "1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc/"
              "gbOpen/PRT/ADM2/geoBoundaries-PRT-ADM2.geojson")
FILE_BOUNDS = "geoBoundaries-PRT-ADM2.geojson"

DOWNLOAD_URLS = [
    *[f"{BASE}InfoEscolas2025_{c}_DadosPorEscola.xlsx" for c, _ in CYCLES],
    *[f"{BASE}InfoEscolas2025_{c}_DadosPorUO.xlsx" for c, _ in CYCLES],
    URL_BOUNDS,
]

META = {
    "source": "pt_dgeec",
    "kind": "type_only",
    "country_iso3": "PRT",
    "name": "InfoEscolas 2025 — Dados por Escola e por Unidade Orgânica (type-only)",
    "publisher": "DGEEC, Ministério da Educação (Portugal); boundaries: geoBoundaries (CC0 1.0)",
    "url": "https://infoescolas.medu.pt/bds.asp",
    "download_urls": DOWNLOAD_URLS,
    "licence": "Not stated (official ministry open data portal); boundaries: CC0 1.0",
    "licence_url": None,
    "reference_year": 2025,
    "coverage": "Continental Portugal (excludes Azores and Madeira)",
    "notes": ("Type-only register of all active primary, basic and secondary (general and vocational) schools in "
              "Continental Portugal from DGEEC InfoEscolas 2025, joined to geoBoundaries PRT ADM2 municipalities. "
              "Private schools are identified via DadosPorUO (Natureza da Unidade = Privada) and coded "
              "private_unspecified (includes both association-contract and fee-paying schools)."),
}

MUNI_OVERRIDE = {
    "alcanena": "alcanenena",
    "aljezur": "alijezur",
    "barreiro": "barriero",
    "ferreira do alentejo": "ferriera do alentejo",
    "povoa de lanhoso": "povoa de lanhosa",
    "setubal": "setubul",
    "sever do vouga": "server do vouga",
}


def _norm_muni(s: str) -> str:
    x = unicodedata.normalize("NFKD", (s or "").lower())
    x = "".join(c for c in x if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", x).strip()


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for cyc, _ in CYCLES:
        for suf in ("DadosPorEscola", "DadosPorUO"):
            fn = f"InfoEscolas2025_{cyc}_{suf}.xlsx"
            common.fetch(f"{BASE}{fn}", d / fn, refresh=refresh, note=f"DGEEC InfoEscolas 2025 {cyc} {suf}")
    common.fetch(URL_BOUNDS, d / FILE_BOUNDS, refresh=refresh, note="geoBoundaries gbOpen PRT ADM2 (CC0 1.0)")


def _load_bounds():
    d = raw_dir(META)
    gj = json.loads((d / FILE_BOUNDS).read_text(encoding="utf-8"))
    codes, geoms = [], []
    for f in gj["features"]:
        codes.append(_norm_muni(f["properties"]["shapeName"]))
        geoms.append(shapely.geometry.shape(f["geometry"]))
    return codes, geoms


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    bound_codes = set(_load_bounds()[0])

    # 1. Collect all private school DGEEC codes from DadosPorUO across all 5 cycles.
    priv_ids: set[str] = set()
    for cyc, _ in CYCLES:
        wb = openpyxl.load_workbook(d / f"InfoEscolas2025_{cyc}_DadosPorUO.xlsx", read_only=True)
        ws = wb["Populacao"]
        for row in list(ws.iter_rows(values_only=True))[7:]:
            code, nat = row[1], row[2]
            if code is not None and str(code).strip().isdigit() and str(nat or "").strip() == "Privada":
                priv_ids.add(str(int(code)))
        wb.close()

    # 2. Collect all individual schools from DadosPorEscola across all 5 cycles.
    by_id: dict[str, dict] = {}
    for cyc, lvl in CYCLES:
        wb = openpyxl.load_workbook(d / f"InfoEscolas2025_{cyc}_DadosPorEscola.xlsx", read_only=True)
        ws = wb["Populacao"]
        for row in list(ws.iter_rows(values_only=True))[7:]:
            code, name, muni = row[0], row[1], row[2]
            if code is None or not str(code).strip().isdigit():
                continue
            sid = str(int(code))
            name_s = str(name or "").strip()
            muni_s = str(muni or "").strip()
            ac = _norm_muni(muni_s)
            ac = MUNI_OVERRIDE.get(ac, ac)
            if ac not in bound_codes:
                log.add(src, sid, "register_unknown_municipality", f"{muni_s} -> {ac}; {name_s}")
                continue
            if sid in by_id:
                if by_id[sid]["level"] != lvl:
                    by_id[sid]["level"] = "multiple"
            else:
                nat = "Privada" if sid in priv_ids else "Pública"
                by_id[sid] = {"sid": sid, "admin_code": ac, "name": name_s, "level": lvl, "mgmt_raw": nat}
        wb.close()

    xw = load_crosswalk(src)
    rows = []
    for sid in sorted(by_id, key=int):
        rec = by_id[sid]
        mv = rec["mgmt_raw"]
        rows.append((src, sid, META["country_iso3"], rec["admin_code"], rec["name"], rec["level"],
                     mv, xw[mv]["mgmt_type"], META["reference_year"], xw[mv]["group"]))

    con = duckdb.connect()
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR,
        name VARCHAR, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR)""")
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    stats = write_type_only(con, "reg", META, log)
    con.close()
    return stats


_TREE: tuple | None = None


def _tree():
    global _TREE
    if _TREE is None:
        codes, geoms = _load_bounds()
        _TREE = (np.array(codes, dtype=object), geoms, shapely.STRtree(geoms))
    return _TREE


def admin_codes(lat, lon) -> list:
    codes, _, tree = _tree()
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    out: list = [None] * len(lat)
    pts = shapely.points(lon, lat)
    pi, gi = tree.query(pts, predicate="intersects")
    for p, g in sorted(zip(pi.tolist(), codes[gi].tolist())):
        if out[p] is None:
            out[p] = g
    return out


GENERIC = frozenset("""escola basica secundaria profissional eb eb1 eb23 eb2 3 ji es colegio externato
    instituto agrupamento de da do das dos e em com ciclo 1 2 3 n nr dr dra prof professor professora
    sao santa santo""".split())


def normalize(name) -> str:
    s = unicodedata.normalize("NFKD", (name or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    toks = re.sub(r"[^a-z0-9]+", " ", s).split()
    return " ".join(t for t in toks if t not in GENERIC and not (len(t) == 1 and t.isalpha()))


def normalize_loose(name: str) -> str:
    toks = normalize(name).split()
    nums = [t for t in toks if t.isdigit()]
    words = [t for t in toks if not t.isdigit()]
    if not words or len(words[-1]) < 4:
        return ""
    return words[-1] + ("|" + nums[-1] if nums else "")
