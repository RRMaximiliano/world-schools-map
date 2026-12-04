"""Spain: Registro Estatal de Centros Docentes no universitarios (RCD), for the regions es_regions does not cover
(type-only register).

The RCD is the Ministry of Education's national register of non-university centres. It has no bulk download and no
coordinates; its public search (https://www.educacion.gob.es/centros/) returns every matching centre on one HTML page
with province, locality, generic and specific name, the eight-digit centre code and its naturaleza (Centro público /
Centro privado). This module reads that page for the provinces of Asturias, Cantabria, Castilla-La Mancha,
Extremadura, Región de Murcia, La Rioja, Ceuta and Melilla, the regions with no open regional directory in
es_regions (Cantabria's own directory is excluded there for its non-commercial licence; the RCD is the Ministry's).

Undocumented endpoint: POST https://www.educacion.gob.es/centros/buscarCentros (the search form's own target), and
verBuscadorComunidad / verBuscadorProvincia for each province's locality list; 12 provinces, eight searches each
plus a few locality searches, one second apart.

Scope. The search filters by teaching level (nivel), so each province is searched once per in-scope level:
Educación Primaria (121), ESO (131), Bachillerato (133), Formación Profesional (141) and Educación Especial (311).
A centre is kept when it appears in any of these lists; that leaves out infant-only centres, adult education,
language, music, dance, arts and sports schools without a school level. The FP list also includes centres that teach
only higher-level cycles (grado superior, ISCED 5); the search cannot tell them apart, so they are kept, as es_regions
keeps private FP centres. Level: primaria -> primary; ESO, bachillerato or FP -> secondary; both -> multiple;
special education only -> unknown.

Public or private. The result page shows only público or privado. Two more searches per province ask for private
centres with and without an education agreement (concertado = Sí / No); private centres in the first list are
government-dependent, in the second independent, in neither private_unspecified (pipeline/crosswalks/es_rcd.csv).

Municipality. The page gives the locality name; the province's locality list gives each locality's nine-digit code,
whose first five digits are the INE municipality code. Where two localities of a province share a name, the centres
of each are read from a search filtered on that locality. Extremadura's search form has no locality list, so there a
locality is matched by name to the IGN municipality of the same (folded) name in its province; localities that are
not municipalities are logged and dropped (register_unknown_locality). admin_codes() uses the IGN's municipal units (OGC API
Features, collection administrativeunit, CC BY 4.0), whose nationalcode carries the INE code in characters 7-11.
"""
from __future__ import annotations

import collections
import html
import json
import re
import time
import unicodedata
from urllib.parse import urlencode

import duckdb
import numpy as np
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only

BASE = "https://www.educacion.gob.es/centros/"
# RCD community code -> (ISO 3166-2, NUTS 2, provinces). The RCD numbers communities its own way (10 Extremadura,
# 12 La Rioja, 17 País Vasco), checked against the province digits of the centre codes each search returns.
# Single-province regions use verBuscadorComunidad.
REGIONS = {
    "03": ("AS", "ES12", ["33"]), "06": ("CB", "ES13", ["39"]), "08": ("CM", "ES42", ["02", "13", "16", "19", "45"]),
    "10": ("EX", "ES43", ["06", "10"]), "14": ("MC", "ES62", ["30"]), "12": ("RI", "ES23", ["26"]),
    "18": ("CE", "ES63", ["51"]), "19": ("ML", "ES64", ["52"]),
}
NIVELES = {"121": "primary", "131": "secondary", "133": "secondary", "141": "secondary", "311": "special"}
IGN = "https://api-features.ign.es/collections/administrativeunit/items"
PAUSE = 1.0

