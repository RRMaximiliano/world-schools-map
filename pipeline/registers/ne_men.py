"""Niger: primary schools (2021-2022) from the Ministry of National Education via HDX, type-only by commune."""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
import json
import re
import unicodedata
from zipfile import ZipFile

import openpyxl

import common
from common import DropLog
from registers import raw_dir
from registers._municipal import build_types, codes_at, polygon_index, words

SCHOOLS = (
    "https://data.humdata.org/dataset/e8dbdabf-ee26-498b-b408-65d0956a935b/resource/"
    "7680329f-7abf-462d-b349-61ffd81f1dac/download/ner_-liste_etablissements-du-niger.xlsx"
)
BOUNDARIES = (
    "https://data.humdata.org/dataset/c0e0998c-b45a-4aea-ac06-c1de1d94e596/resource/"
    "52a76bdf-7c22-43d4-9e2d-bad40351007c/download/ner_admin_boundaries.geojson.zip"
)
FILE = "ner_liste_etablissements_2021_2022.xlsx"
ZIP = "ner_admin_boundaries.geojson.zip"

META = {
    "source": "ne_men",
    "country_iso3": "NER",
    "name": "Niger: Base de Données des Établissements Scolaires (2021-2022)",
    "publisher": "Ministère de l'Éducation Nationale du Niger via OCHA HDX",
    "url": "https://data.humdata.org/dataset/niger-base-de-donnees-des-etablissements-scolaires",
    "download_urls": [SCHOOLS, BOUNDARIES],
    "licence": "CC BY 4.0; boundaries CC BY-IGO",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2022,
    "kind": "type_only",
    "coverage": "primary schools (Education de Base) in communes matched to OCHA COD-AB ADM3",
    "notes": ("Third-party copy: OCHA HDX workbook of the Ministry's 2021-2022 primary school census "
              "(17,975 rows; Traditionnel, Medersa and Spécialisé) with Public, Privé and Communautaire "
              "status. Has no coordinates; joined type-only to OCHA COD-AB ADM3 commune polygons."),
}

GENERIC = {
    "ecole", "ecoles", "primaire", "publique", "privee", "communautaire", "franco", "arabe",
    "medersa", "centre", "groupe", "scolaire", "ep", "epp", "efa", "de", "du", "des", "la", "le", "les",
}

# Verified spelling variants between the 2021-2022 MEN list and OCHA COD-AB ner_admin3.geojson.
COMMUNE_ALIASES = {
    ("aderbisanat", "adebissanat"): "NE001001001",
    ("ayorou", "ayorou"): "NE006002001",
    ("ayorou", "inattes"): "NE006002002",
    ("bouza", "allakeye"): "NE005004001",
    ("dakoro", "adjiekoria"): "NE004003001",
    ("dakoro", "birninlalle"): "NE004003004",
    ("dakoro", "roumbou"): "NE004003010",
    ("damagaramtakaya", "alberkaram"): "NE007002001",
    ("damagaramtakaya", "kagnawame"): "NE007002006",
    ("dosso", "farrey"): "NE003004002",
    ("dosso", "garankedeye"): "NE003004003",
    ("dungass", "mallaoua"): "NE007003004",
    ("goure", "alakos"): "NE007004001",
    ("iferouane", "tmia"): "NE001004002",
    ("kantche", "daoutche"): "NE007005002",
    ("kantche", "ichernaoua"): "NE007005004",
    ("kantche", "matameye"): "NE007005007",
    ("kantche", "tsouni"): "NE007005008",
    ("kollo", "dantchandou"): "NE006008002",
    ("madarounfa", "djirataoua"): "NE004006002",
    ("madarounfa", "serkiyama"): "NE004006006",
    ("magaria", "dantchio"): "NE007006002",
    ("magaria", "kouaya"): "NE007006003",
    ("mainesoroa", "foulateri"): "NE002004001",
    ("mainesoroa", "nguelbeyli"): "NE002004003",
    ("malbaza", "dogueraoua"): "NE005008001",
    ("maradiville", "maradi1"): "NE004007001",
    ("maradiville", "maradi2"): "NE004007002",
    ("maradiville", "maradi3"): "NE004007003",
    ("mayahi", "kanambakache"): "NE004008005",
    ("mayahi", "serkinhaoussa"): "NE004008007",
    ("mirriah", "dalakoleram"): "NE007007006",
    ("nguigmi", "kabelewa"): "NE002006001",
    ("ouallam", "dingazibanda"): "NE006009001",
    ("tahouadepartement", "afala"): "NE005009001",
    ("tahouadepartement", "takanamatt"): "NE005009005",
    ("tanout", "falenco"): "NE007009001",
    ("tera", "goroual"): "NE006011002",
    ("tessaoua", "baoudeta"): "NE004009001",
    ("tibiri", "tibiridogondoutchi"): "NE003008004",
    ("villedetahoua", "tahouacommune1"): "NE005013001",
    ("villedetahoua", "tahouacommune2"): "NE005013002",
}


