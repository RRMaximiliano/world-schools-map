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

Municipal boundaries: official DGT (Direção-Geral do Território) CAOP 2025 Continental municipalities WFS
(`caop_continente:cont_municipios`, CC BY 4.0, 278 municípios, WGS84). Coverage is Continental Portugal
(Azores and Madeira publish separately).
"""
from __future__ import annotations

import re
import unicodedata

import duckdb
import numpy as np
import openpyxl
import pyogrio.raw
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
URL_BOUNDS = ("https://geo2.dgterritorio.gov.pt/geoserver/caop_continente/wfs"
              "?service=wfs&version=2.0.0&request=GetFeature"
              "&typeNames=caop_continente:cont_municipios"
              "&outputFormat=SHAPE-ZIP&srsName=EPSG:4326")
FILE_BOUNDS = "caop_continente_2025_municipios.zip"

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
    "publisher": "DGEEC, Ministério da Educação (Portugal); boundaries: DGT CAOP 2025 (CC BY 4.0)",
    "url": "https://infoescolas.medu.pt/bds.asp",
    "download_urls": DOWNLOAD_URLS,
    "licence": "Not stated (official ministry open data portal); boundaries: CC BY 4.0",
    "licence_url": "https://dados.gov.pt/pt/datasets/carta-administrativa-oficial-de-portugal-caop2025-continente/",
    "reference_year": 2025,
    "coverage": "Continental Portugal (excludes Azores and Madeira)",
    "notes": ("Type-only register of all active primary, basic and secondary (general and vocational) schools in "
              "Continental Portugal from DGEEC InfoEscolas 2025, joined to official DGT CAOP 2025 municipal "
              "boundaries (278 Continental municípios). Private schools are identified via DadosPorUO "
              "(Natureza da Unidade = Privada) and coded private_unspecified (includes both association-contract "
              "and fee-paying schools)."),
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
    common.fetch(URL_BOUNDS, d / FILE_BOUNDS, refresh=refresh,
                 note="DGT CAOP 2025 Continental municipalities WFS SHAPE-ZIP (CC BY 4.0)")


def _load_bounds():
    d = raw_dir(META)
    meta, _, geoms_wkb, fields = pyogrio.raw.read(f"/vsizip/{d / FILE_BOUNDS}/cont_municipios.shp")
    fld = list(meta["fields"])
    mun_col = fields[fld.index("municipio")]
    dtmn_col = fields[fld.index("dtmn")]
    geoms = shapely.from_wkb(geoms_wkb)
    codes = [str(c).strip() for c in dtmn_col]
    name_to_code = {_norm_muni(str(n)): str(c).strip() for n, c in zip(mun_col, dtmn_col)}
    return codes, geoms, name_to_code


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    _, _, name_to_code = _load_bounds()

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
            ac = name_to_code.get(_norm_muni(muni_s))
            if ac is None:
                log.add(src, sid, "register_unknown_municipality", f"{muni_s}; {name_s}")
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
        codes, geoms, _ = _load_bounds()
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
