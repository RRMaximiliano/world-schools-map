"""Burkina Faso: public primary schools (2016-2017) from Burkina Open Data Initiative via HDX, type-only by commune."""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
import json
import re
import unicodedata

import openpyxl

import common
from common import DropLog
from registers import raw_dir
from registers._municipal import build_types, codes_at, polygon_index, words

SCHOOLS = (
    "https://data.humdata.org/dataset/ab714c13-4030-41de-acf2-fbb7766ae59e/resource/"
    "4efe955d-2ddc-4eee-b101-f1242dd6ab30/download/liste-des-ecoles-primaires-publiques-du-burkina-en-2016_2017.xlsx"
)
BOUNDARIES = (
    "https://www.geoboundaries.org/data/snapshots/1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc/"
    "gbOpen/BFA/ADM3/geoBoundaries-BFA-ADM3.geojson"
)
FILE = "bfa_ecoles_primaires_publiques_2016_2017.xlsx"
GEOJSON = "geoBoundaries-BFA-ADM3.geojson"

META = {
    "source": "bf_mena",
    "country_iso3": "BFA",
    "public_only": True,   # lists public schools only, or mostly (see DECISIONS.md)
    "name": "Liste des écoles primaires publiques du Burkina Faso (2016-2017)",
    "publisher": "Burkina Open Data Initiative / Ministère de l'Éducation Nationale via HDX; boundaries geoBoundaries",
    "url": "https://data.humdata.org/dataset/liste-des-ecoles-primaires-publiques-en-2016-2017",
    "download_urls": [SCHOOLS, BOUNDARIES],
    "licence": "CC BY 4.0; boundaries Public Domain",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2017,
    "kind": "type_only",
    "coverage": "public primary schools (2016–17)",
    "notes": ("Official list of public primary schools by region, province and commune (11,101 rows; "
              "no coordinates; private and secondary schools absent). Joined type-only to Public Domain "
              "geoBoundaries ADM3 commune polygons."),
}

GENERIC = {
    "ecole", "ecoles", "primaire", "publique", "centre", "groupe", "scolaire", "ep", "epp",
    "de", "du", "des", "la", "le", "les",
}

# Verified spelling variants between the 2016-2017 list and geoBoundaries BFA ADM3.
COMMUNE_ALIASES = {
    "bakata": "bagata",
    "barsalogho": "barsalogo",
    "bomborokuy": "bomborokui",
    "bondokuy": "bondoukui",
    "boussoumakaya": "boussouma",
    "cassou": "kassou",
    "coalla": "koalla",
    "cominyanga": "kominyanga",
    "dokuy": "dokui",
    "gaongho": "gaongo",
    "godyr": "godyir",
    "gomponsom": "gompossom",
    "gounghin": "goughin",
    "kogho": "kogo",
    "kossouka": "koussouka",
    "kpuere": "kpere",
    "matiacoali": "matiakoali",
    "namisigma": "namissiguima",
    "nargreongo": "nagreongo",
    "nassere": "nasre",
    "niangoloko": "niangologo",
    "niaogho": "niago",
    "ouindigui": "ouendigui",
    "ourgoumanega": "ourgoumanga",
    "oursy": "oursi",
    "ramongho": "ramongo",
    "samogohiri": "samogoyiri",
    "sindo": "sindou",
    "solle": "sole",
    "tambaga": "tambarga",
    "tankougounadie": "tankogounadie",
    "toeghin": "toeghen",
    "yalgo": "yalogo",
    "zeguedeguin": "zeguedeguen",
}


def _key(s: str) -> str:
    t = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\b(commune|urbaine|rurale|arrondissement)\b", " ", t)
    return re.sub(r"[^a-z0-9]+", "", t)


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(SCHOOLS, d / FILE, refresh=refresh, note=META["name"])
    common.fetch(BOUNDARIES, d / GEOJSON, refresh=refresh, note="Burkina Faso geoBoundaries ADM3 communes")
    _boundaries.cache_clear()


@lru_cache(maxsize=1)
def _boundaries():
    gj = json.loads((raw_dir(META) / GEOJSON).read_text(encoding="utf-8"))
    feats = gj["features"]
    tree, codes = polygon_index(feats, "shapeID")
    by_name = defaultdict(set)
    for f in feats:
        p = f["properties"]
        by_name[_key(p["shapeName"])].add(str(p["shapeID"]))
    unique_name = {k: next(iter(v)) for k, v in by_name.items() if len(v) == 1}
    return tree, codes, unique_name, set(codes.tolist())


def admin_codes(lat, lon):
    tree, codes, *_ = _boundaries()
    return codes_at(tree, codes, lat, lon)


def normalize(name: str) -> str:
    return " ".join(w for w in words(name) if w not in GENERIC)


def build(log: DropLog) -> dict:
    src = META["source"]
    _, _, unique_name, valid_codes = _boundaries()
    wb = openpyxl.load_workbook(raw_dir(META) / FILE, read_only=True, data_only=True)
    try:
        ws = wb["Feuil1"]
        it = ws.iter_rows(min_row=3, max_col=5, values_only=True)
        header = next(it)
        assert header[2] == "commune" and header[4] == "Etablissement"
        raw_rows = list(it)
    finally:
        wb.close()

    def rows():
        seen = set()
        for idx, row in enumerate(raw_rows, start=4):
            name = " ".join(str(row[4] or "").split())
            if not name:
                continue
            sid = f"row:{idx}"
            com_k = _key(row[2])
            com_k = COMMUNE_ALIASES.get(com_k, com_k)
            code = unique_name.get(com_k)
            if not code or code not in valid_codes:
                log.add(src, sid, "register_no_matching_commune", f"{row[1]}/{row[2]}")
                continue
            key = (code, name.casefold())
            if key in seen:
                log.add(src, sid, "register_collapsed_to_site", name)
                continue
            seen.add(key)
            yield sid, code, name, "primary", "Public primary"

    return build_types(rows(), META, log)
