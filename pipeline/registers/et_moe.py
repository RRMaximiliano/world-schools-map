"""Ethiopia: Ministry of Education school list (via OCHA Ethiopia), by COD-AB woreda."""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache
from zipfile import ZipFile

import openpyxl

import common
from common import DropLog
from registers import raw_dir
from registers._municipal import build_types, codes_at, polygon_index, words

WORKBOOK = "list-of-schools-in-ethiopia-2023_hxl.xlsx"
WORKBOOK_URL = ("https://data.humdata.org/dataset/116ebfa9-bc64-4ff9-bb4d-ffe341261854/resource/"
                "5f8631be-096e-4629-9c90-49d8bbcfa874/download/list-of-schools-in-ethiopia_hxl.xlsx")
BOUNDARIES = "eth_admin_boundaries.geojson.zip"
BOUNDARIES_URL = ("https://data.humdata.org/dataset/cb58fa1f-687d-4cac-81a7-655ab1efb2d0/resource/"
                  f"0518da1b-42d1-4624-ad64-768cb69f9d40/download/{BOUNDARIES}")

META = {
    "source": "et_moe",
    "country_iso3": "ETH",
    "kind": "approximate",
    "name": "Ethiopia - Schools",
    "publisher": "Ethiopia Ministry of Education via OCHA Ethiopia (HDX)",
    "url": "https://data.humdata.org/dataset/ethiopia-schools",
    "download_urls": [WORKBOOK_URL, BOUNDARIES_URL],
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2023,
    "boundaries": {
        "name": "Ethiopia - Subnational Administrative Boundaries (COD-AB ADM3, v04)",
        "publisher": "Central Statistical Agency (CSA) and OCHA Ethiopia via HDX",
        "url": "https://data.humdata.org/dataset/cod-ab-eth",
        "licence": "CC BY 3.0 IGO",
        "licence_url": "https://creativecommons.org/licenses/by/3.0/igo/legalcode",
    },
    "notes": (
        "Official Ministry of Education school list disaggregated to woreda (ADM3) P-code, without coordinates or "
        "an ownership field (all records mapped to unknown). Formal Primary and Secondary schools are kept; "
        "pre-primary (KG, Pre-primary, O'Class), non-formal programmes (ANFE, ABE) and placeholder NA rows are "
        "dropped, and identical school names with both Primary and Secondary rows in the same woreda are collapsed "
        "to one site. Woreda P-codes renumbered after 2023 regional changes (SNNP split, Sidama, Shager City, "
        "contested Tigray areas) are mapped to COD-AB v04 ADM3 polygons by unique within-region name match and "
        "explicit aliases; split or unmapped woredas keep their source P-code and are logged. Unmatched schools "
        "are placed at approximate positions inside their woredas."
    ),
}

LEVELS = {
    "Primary": "primary",
    "Secondary": "secondary",
}

# Explicit 1-to-1 P-code crosswalks where Ethiopia's post-2023 COD-AB v04 renumbered and slightly respelled a woreda.
# Split or polygon-less woredas (Tselemti ET010106, Aweday town ET041099, Bishan Guracha ET041798) are intentionally
# left unmapped so 03b_registers.py logs them under register_no_locality_polygon.
PCODE_ALIASES = {
    "ET010504": "ET990101",  # Setit Humera -> Setit Humera town (Contested Area 1)
    "ET042005": "ET042012",  # Sululta town (Finfine Special) -> Sululta (Shager City)
    "ET042013": "ET040620",  # Sululta (rural, formerly Finfine Special) -> Sululta (OR) (North Shewa)
    "ET070101": "ET070001",  # Kebena (Guraghe, SNNP) -> Kebena Special (Central Ethiopia)
    "ET070107": "ET072501",  # Mareko (Guraghe, SNNP) -> Mareko Special (Central Ethiopia)
    "ET070301": "ET072601",  # Tembaro (Kembata Tembaro, SNNP) -> Tembaro Special (Central Ethiopia)
    "ET070620": "ET080120",  # Kawo Koisha (Wolayita, SNNP) -> Kawo Koyesha (South Ethiopia)
    "ET070710": "ET080501",  # Boko Dawula (South Omo, SNNP) -> Baka Dawula (Ari, South Ethiopia)
    "ET071007": "ET080216",  # Ezo /Kogota (Gamo, SNNP) -> Kogota /Ezo (South Ethiopia)
    "ET071010": "ET080206",  # Chencha (Gamo, SNNP; workbook separately lists Chencha Zuriya) -> Chencha town
    "ET071011": "ET080215",  # Kemba (Gamo, SNNP; workbook separately lists Kemba town) -> Kemba Zuria
    "ET071013": "ET080212",  # Gerese (Gamo, SNNP) -> Geressie (South Ethiopia)
    "ET071508": "ET080302",  # Bulike town (Gofa, SNNP) -> Buleqi town (South Ethiopia)
    "ET071601": "ET080401",  # Basketo SP Woreda (SNNP) -> Basketo Special (South Ethiopia)
    "ET072203": "ET081001",  # Burji Special (SNNP) -> Burji (South Ethiopia)
    "ET160018": "ET160101",  # Hawasa town (Sidama) -> Hawassa town (Sidama)
}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(WORKBOOK_URL, d / WORKBOOK, refresh=refresh, note=META["name"])
    common.fetch(BOUNDARIES_URL, d / BOUNDARIES, refresh=refresh, note=META["boundaries"]["name"])
    _boundaries.cache_clear()