def _key(s: str) -> str:
    t = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\b(commune|urbaine|rurale|arrondissement)\b", " ", t)
    return re.sub(r"[^a-z0-9]+", "", t)


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(SCHOOLS, d / FILE, refresh=refresh, note=META["name"])
    common.fetch(BOUNDARIES, d / ZIP, refresh=refresh, note="Niger OCHA COD-AB ADM3 communes")
    _boundaries.cache_clear()


@lru_cache(maxsize=1)
def _boundaries():
    with ZipFile(raw_dir(META) / ZIP) as zf:
        gj = json.loads(zf.read("ner_admin3.geojson"))
    feats = gj["features"]
    tree, codes = polygon_index(feats, "adm3_pcode")
    by_pair = {}
    by_commune = defaultdict(set)
    for f in feats:
        p = f["properties"]
        pc = str(p["adm3_pcode"])
        by_pair[(_key(p["adm2_name"]), _key(p["adm3_name"]))] = pc
        by_commune[_key(p["adm3_name"])].add(pc)
    unique_commune = {k: next(iter(v)) for k, v in by_commune.items() if len(v) == 1}
    return tree, codes, by_pair, unique_commune, set(codes.tolist())


def admin_codes(lat, lon):
    tree, codes, *_ = _boundaries()
    return codes_at(tree, codes, lat, lon)


def normalize(name: str) -> str:
    return " ".join(w for w in words(name) if w not in GENERIC)


def build(log: DropLog) -> dict:
    src = META["source"]
    _, _, by_pair, unique_commune, valid_codes = _boundaries()
    wb = openpyxl.load_workbook(raw_dir(META) / FILE, read_only=True, data_only=True)
    try:
        ws = wb["2021_2022"]
        it = ws.iter_rows(max_col=13, values_only=True)
        header = next(it)
        assert header[0] == "CODE_ADMINISTRATIF" and header[4] == "NOM_ETABLISSEMENT"
        next(it)  # HXL row
        raw_rows = list(it)
    finally:
        wb.close()

    def rows():
        seen = set()
        for idx, row in enumerate(raw_rows, start=3):
            name = " ".join(str(row[4] or "").split())
            if not name:
                continue
            sid = str(row[0] or f"row:{idx}").strip()
            dep_k, com_k = _key(row[2]), _key(row[3])
            code = COMMUNE_ALIASES.get((dep_k, com_k)) or by_pair.get((dep_k, com_k)) or unique_commune.get(com_k)
            if not code or code not in valid_codes:
                log.add(src, sid, "register_no_matching_commune", f"{row[2]}/{row[3]}")
                continue
            statut = " ".join(str(row[8] or "").split())
            key = (code, name.casefold(), statut.casefold())
            if key in seen:
                log.add(src, sid, "register_collapsed_to_site", name)
                continue
            seen.add(key)
            yield sid, code, name, "primary", statut

    return build_types(rows(), META, log)
