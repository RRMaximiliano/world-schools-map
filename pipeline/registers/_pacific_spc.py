"""Pacific Community (SPC) school locations for twelve Pacific Island countries and territories.

Source: "Geographic mapping of school locations in the Pacific" on the Pacific Data Hub (SPC Statistics for
Development Division, from national EMIS, temporal coverage 2015; ODC-By 1.0). The catalogue answers scripted
requests with an HTTP 403 challenge, so the files were downloaded by hand on SNAPSHOT and mirrored unmodified on the
project's GitHub release MIRROR_TAG; fetch() downloads that copy and checks each file against SHA256 below. SPC's
support desk confirmed in December 2026 that republishing is fine under the licence conditions.

One thin module per country or territory (ck_spc, fj_spc, ...) calls metadata(), fetch() and build() here.
Papua New Guinea, Samoa and Vanuatu are in the same dataset but use their governments' own registers (pg_doe,
ws_semis, vu_moet), so their files are not mirrored.

Scope:
- Where a file has a level field (FSM, MHL, NIU, NRU, PLW), its pre-primary and college values are dropped.
- Elsewhere, names with an unambiguous pre-primary word (ECE, Kindy, Kindergarten, ...) are dropped as pre-primary
  units, and the few institutions named in NAMED_OUT_OF_SCOPE are dropped.
- Points at (0, 0) are dropped by write_points.
- Palau's file says where each point came from: points copied from OpenStreetMap ("OSM") or from Google Maps
  places ("G Maps") are dropped, and island-level positions ("Island loc") are kept and flagged.
- Records with the same name at the same coordinates are collapsed to one site.

Classification: only FSM ("School Typ"), MHL ("Authority"), NIU ("typ") and PLW ("type") record who runs a
school; the other files map every record to unknown through a one-row crosswalk.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata

import common
from registers import raw_dir
from registers._point_rows import build_points

SNAPSHOT = "2026-12-18"
CATALOGUE = "https://pacificdata.org/data/dataset/geographic-mapping-of-school-locations-in-the-pacific"
MIRROR_TAG = f"source-spc-schools-{SNAPSHOT}"
MIRROR = f"https://github.com/RRMaximiliano/world-schools-map/releases/download/{MIRROR_TAG}/"
NOT_RECORDED = "Not recorded"

SHA256 = {
    "cok": "a931a4a0d6f80daf691779e463104ac486346340f4f78d9af882f1d2e5012a2a",
    "fji": "7ff9f7d501e56e75a267f047e95055aa774640c2a22f6e75eda1058d79f1339b",
    "fsm": "01e031e90fc947cf698f5f9ee11e1883cc8890e329feda2b63a24c34d62beac3",
    "kir": "36fb1031e571c65fa36540e9ba482c79a1951f315edaa11f17d19ddfbabcc241",
    "mhl": "00c572bd9ec03ae6137ef4136103a92ee7c4fe723ef3e653069fc42c5643f285",
    "niu": "5ff7885e6f72d821d1d9c62b88cad2a12726ab58dcd7f25ff1e240508075505f",
    "nru": "73a17072bc92a6ded477e52b1db8160c7b89bbaeb79e9dae10f00581b9caa025",
    "plw": "ca6c01016a4881183209bcde3a739a401102000510c179eae698fbaaa2af64aa",
    "slb": "62fd6e1c779b34cc2151a1d43fb5b72f68a246ca4d627d2e86ef9742326cb00c",
    "tkl": "a3b773a7e862c3b048ab6ca4b8df087cb8258ef13b723cc9a67a69bb974c9382",
    "ton": "e5e718c7b4bb6a0bd38a7a6398a7f14e7f1655c996923a04a12c931ffeffc8bb",
    "tuv": "ce46cda34eb33ab30c190371680d5a7ed58a9fa43110d4995852068cecb68ce6",
}

# Level fields: value -> level, or (None, reason detail) to drop as out of scope.
OUT_PRE = "pre-primary"
OUT_POST = "post-secondary"
LEVEL_FIELDS = {
    "fsm": ("School Lev", {
        "Elementary": "primary", "Middle School": "secondary", "High School": "secondary", "Seconday": "secondary",
        "Elementary/High School": "multiple", "All grades": "multiple", "All Level": "multiple",
        "ECE": OUT_PRE, "College": OUT_POST,
    }),
    "mhl": ("Type", {"Primary": "primary", "Secondary": "secondary", "Kindergarten": OUT_PRE, "College": OUT_POST}),
    "niu": ("lvl", {"HS": "secondary", "Prim+ECE": "primary"}),
    "nru": ("Type", {"Prim": "primary", "Secondary": "secondary", "Special": "unknown", "ECCE": OUT_PRE}),
    "plw": ("lvl", {"elemen": "primary", "second": "secondary", "presch": OUT_PRE}),
}
MGMT_FIELDS = {"fsm": "School Typ", "mhl": "Authority", "niu": "typ", "plw": "type"}

# Unambiguous pre-primary words, applied to names in files without a level field (and to blank level values).
PRE_PRIMARY = re.compile(r"\b(?:ECE|ECCE|kindy|kindergarten|pre-?school|early childhood|nursery)\b", re.IGNORECASE)
# Institutions outside primary and secondary education, named one by one: training centres, a technical institute,
# a teachers' college, a community college and an early-intervention centre. Never a pattern on words such as
# "College", which most Pacific secondary schools use.
NAMED_OUT_OF_SCOPE = {
    "fji": {"The Early Intervention Centre": OUT_PRE},
    "kir": {"Marine Training Centre": OUT_POST, "Tarawa Technical Institute": OUT_POST,
            "Fisheries Training Centre": OUT_POST, "Kiribati Teachers College": OUT_POST},
    "plw": {"Palau Community College": OUT_POST},
}
# Palau's per-point location source.
EXCLUDED_LOCATION_SOURCES = {"OSM": "copied from OpenStreetMap", "G Maps": "copied from Google Maps places"}
APPROXIMATE_LOCATION_SOURCES = {"Island loc": "island-level position"}


def metadata(source: str, iso3: str, code: str, place: str, *, notes: str = "", reference_year: int = 2015) -> dict:
    return {
        "source": source,
        "country_iso3": iso3,
        "name": f"Geographic mapping of school locations in the Pacific — {place}",
        "publisher": "Pacific Community (SPC), Statistics for Development Division (national EMIS data)",
        "url": CATALOGUE,
        "download_urls": [f"{MIRROR}{code}_schoollocations_4326.geojson"],
        "licence": "ODC-By 1.0",
        "licence_url": "https://opendatacommons.org/licenses/by/1-0/",
        "reference_year": reference_year,
        "spc_code": code,
        "notes": (f"SPC's GeoJSON for {place}, downloaded by hand from the Pacific Data Hub on {SNAPSHOT} (the "
                  f"catalogue blocks scripted downloads) and mirrored unmodified on the project's {MIRROR_TAG} "
                  f"release. Schools were added to national EMIS in 2015. {notes}").strip(),
    }


def filename(meta: dict) -> str:
    return f"{meta['spc_code']}_schoollocations_4326.geojson"


def fetch(meta: dict, refresh: bool) -> None:
    path = common.fetch(meta["download_urls"][0], raw_dir(meta) / filename(meta), refresh=refresh,
                        note=f"SPC Pacific Data Hub school locations, hand-downloaded copy of {SNAPSHOT}")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != SHA256[meta["spc_code"]]:
        raise ValueError(f"{path.name}: checksum {digest} does not match the mirrored copy of {SNAPSHOT}")


def _clean(text) -> str:
    return " ".join(unicodedata.normalize("NFKC", str(text or "")).split())


def _inside(lon: float, lat: float, boxes) -> bool:
    return any(west <= lon <= east and south <= lat <= north for west, east, south, north in boxes)


def build(meta: dict, boxes, log) -> dict:
    """boxes: list of (west, east, south, north); several where a country spans the antimeridian."""
    source, code = meta["source"], meta["spc_code"]
    features = json.loads((raw_dir(meta) / filename(meta)).read_text(encoding="utf-8"))["features"]
    level_field, levels = LEVEL_FIELDS.get(code, (None, {}))
    mgmt_field = MGMT_FIELDS.get(code)
    named_out = NAMED_OUT_OF_SCOPE.get(code, {})
    unmapped_levels = {}
    seen = {}

    def rows():
        for index, feature in enumerate(features, start=1):
            props = feature["properties"] or {}
            sid = _clean(props.get("Sch id") or props.get("id") or f"{code}-{index:04d}")
            name = _clean(props.get("Name") or props.get("lib"))
            lon, lat = feature["geometry"]["coordinates"][:2]
            raw_level = _clean(props.get(level_field)) if level_field else ""
            level = levels.get(raw_level) if raw_level else None
            if raw_level and level is None:
                unmapped_levels[raw_level] = unmapped_levels.get(raw_level, 0) + 1
            if level in (OUT_PRE, OUT_POST):
                log.add(source, sid, "register_out_of_scope", f"{level} ({level_field}={raw_level}): {name}")
                continue
            if level is None and PRE_PRIMARY.search(name):
                log.add(source, sid, "register_out_of_scope", f"{OUT_PRE} (name): {name}")
                continue
            if name in named_out:
                log.add(source, sid, "register_out_of_scope", f"{named_out[name]} (named): {name}")
                continue
            location_source = _clean(props.get("source"))
            if location_source in EXCLUDED_LOCATION_SOURCES:
                log.add(source, sid, "register_excluded_location_source",
                        f"{EXCLUDED_LOCATION_SOURCES[location_source]}: {name}")
                continue
            if location_source in APPROXIMATE_LOCATION_SOURCES:
                log.add(source, sid, "register_approximate_coordinate_flag",
                        f"{APPROXIMATE_LOCATION_SOURCES[location_source]}: {name}")
            if (lon, lat) != (0, 0) and not _inside(lon, lat, boxes):
                log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
            key = (name.casefold(), round(lat, 6), round(lon, 6))
            if (lon, lat) != (0, 0) and key in seen:
                log.add(source, sid, "register_collapsed_to_site", f"Same name and point as {seen[key]}")
                continue
            seen[key] = sid
            raw_mgmt = _clean(props.get(mgmt_field)) if mgmt_field else ""
            yield sid, name, level or "unknown", raw_mgmt or NOT_RECORDED, lat, lon

    stats = build_points(rows(), meta, (-180, 180, -90, 90), log)
    for value, count in sorted(unmapped_levels.items()):
        log.add(source, value, "register_unmapped_level_value_flag", f"{count} records; level unknown")
    return stats