META = {
    "source": "es_rcd",
    "kind": "type_only",
    "country_iso3": "ESP",
    "name": "Registro Estatal de Centros Docentes no universitarios (RCD), eight regions",
    "publisher": "Ministerio de Educación, Formación Profesional y Deportes; municipal units: Instituto Geográfico Nacional",
    "url": "https://www.educacion.gob.es/centros/",
    "download_urls": [BASE + "buscarCentros", BASE + "verBuscadorComunidad", BASE + "verBuscadorProvincia", IGN],
    "licence": "Not stated (RCD); IGN administrative units: CC BY 4.0",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": ("Asturias, Cantabria, Castilla-La Mancha, Extremadura, Murcia, La Rioja, Ceuta and Melilla "
                 "(the regions es_regions does not cover)"),
    "notes": ("Undocumented endpoint: the RCD search form (POST https://www.educacion.gob.es/centros/buscarCentros), "
              "one page per province and level, about 100 requests one second apart. Centres teaching primaria, ESO, "
              "bachillerato, FP or special education, without coordinates: they give a type to OpenStreetMap schools "
              "whose INE municipality and name match uniquely. Concertado private centres are government-dependent."),
}


def _post(action: str, data: dict, dest, note: str) -> None:
    if dest.exists():
        print(f"  cached  {dest.name}")
        return
    common.fetch(BASE + action, dest, method="POST", data=data, note=note)
    time.sleep(PAUSE)


def _search(com: str, prov: str, nivel: str = "0", naturaleza: str = "0", concertado: str | None = None,
            localidad: str = "0") -> dict:
    d = {"idComunidad": com, "idProvincia": "" if len(REGIONS[com][2]) == 1 else prov, "nivel": nivel,
         "naturaleza": naturaleza, "familia": "0", "ensenanza": "0", "modalidad": "0", "denominacion": "0",
         "localidad": localidad, "codCentro": "", "nombreCentro": ""}
    if concertado is not None:
        d["concertado"] = concertado
    return d


def _page_path(com: str, prov: str):
    return raw_dir(META) / f"rcd_{prov}_buscador.html"


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    if refresh:
        for p in d.glob("rcd_*.html"):
            p.unlink()
    for com, (iso, nuts, provs) in REGIONS.items():
        for prov in provs:
            single = len(provs) == 1
            _post("verBuscadorComunidad" if single else "verBuscadorProvincia",
                  {"idComunidad": com, "idProvincia": "" if single else prov}, _page_path(com, prov),
                  f"RCD search form for province {prov} (locality list)")
            for nivel in NIVELES:
                _post("buscarCentros", _search(com, prov, nivel=nivel), d / f"rcd_{prov}_nivel{nivel}.html",
                      f"RCD search, province {prov}, nivel {nivel}")
            for flag, label in (("Sí", "si"), ("No", "no")):
                _post("buscarCentros", _search(com, prov, naturaleza="2", concertado=flag),
                      d / f"rcd_{prov}_concertado_{label}.html", f"RCD search, province {prov}, private, concertado={flag}")
            for code in sorted(c for cs in _ambiguous(_localities(prov)).values() for c in cs):
                _post("buscarCentros", _search(com, prov, localidad=code), d / f"rcd_{prov}_loc{code}.html",
                      f"RCD search, province {prov}, locality {code} (name shared by two localities)")
        common.fetch(IGN + "?" + urlencode({"f": "json", "limit": 2000, "codnut2": nuts, "nationallevelname": "Municipio"}),
                     d / f"ign_municipios_{nuts}.json", refresh=refresh,
                     note=f"IGN administrative units (municipalities), NUTS 2 {nuts}, GeoJSON WGS84")


def _localities(prov: str) -> list[tuple[str, str]]:
    """(nine-digit locality code, name) from the province's search form."""
    h = _page_path("", prov).read_text(encoding="utf-8")
    sel = re.search(r'id="loc".*?</select>', h, re.S)
    assert sel, f"es_rcd: no locality list for province {prov}"
    out = [(v, html.unescape(t).strip()) for v, t in re.findall(r'<option value="(\d+)"[^>]*>([^<]*)', sel.group(0))
           if v != "0"]
    assert all(len(v) == 9 and v[:2] == prov for v, _ in out), f"es_rcd: unexpected localities for {prov}"
    return out     # empty for Extremadura, whose form has no locality list


