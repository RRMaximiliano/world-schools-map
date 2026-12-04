"""Turkey: Muğla Metropolitan Municipality's Kent Rehberi education POI layer."""
from __future__ import annotations

import json
import re

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points
from registers.tr_konya import _fold

URL = ("https://muglacbs.mugla.bel.tr/cbs/rest/services/POI/POI/MapServer/8/query"
       "?where=1%3D1&outFields=*&returnGeometry=true&outSR=4326&f=json")
FILE = "mugla-egitim-kurumlari-2026-12.json"
BBOX = (27.15, 29.75, 36.30, 37.65)

META = {
    "source": "tr_mugla",
    "country_iso3": "TUR",
    "name": "Kent Rehberi — Eğitim Kurumları (Muğla)",
    "publisher": "Muğla Büyükşehir Belediyesi",
    "url": "https://cbs.mugla.bel.tr/kentrehberi/",
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2023,
    "coverage": "partial schools in Muğla province (mainly Menteşe and neighbouring districts)",
    "notes": (
        "Undocumented endpoint: https://muglacbs.mugla.bel.tr/cbs/rest/services/POI/POI/MapServer/8/query "
        "(public ArcGIS MapServer behind Muğla Kent Rehberi, no login or key; 1 request, cached). "
        "Last edited November 2023. Covers 9 of Muğla's 13 districts (heavily concentrated in Menteşe; "
        "Fethiye, Dalaman, Datça and Seydikemer are absent). Universities, faculties, preschools, language "
        "and driving courses, tutoring centres, Halk Eğitim and offices are dropped; no management field is supplied."
    ),
}

NON_SCHOOL = re.compile(
    r"anaokul|kres|gunduz bakim|kids wonderland|universite|fakulte|\bmyo\b|yuksekokul|dekanlig|rektorlug|"
    r"ogrenci konsey|dil okul|dil ve kariyer|dil ve sanat|lisan kurs|surucu kurs|dershane|ozel ogretim kurs|"
    r"pegem|teklider akademi|cozum/\s*mugla akademi|gebe okulu|oyun terapisi|halk egitim|milli egitim"
)
PRIMARY = re.compile(r"\bilkokul(?:u)?\b")
SECONDARY = re.compile(r"\b(?:orta\s*okul(?:u)?|lise(?:si)?|mesleki ve teknik egitim merkezi|mesleki egitim merkezi)\b")
COMBINED = re.compile(r"ilkogretim okulu|yatili ilkogretim")
SPECIAL_OR_KOLEJ = re.compile(r"egitim uygulama okulu|\bkolej(?:i)?\b|\bakademi okullari\b|\bugur okullari\b")


def fetch(refresh: bool) -> None:
    common.fetch(
        URL,
        raw_dir(META) / FILE,
        refresh=refresh,
        tries=2,
        timeout=60,
        note="Muğla Kent Rehberi POI/MapServer/8 (Eğitim Kurumları), December 2026 snapshot",
    )


def _level(folded: str) -> str | None:
    if NON_SCHOOL.search(folded):
        return None
    has_p = bool(PRIMARY.search(folded))
    has_s = bool(SECONDARY.search(folded))
    if has_p and has_s:
        return "multiple"
    if has_p:
        return "primary"
    if has_s:
        return "secondary"
    if COMBINED.search(folded):
        return "multiple"
    if SPECIAL_OR_KOLEJ.search(folded):
        return "unknown"
    return None


def _dist_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    return (((lat1 - lat2) ** 2 + ((lon1 - lon2) * 0.8) ** 2) ** 0.5) * 111_000


def build(log: DropLog) -> dict:
    source = META["source"]
    raw = "No management field"
    category = load_crosswalk(source)[raw]
    lon_min, lon_max, lat_min, lat_max = BBOX

    payload = json.loads((raw_dir(META) / FILE).read_bytes())
    if payload.get("exceededTransferLimit"):
        raise ValueError(f"{source}: exceeded ArcGIS transfer limit; pagination required")
    features = payload.get("features", [])
    features.sort(key=lambda f: int(f["attributes"]["OBJECTID"]))

    kept: list[dict] = []
    seen: dict[tuple[str, str], list[dict]] = {}

    for feat in features:
        attrs = feat["attributes"]
        sid = str(int(attrs["OBJECTID"]))
        name = " ".join((attrs.get("adi") or "").split())
        folded = _fold(name)

        level = _level(folded)
        if level is None:
            log.add(source, sid, "register_out_of_scope", name)
            continue

        geom = feat.get("geometry") or {}
        lon, lat = geom.get("x"), geom.get("y")
        if lat is None or lon is None or (lat == 0 and lon == 0):
            log.add(source, sid, "register_invalid_or_missing_coordinates", name)
            continue
        if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
            log.add(source, sid, "register_coordinates_outside_country", f"Outside Muğla: {lat},{lon}")
            continue

        ilce = _fold((attrs.get("ilce") or "").strip())
        norm_key = (re.sub(r"[^a-z0-9]+", "", folded), ilce)
        prev = next((p for p in seen.get(norm_key, []) if _dist_m(lat, lon, p["lat"], p["lon"]) <= 150), None)
        if prev is not None:
            log.add(source, sid, "register_collapsed_to_site", prev["sid"])
            continue

        item = {"sid": sid, "name": name, "level": level, "lat": float(lat), "lon": float(lon)}
        seen.setdefault(norm_key, []).append(item)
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
