"""Indonesia: madrasahs in the Ministry of Public Works' rehabilitation map."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from math import isfinite

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points
from registers._indonesia import LEVELS
from registers.id_big_gasetir import JAVA_BBOX

MAP = "https://djps.pu.go.id/program/peta-sebaran-strategis"
URL = "https://djps.pu.go.id/assets/geojson/Big_Data_Infras_PS_public.geojson"
FILE = "djps-infrastructure-2026-12.geojson"
FORMS = {"MI", "MTs", "MA"}
AREAS = {
    "Sumatera Utara": (96.5, 100.7, -0.8, 4.5),
    "Sumatera Barat": (98.5, 102.1, -3.7, 1.2),
    "Sumatera Selatan": (101.6, 106.3, -5.2, -1.4),
    "Bengkulu": (100.9, 104.0, -5.6, -2.0),
    "Bali": (114.4, 115.8, -9.0, -8.0),
    "Nusa Tenggara Barat": (115.7, 119.5, -9.4, -7.7),
    "Nusa Tenggara Timur": (118.8, 125.2, -11.1, -7.5),
    "Maluku": (125.4, 135.2, -8.5, -2.1),
    "Maluku Utara": (123.9, 129.5, -2.6, 3.0),
}
# The Riau–Jambi RBI packet also reaches across both neighboring province boundaries.
RBI_BORDER_DISTRICTS = {
    "dharmasraya", "lima puluh koto", "lima puluh kota", "pasaman", "sijunjung",
    "padang lawas", "padang lawas utara",
}
META = {
    "source": "id_djps",
    "country_iso3": "IDN",
    "name": "PHTC Madrasah rehabilitation sites (2026 map)",
    "publisher": "Direktorat Jenderal Prasarana Strategis, Kementerian Pekerjaan Umum",
    "url": MAP,
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": ("PHTC rehabilitation sites in North, West and South Sumatra, Bengkulu, Bali outside the BIG "
                 "Java envelope, West and East Nusa Tenggara, Maluku and North Maluku"),
    "notes": (f"Undocumented endpoint: {URL}, the public DJPS map's GeoJSON snapshot. "
              "PHTC records identify existing MI, MTs and MA schools selected for rehabilitation. "
              "Negeri/Swasta reports sector, with no operator or private funding details. "
              "Java, the BIG gazetteer's full Java envelope, provinces covered by RBI and districts "
              "where the Riau–Jambi packet crosses into North or West Sumatra are excluded."),
}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, tries=1, timeout=60,
                 note="DJPS public strategic infrastructure map snapshot, December 2026")


def _within(lon: float, lat: float, bbox: tuple) -> bool:
    lon_min, lon_max, lat_min, lat_max = bbox
    return lon_min <= lon <= lon_max and lat_min <= lat <= lat_max


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    features = json.loads((raw_dir(META) / FILE).read_bytes())["features"]
    sites = defaultdict(list)
    unmapped: Counter[str] = Counter()
    for index, feature in enumerate(features, start=1):
        props = feature["properties"]
        school_id = str(props["npsn"] or "")
        sid = school_id or f"feature:{index}"
        form = props["jenjang"]
        if props["JNS_INF"] != "PHTC Madrasah" or form not in FORMS:
            log.add(source, sid, "register_out_of_scope", f"{props['JNS_INF']} / {form}")
            continue
        province = props["prov"]
        if province not in AREAS:
            log.add(source, sid, "register_outside_target_region", province)
            continue
        if props["kota_kab"].strip().casefold() in RBI_BORDER_DISTRICTS:
            log.add(source, sid, "register_covered_by_local_register", "id_big_rbi")
            continue
        if not school_id:
            log.add(source, sid, "register_missing_school_id", props["nama_obj"])
            continue
        geometry = feature["geometry"] or {}
        if geometry.get("type") != "Point":
            log.add(source, sid, "register_invalid_or_missing_coordinates", str(geometry.get("type")))
            continue
        lon, lat = geometry["coordinates"]
        if not (isfinite(lon) and isfinite(lat)) or (lon, lat) == (0, 0):
            log.add(source, sid, "register_invalid_or_missing_coordinates", f"{lat},{lon}")
            continue
        # Ten projects across several provinces share one point near Jakarta.
        if (round(lon, 6), round(lat, 6)) == (106.824984, -6.351963):
            log.add(source, sid, "register_placeholder_coordinates", f"{lat},{lon}")
            continue
        if not _within(lon, lat, AREAS[province]):
            log.add(source, sid, "register_coordinates_outside_country", f"Outside {province}: {lat},{lon}")
            continue
        if _within(lon, lat, JAVA_BBOX):
            log.add(source, sid, "register_covered_by_local_register", "id_big_gasetir")
            continue
        name = " ".join(props["nama_obj"].split())
        locality = (province, props["kota_kab"], props["kec"], props["des_kel"])
        sites[lon, lat].append((sid, name, LEVELS[form], props["status"], locality))

    rows = []
    for (lon, lat), records in sites.items():
        records.sort()
        if len({record[4] for record in records}) > 1:
            for sid, _, _, _, _ in records:
                log.add(source, sid, "register_placeholder_coordinates", f"Distinct localities at {lat},{lon}")
            continue
        sid = records[0][0]
        levels = {record[2] for record in records}
        level = levels.pop() if len(levels) == 1 else "multiple"
        raw_values = {record[3] for record in records}
        raw = raw_values.pop() if len(raw_values) == 1 else "Mixed sectors"
        category = crosswalk.get(raw)
        if category is None:
            unmapped[raw] += 1
            category = {"mgmt_type": "unknown", "group": "unknown"}
        for duplicate, _, _, _, _ in records[1:]:
            log.add(source, duplicate, "register_collapsed_to_site", sid)
        name = " / ".join(dict.fromkeys(record[1] for record in records))
        rows.append({"source_id": sid, "name": name, "lat": lat, "lon": lon, "level": level,
                     "mgmt_type_raw": raw, "mgmt_type": category["mgmt_type"], "group": category["group"]})

    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} sites")
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg AS
            SELECT *, ? AS source, ? AS country_iso3, ?::INTEGER AS year
            FROM (SELECT unnest(?::STRUCT(source_id VARCHAR, name VARCHAR, lat DOUBLE, lon DOUBLE,
                level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, "group" VARCHAR)[], recursive := true))
        """, [source, META["country_iso3"], META["reference_year"], rows])
        return write_points(con, "reg", META, log)
