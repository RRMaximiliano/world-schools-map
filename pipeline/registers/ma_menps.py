"""July 2026 Moroccan Ministry of Education directories, matched within communes."""
from collections import defaultdict
from functools import lru_cache
import json

import openpyxl

import common
from registers import raw_dir
from registers._municipal import build_types, codes_at, polygon_index, words

DATA = "https://data.gov.ma/data/fr/dataset/"
BOUNDARIES = "https://communes.pages.dev/data/v1/"
FILES = {
    "primary": ("4de8f7dc-c536-44e8-93a8-3efd2aca2c52", "f98bdb47-19a8-4f4d-8407-ae08b56305d5",
                "etablissements_publics_primaire_juillet-2026.xlsx"),
    "collegial": ("93f014c7-2b83-4fe9-b06b-48364bc8e8e8", "e13f4f7f-054e-4186-8197-bccf1bb251d2",
                  "etablissements_publics_collegial_juillet-2026.xlsx"),
    "qualifiant": ("17805f1b-6d88-41d5-ace9-bf0e4007e51f", "3ce45071-bbb1-49b4-b8b3-00065c3a0f2e",
                   "etablissement_publics_qualifiant_juillet-2026.xlsx"),
    "private": ("63ae019b-1e5c-409a-b53f-0ccac9ddc223", "1efc3be5-046e-438a-a6d0-9d9bac2dd492",
                "etablissement_prives_juillet-2026.xlsx"),
}
GEOMETRY = [f"{i:02}.geojson" for i in range(1, 13)]
ATTRIBUTES = ("communes.json", "provinces.json", "arrondissements.json", "regions.json")
DOWNLOADS = {
    **{f"{level}-2026.xlsx": f"{DATA}{dataset}/resource/{resource}/download/{name}"
       for level, (dataset, resource, name) in FILES.items()},
    **{name: BOUNDARIES + "attributes/" + name for name in ATTRIBUTES},
    **{name: BOUNDARIES + "geometry/" + name for name in GEOMETRY},
}
META = {
    "source": "ma_menps",
    "country_iso3": "MAR",
    "name": "MENPS school directories, July 2026",
    "publisher": "Ministère de l’Éducation nationale, du Préscolaire et des Sports, Maroc",
    "url": DATA + "liste-des-etablissements-prives-2023",
    "download_urls": list(DOWNLOADS.values()),
    "licence": "ODbL 1.0",
    "licence_url": "https://opendatacommons.org/licenses/odbl/1-0/",
    "reference_year": 2026,
    "kind": "type_only",
    "coverage": "schools with a uniquely linked commune",
    "notes": ("Four July 2026 state and private lists. Commune labels are joined to HCP codes in Communes du Maroc, "
              "with arrondissement entries indexed under their parent commune. Polygon source: OpenStreetMap "
              "contributors via Communes du Maroc (ODbL). Private rows have no grade-level field."),
}
GENERIC = {"ecole", "groupe", "scolaire", "college", "lycee", "institution", "etablissement",
           "primaire", "secondaire", "qualifiant", "collegial", "prive", "privee", "gs", "lc", "lq",
           "مدرسة", "مؤسسة", "مجموعة", "مدارس", "ثانوية", "اعدادية", "التاهيلية", "الاعدادية", "الابتدائية"}
PRESCHOOL = {"maternelle", "creche", "garderie", "prescolaire", "kindergarten", "روض", "روضة"}
SCHOOL_LEVEL = {"primaire", "secondaire", "college", "lycee", "ابتدائي", "ابتدائية", "ثانوية", "اعدادية"}
LEVELS = {"primary": "primary", "collegial": "secondary", "qualifiant": "secondary", "private": "unknown"}
# Register labels that differ from the HCP labels for the same municipality or arrondissement.
REGION_ALIASES = {"eddakhlaouededdahab": "dakhlaouededdahab"}
COMMUNE_ALIASES = {
    ("01", "tangermedina"): "medina",
    ("01", "charfmghogha"): "mghogha",
    ("01", "charfsouani"): "souani",
    ("03", "imouzzerkandar"): "immouzzerkandar",
    ("06", "elmaarif"): "maarif",
    ("06", "assoukhourassawda"): "asoukhourassawda",
    ("07", "elkelaadessraghna"): "kelaatsraghna",
    ("09", "ouadessafa"): "ouedessafa",
}