def _ambiguous(locs) -> dict[str, set[str]]:
    """Locality names shared by localities in different municipalities -> their locality codes."""
    by = collections.defaultdict(set)
    for v, t in locs:
        by[t].add(v)
    return {t: vs for t, vs in by.items() if len({v[:5] for v in vs}) > 1}


def _rows(path) -> list[list[str]]:
    """Table rows of a result page: province, locality, generic name, specific name, code, naturaleza."""
    h = path.read_text(encoding="utf-8")
    if "No hay registros que mostrar" in h:
        return []
    out = []
    for tr in re.findall(r"<tr>\s*(.*?)</tr>", h, re.S):
        td = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", x))).strip()
              for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(td) >= 6 and re.fullmatch(r"\d{8}", td[4]):
            out.append(td[:6])
    assert out, f"es_rcd: no rows parsed in {path.name}"
    return out


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    xw = load_crosswalk(src)
    bounds = set(_read_bounds(geometry=False)[0])
    recs, n_rows = [], 0
    for com, (iso, nuts, provs) in REGIONS.items():
        for prov in provs:
            locs = _localities(prov)
            amb = _ambiguous(locs)
            name_to_muni = {t: v[:5] for v, t in locs if t not in amb}
            if not locs:      # no locality list (Extremadura): locality name = IGN municipality name, if unique
                by = collections.defaultdict(set)
                for c, nm in zip(*_read_bounds(geometry=False, names=True)):
                    if c[:2] == prov:
                        by[_fold(nm)].add(c)
                name_to_muni = {nm: next(iter(cs)) for nm, cs in by.items() if len(cs) == 1}
            code_to_muni = {}
            for t, codes in amb.items():
                for c in sorted(codes):
                    for r in _rows(d / f"rcd_{prov}_loc{c}.html"):
                        code_to_muni[r[4]] = c[:5]
            levels, info = collections.defaultdict(set), {}
            for nivel, lv in NIVELES.items():
                for r in _rows(d / f"rcd_{prov}_nivel{nivel}.html"):
                    n_rows += 1
                    if r[4][:2] != prov:   # the Ministry's distance-learning centre in Madrid is in every search
                        log.add(src, f"{r[4]}|{prov}|{nivel}", "register_outside_searched_province",
                                f"{r[1]}: {r[2]} {r[3]}")
                        continue
                    levels[r[4]].add(lv)
                    info[r[4]] = r
            conc = {lab: {r[4] for r in _rows(d / f"rcd_{prov}_concertado_{lab}.html")} for lab in ("si", "no")}
            for code in sorted(info):
                _, loc, gen, spec, _, nat = info[code]
                if nat == "Centro público":
                    raw = "Centro público"
                elif nat == "Centro privado":
                    raw = ("Centro privado|concertado" if code in conc["si"] else
                           "Centro privado|no concertado" if code in conc["no"] else "Centro privado|(not in either list)")
                else:
                    raw = nat
                muni = code_to_muni.get(code) or name_to_muni.get(loc if locs else _fold(loc))
                if muni is None:
                    log.add(src, f"{iso}:{code}", "register_unknown_locality", f"{loc} (province {prov})")
                elif muni not in bounds:
                    log.add(src, f"{iso}:{code}", "register_municipality_not_in_boundaries_flag", f"{muni} {loc}; kept")
                ls = levels[code]
                p, s = "primary" in ls, "secondary" in ls
                level = "multiple" if p and s else "primary" if p else "secondary" if s else "unknown"
                recs.append((src, f"{iso}:{code}", META["country_iso3"], muni, spec or gen, level, raw,
                             META["reference_year"]))

    unk = {"mgmt_type": "unknown", "group": "unknown"}
    for value, n in sorted(collections.Counter(r[6] for r in recs if r[6] not in xw).items()):
        log.add(src, value, "register_unmapped_management_value_flag", f"{n} centres; mapped to unknown")
    con = duckdb.connect()
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR,
        name VARCHAR, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR)""")
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(*r[:7], xw.get(r[6], unk)["mgmt_type"], r[7], xw.get(r[6], unk)["group"]) for r in recs])
    stats = write_type_only(con, "reg", META, log)
    stats["n_result_rows"] = n_rows
    stats["by_region"] = dict(con.execute("SELECT split_part(source_id, ':', 1), count(*) FROM _ok GROUP BY 1 ORDER BY 1").fetchall())
    stats["by_level"] = dict(con.execute("SELECT level, count(*) FROM _ok GROUP BY 1 ORDER BY 2 DESC").fetchall())
    con.close()
    return stats


# --------------------------------------------------------------------------- municipality of a point

def _fold(s: str) -> str:
    """Lower-case, no accents or punctuation, for comparing locality and municipality names."""
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[\W_]+", " ", s).split())


def _read_bounds(geometry: bool = True, names: bool = False):
    """(five-digit INE codes, geometries, or names, or None) of the IGN municipal units of the covered regions."""
    codes, geoms = [], []
    for _, nuts, _ in REGIONS.values():
        fc = json.loads((raw_dir(META) / f"ign_municipios_{nuts}.json").read_text(encoding="utf-8"))
        assert fc["numberReturned"] == fc["numberMatched"], f"es_rcd: IGN page for {nuts} is incomplete"
        for f in fc["features"]:
            nc = f["properties"]["nationalcode"]
            assert re.fullmatch(r"34\d{9}", nc), f"es_rcd: unexpected IGN code {nc}"
            codes.append(nc[6:11])
            if names:
                geoms.append(f["properties"]["nameunit"])
            elif geometry:
                geoms.append(shapely.geometry.shape(f["geometry"]))
    return codes, (geoms if names else np.array(geoms, dtype=object) if geometry else None)


_TREE: tuple | None = None


def _tree():
    global _TREE
    if _TREE is None:
        codes, geoms = _read_bounds()
        _TREE = (np.array(codes, dtype=object), geoms, shapely.STRtree(geoms))
    return _TREE


def admin_codes(lat, lon) -> list:
    """INE municipality code (five digits) of the covered regions' municipal unit containing each point, else None.

    Points elsewhere in Spain get None, so this register only types OpenStreetMap schools in its eight regions."""
    codes, _, tree = _tree()
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    out: list = [None] * len(lat)
    pi, gi = tree.query(shapely.points(lon, lat), predicate="intersects")
    for p, g in sorted(zip(pi.tolist(), codes[gi].tolist())):
        if out[p] is None:
            out[p] = g
    return out


# --------------------------------------------------------------------------- name normaliser

GENERIC = frozenset("""colegio col cp c p ceip cpeip ceip cep cra cer ies ieso iesp cee ceep cpr cefp cifp cpifp
    instituto escuela centro publico publica privado privada concertado concertada rural agrupado agrupada
    educacion infantil primaria secundaria obligatoria especial basica formacion profesional integrado
    bachillerato de del la las los el y e en""".split())


def normalize(name) -> str:
    """Core of a centre name: lower-case, no accents or punctuation, generic words and initials removed.

    'C.P. "Jovellanos"' and 'Colegio Público Jovellanos' both give 'jovellanos'; 'I.E.S. "Elisa y Luis Villamil"'
    gives 'elisa luis villamil'. Numbers stay; single letters are dropped."""
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    toks = re.sub(r"[\W_]+", " ", s).split()
    return " ".join(t for t in toks if t not in GENERIC and not (len(t) == 1 and t.isalpha()))
