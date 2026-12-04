"""Turkey: the İzmir Metropolitan Municipality education facilities directory."""
from __future__ import annotations

import json
import re

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points
from registers.tr_konya import _fold

BASE = "https://openapi.izmir.bel.tr/api/ibb/cbs"
RESOURCES = ("ilkokullar", "ortaokullar", "liseler", "meslekliseleri", "engelliokullari", "kolejler", "sanatokullari")
BBOX = (26.18, 28.57, 37.79, 39.56)
META = {
    "source": "tr_izmir",
    "country_iso3": "TUR",
    "name": "Eğitim Kurumları",
    "publisher": "İzmir Büyükşehir Belediyesi",
    "url": "https://acikveri.bizizmir.com/tr/dataset/egitim-kurumlari",
    "download_urls": [f"{BASE}/{resource}" for resource in RESOURCES],
    "licence": "İzmir Metropolitan Municipality Open Data Licence (CC BY 4.0)",
    "licence_url": "https://acikveri.bizizmir.com/tr/license",
    "reference_year": 2026,
    "coverage": "İzmir province only, December 2026 API snapshot",
    "notes": ("The municipality's documented API gives school facilities with addresses and coordinates. "
              "Directory categories overlap and contain some non-school services. The API has no management "
              "or operating-status field."),
}

STAGE = re.compile(r"\b(?:i{1,3}|[123])[.,]?\s*kademe\b")
PRIMARY = re.compile(r"\bilkokul(?:u)?\b")
SECONDARY = re.compile(r"\b(?:ortaokul(?:u)?|ortaoukul|ortakulu|lise(?:si)?)\b")
NON_SCHOOL = re.compile(r"anaokul|rehabili?t|ogretmenevi|ogretmen evi|etut|cocuk (?:evi|kulubu|trafik)|"
                        r"arastirma merkezi|halk egitim|universite|\btest\b")
SPECIAL_SCHOOL = re.compile(r"ozel egitim.*(?:uygulama|meslek)|egitim uygulama (?:merkezi|okulu)")


def fetch(refresh: bool) -> None:
    for resource, url in zip(RESOURCES, META["download_urls"], strict=True):
        common.fetch(url, raw_dir(META) / f"{resource}-2026-12.json", refresh=refresh, tries=1, timeout=60,
                     note="İzmir open education facilities API, December 2026 snapshot")


def _level(name: str) -> str | None:
    if NON_SCHOOL.search(name):
        return None
    if PRIMARY.search(name):
        return "primary"
    if SECONDARY.search(name):
        return "secondary"
    if SPECIAL_SCHOOL.search(name) or re.search(r"\bkoleji\b", name):
        return "unknown"
    return None


def _site_key(name: str, row: dict, lat: float, lon: float) -> tuple:
    stem = STAGE.sub("", name)
    if SPECIAL_SCHOOL.search(stem):
        stem = re.sub(r"\b(?:merkezi|okulu|is)\b", "", stem)
    stem = re.sub(r"[^a-z0-9]+", "", stem)
    address = tuple(_fold(row[k] or "").strip() for k in ("ILCE", "MAHALLE", "YOL", "KAPINO"))
    return (stem, address) if all(address) else (stem, lat, lon)


def build(log: DropLog) -> dict:
    source = META["source"]
    raw = "No management field"
    category = load_crosswalk(source)[raw]
    lon_min, lon_max, lat_min, lat_max = BBOX
    sites = {}
    for resource in RESOURCES:
        payload = json.loads((raw_dir(META) / f"{resource}-2026-12.json").read_bytes())
        records = payload["onemliyer"]
        if len(records) != payload["kayit_sayisi"]:
            raise ValueError(f"{resource}: API did not return the full facility list")
        for index, record in enumerate(records, start=1):
            sid = f"{resource}:{index}"
            name = " ".join(record["ADI"].split())
            folded = _fold(name)
            level = _level(folded)
            if level is None:
                log.add(source, sid, "register_out_of_scope", name)
                continue
            lat, lon = record["ENLEM"], record["BOYLAM"]
            if lat is None or lon is None or (lat, lon) == (0, 0):
                log.add(source, sid, "register_invalid_or_missing_coordinates", name)
                continue
            if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
                log.add(source, sid, "register_coordinates_outside_country", f"Outside İzmir: {lat},{lon}")
                continue
            key = _site_key(folded, record, lat, lon)
            if key in sites:
                log.add(source, sid, "register_collapsed_to_site", sites[key][1])
                continue
            sites[key] = (source, sid, META["country_iso3"], lat, lon, level, raw, category["mgmt_type"],
                          META["reference_year"], name, category["group"])
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
                level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)
        """)
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", list(sites.values()))
        return write_points(con, "reg", META, log)
