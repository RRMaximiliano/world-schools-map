"""Brazil: schools of INEP's Catálogo de Escolas that have no coordinates (type-only register).

br_inep keeps the schools of the Base dos Dados copy of the Catálogo de Escolas (Censo Escolar 2023) that have
coordinates. About a fifth of the in-scope schools have none in the copy, and INEP's other open products do not fill
the gap: the Censo Escolar microdata stopped carrying coordinates, and the Catálogo itself is published only as a
dashboard. Every school does carry its seven-digit IBGE municipality code, so this module uses the same file as a
type-only register: it adds no schools, and gives its type to OpenStreetMap schools in the same municipality whose
normalised name matches uniquely.

Scope is exactly br_inep's (operating schools offering Ensino Fundamental, Ensino Médio or Educação Profissional;
see that module), restricted to the schools br_inep cannot place: latitude or longitude missing, (0, 0), or outside
Brazil's bounding box. The management classification is br_inep's crosswalk, loaded from
pipeline/crosswalks/br_inep.csv so that the two modules can never disagree.

admin_codes() reads IBGE's 2023 municipal boundaries (Malha Municipal 2023, SIRGAS 2000 geographic coordinates,
which agree with WGS84 to well under a metre), whose CD_MUN is the same seven-digit code as the register's
id_municipio. 2023 is the census year the register describes; no municipality was created or merged since.
"""
from __future__ import annotations

import csv
import gzip
import re
import unicodedata

import duckdb
import numpy as np
import pyogrio
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only
from registers.br_inep import BBOX, FIELDS, OUT_RESTRICTION, URL

FILE = "br_bd_diretorios_brasil_escola.csv.gz"
URL_BOUNDS = ("https://geoftp.ibge.gov.br/organizacao_do_territorio/malhas_territoriais/malhas_municipais/"
              "municipio_2023/Brasil/BR_Municipios_2023.zip")
BOUNDS_FILE = "BR_Municipios_2023.zip"
BOUNDS_LAYER = "BR_Municipios_2023.shp"

