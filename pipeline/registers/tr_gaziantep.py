"""Turkey: Gaziantep Metropolitan Municipality's open education institutions API."""
from __future__ import annotations

import json
import re

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points
from registers.tr_konya import _fold

URL = "https://acikveriapi.gaziantep.bel.tr/api/OnemliYerler/EgitimKurumNoktalari"
FILE = "gaziantep-egitim-kurumlari-2026-12.json"
BBOX = (36.50, 38.20, 36.50, 37.85)

META = {
    "source": "tr_gaziantep",
    "country_iso3": "TUR",
    "name": "Eğitim Kurumları (Gaziantep Open Data API)",
    "publisher": "Gaziantep Büyükşehir Belediyesi",
    "url": "https://acikveri.gaziantep.bel.tr/dataset/egitim-kurumlari",
    "download_urls": [URL],
    "licence": "Gaziantep Açık Veri Lisansı",
    "licence_url": "https://acikveri.gaziantep.bel.tr/license",
    "reference_year": 2026,
    "coverage": "schools in Gaziantep, Kilis and Pazarcık (Kahramanmaraş)",
    "notes": ("The municipality's documented open API returns education POIs with categories and WGS84 "
              "coordinates across Gaziantep (six districts), Kilis and Pazarcık. Entrances (Girişi), "
              "preschools, universities, dormitories, driving schools and tutoring centres are dropped; "
              "no management or operating-status field is supplied."),
}

CATEGORY_LEVEL = {
    "Ilkokul": "primary",
    "Ortaokul": "secondary",
    "Lise": "secondary",
    "Kolej": "unknown",
}
POINT_RE = re.compile(r"^POINT\s*\(\s*([0-9.-]+)\s+([0-9.-]+)\s*\)$")
ENTRANCE_RE = re.compile(r"\bgirisi\b")
STAGE_RE = re.compile(r"\b(?:i{1,3}|[123])[.,]?\s*kademe\b")
SPECIAL_SCHOOL_RE = re.compile(r"ozel egitim.*(?:uygulama|meslek|okulu)")


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, tries=2, timeout=60,
                 note="Gaziantep EgitimKurumNoktalari API, December 2026 snapshot")


def _parse_point(wkt: str | None) -> tuple[float | None, float | None]:
    m = POINT_RE.match((wkt or "").strip())
    if not m:
        return None, None
    return float(m.group(2)), float(m.group(1))


def _dist_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    return (((lat1 - lat2) ** 2 + ((lon1 - lon2) * 0.8) ** 2) ** 0.5) * 111_000


def _special_stem(folded: str) -> str:
    stem = STAGE_RE.sub("", folded)
    stem = re.sub(r"\b(?:merkezi|okulu|is|mesleki|egitim|uygulama)\b", "", stem)
    return re.sub(r"[^a-z0-9]+", "", stem)


def build(log: DropLog) -> dict:
    source = META["source"]
    raw = "No management field"
    category = load_crosswalk(source)[raw]
    lon_min, lon_max, lat_min, lat_max = BBOX

    records = json.loads((raw_dir(META) / FILE).read_bytes())
    # Sort deterministically by integer id
    records.sort(key=lambda r: int(r["id"]))

    kept: list[dict] = []
    # Index for collapsing duplicate same-name/district/category points within 150 m
    seen_exact: dict[tuple[str, str, str], list[dict]] = {}
    # Index for collapsing multi-stage special education schools at the same site
    seen_special: dict[tuple[str, str], list[dict]] = {}

    for rec in records:
        sid = str(rec["id"])
        name = " ".join((rec.get("adi") or "").split())
        cat = (rec.get("kategori") or "").strip()
        folded = _fold(name)

        level = CATEGORY_LEVEL.get(cat)
        is_special = False
        if level is None:
            if cat == "Egitim Kurumlari/Diger" and SPECIAL_SCHOOL_RE.search(folded):
                level = "unknown"
                is_special = True
            else:
                log.add(source, sid, "register_out_of_scope", f"{cat}: {name}")
                continue

        turu = (rec.get("turu") or "").strip().lower()
        if turu == "giris" or ENTRANCE_RE.search(folded):
            log.add(source, sid, "register_collapsed_to_site", f"entrance: {name}")
            continue

        lat, lon = _parse_point(rec.get("koordinat"))
        if lat is None or lon is None or (lat, lon) == (0.0, 0.0):
            log.add(source, sid, "register_invalid_or_missing_coordinates", name)
            continue
        if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
            log.add(source, sid, "register_coordinates_outside_country", f"Outside coverage: {lat},{lon}")
            continue

        ilce = _fold((rec.get("ilce") or "").strip())
        if is_special:
            skey = (_special_stem(folded), ilce)
            prev = next((p for p in seen_special.get(skey, []) if _dist_m(lat, lon, p["lat"], p["lon"]) <= 250), None)
            if prev is not None:
                log.add(source, sid, "register_collapsed_to_site", prev["sid"])
                continue
            item = {"sid": sid, "name": name, "level": level, "lat": lat, "lon": lon}
            seen_special.setdefault(skey, []).append(item)
            kept.append(item)
            continue

        ekey = (re.sub(r"[^a-z0-9]+", "", folded), ilce, cat)
        prev = next((p for p in seen_exact.get(ekey, []) if _dist_m(lat, lon, p["lat"], p["lon"]) <= 150), None)
        if prev is not None:
            log.add(source, sid, "register_collapsed_to_site", prev["sid"])
            continue
        item = {"sid": sid, "name": name, "level": level, "lat": lat, "lon": lon}
        seen_exact.setdefault(ekey, []).append(item)
        kept.append(item)

    rows = [
        (source, r["sid"], META["country_iso3"], r["lat"], r["lon"], r["level"], raw,
         category["mgmt_type"], META["reference_year"], r["name"], category["group"])
        for r in kept
    ]
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
                level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)
        """)
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