def fetch(refresh):
    for name, url in DOWNLOADS.items():
        common.fetch(url, raw_dir(META) / name, refresh=refresh, note=META["name"])
    _boundaries.cache_clear()


def _json(filename):
    return json.loads((raw_dir(META) / filename).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _boundaries():
    features = [feature for name in GEOMETRY for feature in _json(name)["features"]
                if feature["properties"]["type"] in {"urban", "rural"} and feature["geometry"]]
    return polygon_index(features, "code")


def admin_codes(lat, lon):
    return codes_at(*_boundaries(), lat, lon)


def normalize(name):
    return " ".join(word for word in words(name) if word not in GENERIC)


def _place_key(name):
    return "".join(words(name))


def _places():
    regions = {_place_key(r["name"]["fr"]): r["code"] for r in _json("regions.json")}
    provinces = {p["code"]: _place_key(p["name"]["fr"]) for p in _json("provinces.json")}
    communes = {c["code"]: c for c in _json("communes.json")}
    index = defaultdict(set)
    for item in (*communes.values(), *_json("arrondissements.json")):
        code = item.get("communeCode", item["code"])
        parent = communes[code]["parents"]
        index[parent["region"], _place_key(item["name"]["fr"])].add((code, provinces[parent["province"]]))
    return regions, index


def _commune(regions, index, region, province, commune):
    region_key = _place_key(region)
    region = regions.get(REGION_ALIASES.get(region_key, region_key))
    name = _place_key(str(commune or "").split("(", 1)[0])
    matches = index.get((region, COMMUNE_ALIASES.get((region, name), name)), set())
    if len(matches) > 1:
        province_key = _place_key(str(province or "").split(":", 1)[-1])
        matches = {pair for pair in matches if pair[1] == province_key}
    return next(iter(matches))[0] if len(matches) == 1 else None


def build(log):
    regions, index = _places()
    boundary_codes = set(_boundaries()[1])
    seen = set()

    def rows():
        for file_type, level in LEVELS.items():
            workbook = openpyxl.load_workbook(raw_dir(META) / f"{file_type}-2026.xlsx",
                                              read_only=True, data_only=True)
            try:
                records = workbook.worksheets[0].iter_rows(max_col=7, values_only=True)
                assert next(records) == ("NOM_ETABL", "NOM_ETABA", "AdresseL", "AdresseA", "LL_COM", "LL_PROV", "LL_REG")
                for line, (latin, arabic, address, address_ar, commune, province, region) in enumerate(records, 2):
                    sid = f"{file_type}:{line}"
                    sector = "private" if file_type == "private" else "public"
                    labels = set(words(latin)) | set(words(arabic))
                    if sector == "private" and labels & PRESCHOOL and not labels & SCHOOL_LEVEL:
                        log.add(META["source"], sid, "register_out_of_scope", "explicit preschool listing")
                        continue
                    code = _commune(regions, index, region, province, commune)
                    if code not in boundary_codes:
                        log.add(META["source"], sid, "register_no_matching_commune", f"{region} / {province} / {commune}")
                        continue
                    name = " ".join(str(latin or arabic or "").split())
                    address_key = _place_key(address or address_ar)
                    key = (code, name.casefold(), address_key, sector, level)
                    if address_key and key in seen:
                        log.add(META["source"], sid, "register_collapsed_to_site", name)
                        continue
                    seen.add(key)
                    yield sid, code, name, level, sector
            finally:
                workbook.close()

    return build_types(rows(), META, log)