META = {
    "source": "br_inep_nocoord",
    "kind": "type_only",
    "country_iso3": "BRA",
    "name": "Catálogo de Escolas (INEP), schools without coordinates; Base dos Dados table br_bd_diretorios_brasil.escola",
    "publisher": "Instituto Nacional de Estudos e Pesquisas Educacionais Anísio Teixeira (INEP); copy by Base dos Dados",
    "url": "https://basedosdados.org/dataset/33b49786-fb5f-496f-bb7c-9811c985af8e",
    "download_urls": [URL, URL_BOUNDS],
    "licence": ("Not stated (INEP Catálogo de Escolas; Base dos Dados terms leave rights with the source); "
                "boundaries: IBGE Malha Municipal 2023, free use with attribution"),
    "licence_url": "https://basedosdados.org/terms",
    "reference_year": 2023,
    "coverage": "only the schools br_inep leaves out for lack of coordinates",
    "notes": ("Third-party copy (Base dos Dados, file of 8 July 2024, Censo Escolar 2023). The in-scope schools that "
              "br_inep cannot place, used without coordinates: they give a type to OpenStreetMap schools whose IBGE "
              "municipality and name match uniquely. Classification is br_inep's crosswalk."),
}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(URL, d / FILE, refresh=refresh,
                 note="Base dos Dados br_bd_diretorios_brasil.escola (INEP Catálogo de Escolas), one-click download")
    common.fetch(URL_BOUNDS, d / BOUNDS_FILE, refresh=refresh,
                 note="IBGE Malha Municipal 2023, municipalities of Brazil (SIRGAS 2000 geographic)")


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
    bounds = set(_read_bounds(geometry=False)[0])
    lon0, lon1, lat0, lat1 = BBOX
    rows, n_placed = [], 0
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
        lat, lon = _num(r["latitude"]), _num(r["longitude"])
        if lat is not None and lon is not None and not (abs(lat) < 1e-6 and abs(lon) < 1e-6) \
                and lat0 <= lat <= lat1 and lon0 <= lon <= lon1:
            n_placed += 1      # in br_inep as a point; not logged here, it is not a drop from the register
            continue
        code = r["id_municipio"].strip()
        if code not in bounds:
            log.add(src, sid, "register_municipality_not_in_boundaries_flag", f"id_municipio={code}; kept")
        level = "multiple" if ef and em else "primary" if ef else "secondary"
        raw = f"{r['dependencia_administrativa']}|{r['categoria_privada']}|conveniada={r['conveniada_poder_publico']}"
        rows.append((src, sid, META["country_iso3"], code or None, r["nome"].strip(), level, raw,
                     META["reference_year"]))

    xw = load_crosswalk("br_inep")
    con = duckdb.connect()
    unmapped = {}
    for r in rows:
        if r[6] not in xw:
            unmapped[r[6]] = unmapped.get(r[6], 0) + 1
    for value, n in sorted(unmapped.items()):
        log.add(src, value, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")
    unk = {"mgmt_type": "unknown", "group": "unknown"}
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR,
        name VARCHAR, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR)""")
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(*r[:7], xw.get(r[6], unk)["mgmt_type"], r[7], xw.get(r[6], unk)["group"]) for r in rows])
    stats = write_type_only(con, "reg", META, log)
    stats["n_register_rows"] = len(recs)
    stats["n_in_scope_with_coordinates_in_br_inep"] = n_placed
    stats["by_group"] = dict(con.execute('SELECT "group", count(*) FROM _ok GROUP BY 1 ORDER BY 2 DESC').fetchall())
    con.close()
    return stats


# --------------------------------------------------------------------------- municipality of a point

def _read_bounds(geometry: bool = True):
    """(seven-digit IBGE codes, geometries in degrees or None) of the 2023 municipal boundaries."""
    path = f"/vsizip/{raw_dir(META) / BOUNDS_FILE}/{BOUNDS_LAYER}"
    meta, _, geom, fields = pyogrio.raw.read(path, columns=["CD_MUN"], read_geometry=geometry)
    codes = fields[list(meta["fields"]).index("CD_MUN")].tolist()
    assert meta["crs"] in ("EPSG:4674", "EPSG:4326") and len(codes) > 5500 \
        and all(re.fullmatch(r"\d{7}", c) for c in codes), f"{META['source']}: unexpected boundaries {meta['crs']}"
    return codes, (shapely.from_wkb(geom) if geometry else None)


_TREE: tuple | None = None


def _tree():
    global _TREE
    if _TREE is None:
        codes, geoms = _read_bounds()
        _TREE = (np.array(codes, dtype=object), geoms, shapely.STRtree(geoms))
    return _TREE


def admin_codes(lat, lon) -> list:
    """Seven-digit IBGE code of the municipality containing each point, else None (lowest code on a border)."""
    codes, _, tree = _tree()
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    out: list = [None] * len(lat)
    pi, gi = tree.query(shapely.points(lon, lat), predicate="intersects")
    for p, g in sorted(zip(pi.tolist(), codes[gi].tolist())):
        if out[p] is None:
            out[p] = g
    return out


# --------------------------------------------------------------------------- name normaliser

# Generic words and the usual acronyms of school names (Escola Municipal de Ensino Fundamental = EMEF, etc.).
GENERIC = frozenset("""escola escolas esc grau colegio centro educacional educacao ensino fundamental medio basica basico
    municipal estadual federal particular unidade integrada integral tempo instituto de da do das dos e
    em ee eem eef eefm eeef eeem eeefm emef emeif emeb emeief emefm emei ef cef cem ce cee ced ceeb ciep caic
    ue uei ueb uem ieef ete eeb ebm emeb emefi eemti eeti emti cemei
    prof profa professor professora dr dra""".split())


def normalize(name) -> str:
    """Core of a school name: lower-case, no accents or punctuation, generic words, acronyms and initials removed.

    'EMEF PROFESSORA MARIA DA SILVA' and 'Escola Municipal de Ensino Fundamental Professora Maria da Silva' both give
    'maria silva'. Numbers stay; single letters are dropped."""
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    toks = re.sub(r"[\W_]+", " ", s).split()
    return " ".join(t for t in toks if t not in GENERIC and not (len(t) == 1 and t.isalpha()))
