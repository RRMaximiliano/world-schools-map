"""Mozambique's 2019 geocoded school inventory from Rede Nacional SIG."""
import json
import re
from urllib.parse import urlencode

import common
from registers import raw_dir
from registers._point_rows import build_points

LAYER = "https://www.mozgis.gov.mz/serverfederated/rest/services/Hosted/Ensino/FeatureServer/0"
PAGE_SIZE = 1000
OFFSETS = range(0, 13000, PAGE_SIZE)
META = {
    "source": "mz_minedh",
    "country_iso3": "MOZ",
    "name": "Estabelecimentos de ensino em Moçambique, 2019",
    "publisher": "Ministério da Educação e Desenvolvimento Humano via Rede Nacional SIG, Moçambique",
    "url": LAYER,
    "download_urls": [
        LAYER + "/query?" + urlencode({
            "where": "1=1", "outFields": "objectid_1,escola,codescola,ensino,nivel",
            "outSR": 4326, "orderByFields": "objectid_1", "resultOffset": offset,
            "resultRecordCount": PAGE_SIZE, "f": "geojson",
        })
        for offset in OFFSETS
    ],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2019,
    "coverage": "2019 Ministry inventory",
    "notes": ("The government's Rede Nacional SIG layer credits MINEDH and defines Ensino as the provider "
              "category. Identical rows for the same school code are collapsed. General and vocational schools "
              "with explicit school-level labels are retained."),
}
BBOX = (30.1, 41.0, -27.1, -10.3)
LEVELS = {
    "EP1": "primary", "EPC": "primary", "ES": "secondary", "ES1": "secondary", "ES2": "secondary",
    "EPC+ES": "multiple", "EPC+ES1": "multiple", "EP2+ES1": "multiple",
}
OTHER_PRIMARY = re.compile(r"^escola prim[áa]ria\b", re.IGNORECASE)
OTHER_SECONDARY = re.compile(
    r"^(escola (secund[áa]ria|t[ée]cnica|comercial|industrial)|instituto m[ée]dio)\b", re.IGNORECASE
)


def fetch(refresh):
    for offset, url in zip(OFFSETS, META["download_urls"], strict=True):
        common.fetch(url, raw_dir(META) / f"minedh-2019-{offset}.geojson", refresh=refresh, note=META["name"])


def _school_level(category, name):
    if category in LEVELS:
        return LEVELS[category]
    if category == "Outros":
        if OTHER_PRIMARY.match(name):
            return "primary"
        if OTHER_SECONDARY.match(name):
            return "secondary"
    return None


def build(log):
    def rows():
        seen = {}
        for offset in OFFSETS:
            page = json.loads((raw_dir(META) / f"minedh-2019-{offset}.geojson").read_text(encoding="utf-8"))
            features = page["features"]
            if offset == OFFSETS[-1]:
                assert not page.get("properties", {}).get("exceededTransferLimit"), "MOZ school query truncated"
            else:
                assert len(features) == PAGE_SIZE, f"MOZ school query incomplete at offset {offset}"
            for feature in features:
                school = feature["properties"]
                sid = str(school["codescola"] or f"fid:{school['objectid_1']}")
                name = " ".join((school["escola"] or "").split())
                category = (school["nivel"] or "").strip()
                sector = (school["ensino"] or "").strip()
                geometry = feature["geometry"]
                lon, lat = geometry["coordinates"][:2] if geometry else (None, None)
                record = (name, category, sector, lat, lon)
                if sid in seen:
                    assert seen[sid] == record, f"MOZ school code {sid} has conflicting records"
                    log.add(META["source"], school["objectid_1"], "register_collapsed_to_site", sid)
                    continue
                seen[sid] = record
                level = _school_level(category, name)
                if level is None:
                    log.add(META["source"], sid, "register_out_of_scope", f"{category}; {name}")
                    continue
                yield sid, name, level, sector, lat, lon

    return build_points(rows(), META, BBOX, log)
