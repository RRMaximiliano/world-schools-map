"""Ghana: official MoE EMIS school directory from the PMDV Dashboard API, type-only by district."""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
import json
import re
import unicodedata
from zipfile import ZipFile

import common
from common import DropLog
from registers import raw_dir
from registers._municipal import build_types, codes_at, polygon_index, words

SCHOOLS_URL = "https://moedatadashboard.com/api/schools?limit=ALL"
DISTRICTS_URL = "https://moedatadashboard.com/api/locations?source=D"
BOUNDARIES_URL = (
    "https://data.humdata.org/dataset/dc4c17cf-59d9-478c-b2b7-acd889241194/resource/"
    "c8d647a7-f396-4108-9fe4-cf7b31731a73/download/gha_admin_boundaries.geojson.zip"
)
SCHOOLS_FILE = "gha-moe-schools-2026.json"
DISTRICTS_FILE = "gha-moe-districts-2026.json"
BOUNDARIES_FILE = "gha_admin_boundaries.geojson.zip"

META = {
    "source": "gh_moe",
    "country_iso3": "GHA",
    "name": "Ghana Ministry of Education EMIS Schools Directory (PMDV Dashboard API)",
    "publisher": "Ministry of Education, Ghana; boundaries OCHA COD-AB via HDX",
    "url": "https://moedatadashboard.com/api_documentation",
    "download_urls": [SCHOOLS_URL, DISTRICTS_URL, BOUNDARIES_URL],
    "licence": "Not stated; boundaries CC BY-IGO",
    "licence_url": None,
    "reference_year": 2025,
    "kind": "type_only",
    "coverage": "schools in 260 of 261 districts (Guan district absent from 2021 COD-AB boundaries)",
    "notes": ("Documented public API (GET /api/schools?limit=ALL and GET /api/locations?source=D) of the "
              "Ghana Ministry of Education PMDV Dashboard. Has no coordinates (position is null across all "
              "MSRC records); joined type-only to OCHA COD-AB ADM2 districts. Pre-primary-only units "
              "(CRECHE_NURSERY / KINDERGATEN only) are dropped."),
}

PRE_ONLY = {"CRECHE_NURSERY", "KINDERGATEN"}
GENERIC = {
    "school", "schools", "primary", "junior", "senior", "high", "basic", "shs", "jhs", "kg",
    "d", "a", "da", "r", "c", "rc", "m", "a", "ma", "presby", "methodist", "anglican", "catholic",
    "islamic", "sda", "international", "preparatory", "academy", "complex", "college", "technical",
    "vocational", "institute", "model", "experimental", "memorial",
}

DISTRICT_ALIASES = {
    "accra": "GH0704",
    "adentan": "GH0707",
    "afadjatosouth": "GH1402",
    "afigyakwabre": "GH0206",
    "akrofuom": "GH0201",
    "akuapemnorth": "GH0604",
    "akuapemsouth": "GH0605",
    "akyemansa": "GH0606",
    "asenemansoakroso": "GH0607",
    "bolgatangaeast": "GH1204",
    "dormaacentral": "GH0305",
    "efutu": "GH0512",
    "ellembele": "GH1503",
    "kassenanankana": "GH1210",
    "kassenanankanawest": "GH1211",
    "lambussie": "GH1303",
    "lowermanyakrobo": "GH0624",
    "mamprugumoaduri": "GH0904",
    "sagnarigu": "GH0810",
    "sekonditakoradi": "GH1508",
    "sekyereaframplains": "GH0238",
    "twifoatimorkwa": "GH0519",
    "uppermanyakrobo": "GH0630",
    "wasaamenficentral": "GH1511",
    "wasaamenfieast": "GH1512",
    "wasaamenfiwest": "GH1513",
}


def _key(s: str) -> str:
    t = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\b(municipal|metropolitan|metropolis|metro|district)\b", " ", t)
    return re.sub(r"[^a-z0-9]+", "", t)


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(SCHOOLS_URL, d / SCHOOLS_FILE, refresh=refresh, note="Ghana MoE EMIS schools API")
    common.fetch(DISTRICTS_URL, d / DISTRICTS_FILE, refresh=refresh, note="Ghana MoE districts API")
    common.fetch(BOUNDARIES_URL, d / BOUNDARIES_FILE, refresh=refresh, note="Ghana OCHA COD-AB ADM2 districts")
    _boundaries.cache_clear()


@lru_cache(maxsize=1)
def _boundaries():
    with ZipFile(raw_dir(META) / BOUNDARIES_FILE) as zf:
        gj = json.loads(zf.read("gha_admin2.geojson"))
    feats = gj["features"]
    tree, codes = polygon_index(feats, "adm2_pcode")
    by_name = {_key(f["properties"]["adm2_name"]): str(f["properties"]["adm2_pcode"]) for f in feats}
    return tree, codes, by_name, set(codes.tolist())


def admin_codes(lat, lon):
    tree, codes, *_ = _boundaries()
    return codes_at(tree, codes, lat, lon)


def normalize(name: str) -> str:
    return " ".join(w for w in words(name) if w not in GENERIC)


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    _, _, by_name, valid_codes = _boundaries()

    districts_payload = json.loads((d / DISTRICTS_FILE).read_text(encoding="utf-8"))
    assert districts_payload.get("successful"), f"{src}: districts API failed"
    emis_to_pcode: dict[int, str] = {}
    for dist in districts_payload["data"]:
        try:
            emis_code = int(str(dist["emis_code"]).strip())
        except (ValueError, TypeError):
            continue
        k = _key(dist["name"])
        pcode = DISTRICT_ALIASES.get(k) or by_name.get(k)
        if pcode and pcode in valid_codes:
            emis_to_pcode[emis_code] = pcode

    schools_payload = json.loads((d / SCHOOLS_FILE).read_text(encoding="utf-8"))
    assert schools_payload.get("successful"), f"{src}: schools API failed"

    def rows():
        seen = set()
        for item in sorted(schools_payload["data"], key=lambda x: (str(x.get("emis_school_code") or ""), x.get("id", 0))):
            sid = str(item.get("emis_school_code") or f"id:{item['id']}").strip()
            name = " ".join(str(item.get("name") or "").split())
            slevel = str(item.get("school_level") or "").strip().lower()
            blevel_raw = str(item.get("basic_level") or "").strip()
            if slevel in ("shs", "tvet"):
                level = "secondary"
            elif slevel == "basic":
                parts = {p.strip().upper() for p in blevel_raw.split(",") if p.strip()}
                if parts and parts <= PRE_ONLY:
                    log.add(src, sid, "register_out_of_scope", blevel_raw)
                    continue
                has_pri = "PRIMARY" in parts
                has_jhs = "JUNIOR_HIGH" in parts
                level = "multiple" if (has_pri and has_jhs) else "primary" if has_pri else "secondary" if has_jhs else "unknown"
            else:
                log.add(src, sid, "register_out_of_scope", f"school_level={slevel}")
                continue
            dcode = item.get("emis_district_code")
            pcode = emis_to_pcode.get(int(dcode)) if dcode is not None else None
            if not pcode:
                log.add(src, sid, "register_no_matching_district", str(dcode))
                continue
            raw_status = str(item.get("institution_status") or "").strip().lower()
            if not raw_status:
                log.add(src, sid, "register_missing_management", "")
                continue
            key = (pcode, name.casefold(), raw_status)
            if key in seen:
                log.add(src, sid, "register_collapsed_to_site", name)
                continue
            seen.add(key)
            yield sid, pcode, name, level, raw_status

    return build_types(rows(), META, log)