def _norm_woreda(name: str) -> str:
    s = unicodedata.normalize("NFKD", (name or "").casefold())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\(.*?\)", "", s)
    s = re.sub(r"\b(?:sp\.?\s*woreda|special\s*woreda|woreda|wereda|administration|admin)\b", "", s)
    return re.sub(r"[^a-z0-9]+", "", s)


@lru_cache(maxsize=1)
def _boundaries():
    with ZipFile(raw_dir(META) / BOUNDARIES) as zipped:
        features = json.loads(zipped.read("eth_admin3.geojson"))["features"]
    tree, codes = polygon_index(features, "adm3_pcode")
    assert len(set(codes)) == len(codes), "Ethiopia COD-AB ADM3 codes must be unique"
    assert all(not geom.is_empty and geom.geom_type in {"Polygon", "MultiPolygon"} for geom in tree.geometries)
    by_name: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for f in features:
        p = f["properties"]
        by_name[_norm_woreda(p["adm3_name"])].append((str(p["adm3_pcode"]), _norm_woreda(p["adm1_name"])))
    polygons = dict(zip(codes.tolist(), tree.geometries))
    return tree, codes, polygons, by_name


def admin_codes(lat, lon) -> list:
    tree, codes, _, _ = _boundaries()
    return codes_at(tree, codes, lat, lon)


def admin_polygons() -> dict:
    return _boundaries()[2]


def normalize(name) -> str:
    stop = {"school", "schools", "primary", "secondary", "elementary", "high", "junior", "preparatory", "general"}
    return " ".join(w for w in words(name) if w not in stop)


def _resolve_pcode(pcode: str, region: str, woreda: str) -> str:
    _, _, polygons, by_name = _boundaries()
    if pcode in polygons:
        return pcode
    if pcode in PCODE_ALIASES and PCODE_ALIASES[pcode] in polygons:
        return PCODE_ALIASES[pcode]
    cands = by_name.get(_norm_woreda(woreda), [])
    if len(cands) == 1:
        return cands[0][0]
    if len(cands) > 1:
        reg_key = _norm_woreda(region)
        allowed = {reg_key}
        if reg_key == "snnp":
            allowed |= {"centralethiopia", "southethiopia", "southwestethiopia", "sidama"}
        elif reg_key == "tigray":
            allowed.add("contested")
        filtered = [c[0] for c in cands if c[1] in allowed]
        if len(filtered) == 1:
            return filtered[0]
    return pcode


def build(log: DropLog) -> dict:
    source = META["source"]
    counts: Counter[str] = Counter()
    sites: dict[tuple[str, str], list[tuple[str, str, str, str]]] = defaultdict(list)

    wb = openpyxl.load_workbook(raw_dir(META) / WORKBOOK, read_only=True, data_only=True)
    try:
        cells = wb["School"].iter_rows(values_only=True)
        header = next(cells)
        assert list(header[:6]) == ["Region", "Zone", "Woreda", "Woreda Pcode", "School Name", "School Level"], (
            f"Unexpected Ethiopia workbook header: {header[:6]}"
        )
        hxl = next(cells)
        assert hxl[3] == "#adm3+code", f"Expected HXL header '#adm3+code', got {hxl[3]!r}"

        for line, row in enumerate(cells, start=3):
            if not any(v is not None and str(v).strip() for v in row[:6]):
                continue
            counts["n_rows_read"] += 1
            region, _zone, woreda, pcode, name, raw_level = (
                " ".join(str(v).split()) if v is not None else "" for v in row[:6]
            )
            sid = f"row:{line}"
            level = LEVELS.get(raw_level)
            if level is None:
                counts["n_out_of_scope"] += 1
                log.add(source, sid, "register_out_of_scope", f"{raw_level}: {name}")
                continue
            if not name or name.casefold() == "na":
                counts["n_missing_name"] += 1
                log.add(source, sid, "register_out_of_scope", f"missing or placeholder name ({raw_level})")
                continue
            resolved = _resolve_pcode(pcode, region, woreda)
            if resolved != pcode:
                counts["n_pcode_remapped"] += 1
            sites[(resolved, name.casefold())].append((sid, resolved, name, level))
    finally:
        wb.close()

    def rows():
        for key in sorted(sites):
            members = sorted(sites[key], key=lambda item: (item[3], int(item[0].split(":")[1])))
            sid, code, name, _ = members[0]
            for extra in members[1:]:
                counts["n_collapsed"] += 1
                log.add(source, extra[0], "register_collapsed_to_site", sid)
            levels = {m[3] for m in members}
            level = "multiple" if len(levels) > 1 else next(iter(levels))
            yield sid, code, name, level, "unknown"

    stats = build_types(rows(), META, log)
    polygons = admin_polygons()
    n_in_polygon = sum(1 for code, _ in sites if code in polygons)
    n_missing_polygon = len(sites) - n_in_polygon
    return stats | dict(counts) | {"n_in_polygon": n_in_polygon, "n_missing_polygon": n_missing_polygon}
