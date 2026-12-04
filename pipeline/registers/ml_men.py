"""Mali Ministry of Education's October 2023 school list, joined by commune p-code."""
from collections import defaultdict
from functools import lru_cache

import openpyxl
import pyogrio.raw
import shapely

import common
from registers import raw_dir
from registers._municipal import build_types, codes_at, words

SCHOOLS = (
    "https://data.humdata.org/dataset/52ba0caf-1caf-4e40-a0c4-7c9d17454f15/resource/"
    "c85aa3d0-b42b-47cf-b51c-0c4a2c1bcdca/download/ml_schools_octobre_2023.xlsx"
)
BOUNDARIES = (
    "https://data.humdata.org/dataset/3feaf6d7-8b21-4db1-a097-fa8a2b680a89/resource/"
    "303f57d8-965f-4c70-a081-3e5e0fcba2bf/download/mli_adm_1m_dnct_2021_shp.zip"
)
FILE = "ml_schools_octobre_2023.xlsx"
ZIP = "communes-2017.zip"
LAYER = "mli_adm_1m_dnct_2021_shp/mli_admbnda_adm3_1m_gov_20211110b.shp"
META = {
    "source": "ml_men",
    "country_iso3": "MLI",
    "name": "Mali schools, October 2023",
    "publisher": "Ministère de l’Éducation nationale, Mali via HDX",
    "url": "https://data.humdata.org/dataset/mali-schools",
    "download_urls": [SCHOOLS, BOUNDARIES],
    "licence": "CC BY 3.0 IGO",
    "licence_url": "https://creativecommons.org/licenses/by/3.0/igo/",
    "reference_year": 2023,
    "kind": "type_only",
    "coverage": "reporting regions with commune codes",
    "notes": ("HDX Ministry list of operational first- and second-cycle basic schools. Sparse and inconsistent "
              "GPS is unused. Commune p-codes match the CC BY HDX release of pre-reorganization DNCT boundaries. "
              "Rows with no p-code can join through an exact and unique cercle and commune name pair."),
}
LEVELS = {"F1": "primary", "F2": "secondary"}
GENERIC = {"ecole", "ecoles", "fondamentale", "publique", "privee", "communautaire", "primaire", "college",
           "groupe", "scolaire"}


def fetch(refresh):
    directory = raw_dir(META)
    common.fetch(SCHOOLS, directory / FILE, refresh=refresh, note=META["name"])
    common.fetch(BOUNDARIES, directory / ZIP, refresh=refresh, note="Mali DNCT commune boundaries via HDX")
    _boundaries.cache_clear()


@lru_cache(maxsize=1)
def _boundaries():
    path = raw_dir(META) / ZIP
    meta, _, geometry, fields = pyogrio.raw.read(
        f"/vsizip/{path}/{LAYER}", columns=["admin3Name", "admin3Pcod", "admin2Name"]
    )
    assert meta["crs"] == "EPSG:4326"
    columns = dict(zip(meta["fields"], fields, strict=True))
    codes = columns["admin3Pcod"]
    lookup = defaultdict(set)
    for commune, cercle, code in zip(columns["admin3Name"], columns["admin2Name"], codes, strict=True):
        lookup[_place_key(cercle), _place_key(commune)].add(code)
    unique = {key: next(iter(candidates)) for key, candidates in lookup.items() if len(candidates) == 1}
    return shapely.STRtree(shapely.make_valid(shapely.from_wkb(geometry))), codes, unique


def _place_key(name):
    return "".join(words(name))


def admin_codes(lat, lon):
    tree, codes, _ = _boundaries()
    return codes_at(tree, codes, lat, lon)


def normalize(name):
    return " ".join(word for word in words(name) if word not in GENERIC)


def build(log):
    _, codes, municipality_codes = _boundaries()
    boundary_codes = set(codes)
    sites = defaultdict(list)
    workbook = openpyxl.load_workbook(raw_dir(META) / FILE, read_only=True, data_only=True)
    try:
        rows = workbook["BDD"].iter_rows(min_row=3, max_col=35, values_only=True)
        header = next(rows)
        assert header[7:11] == ("Code Commune", "Nom de l'école", "Code CPS", "Code cluster Ecole")
        for line, row in enumerate(rows, 4):
            code = str(row[7] or "").strip().upper()
            name, cps, school_id, cycle, _teaching, sector = row[8:14]
            sid = f"{school_id or 'row'}:{line}"
            if cycle not in LEVELS:
                log.add(META["source"], sid, "register_out_of_scope", str(cycle))
                continue
            if row[34] != "Ecole fonctionnelle":
                log.add(META["source"], sid, "register_inactive", str(row[34]))
                continue
            if not code:
                code = municipality_codes.get((_place_key(row[4]), _place_key(row[6])), "")
            if code not in boundary_codes:
                log.add(META["source"], sid, "register_no_matching_commune", code)
                continue

            # The teaching programme (Classique or Medersa) does not identify the managing body.
            key = (code, str(cps).strip(), str(name).strip().casefold())
            if not str(cps or "").strip().isdigit() or not name:
                key = (sid,)
            sites[key].append((sid, code, name, LEVELS[cycle], str(sector or "").strip().casefold()))
    finally:
        workbook.close()

    def schools():
        for group in sites.values():
            sid, code, name, level, management = group[0]
            if len({row[3] for row in group}) > 1:
                level = "multiple"
            if len({row[4] for row in group}) > 1:
                management = "conflicting secteur"
            if not management or management == "conflicting secteur":
                for other, *_ in group:
                    log.add(META["source"], other, "register_missing_or_conflicting_management", management)
                continue
            for other, *_ in group[1:]:
                log.add(META["source"], other, "register_collapsed_to_site", sid)
            yield sid, code, name, level, management

    return build_types(schools(), META, log)
