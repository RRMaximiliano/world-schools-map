"""Indonesia: BIG National Gazetteer (Gasetir RI 2023) school points on Java outside existing local registers."""
from __future__ import annotations

import json
import time
from collections import Counter
from math import isfinite
from urllib.parse import urlencode

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

BASE = "https://geoservices.big.go.id/rbi/rest/services/TOPONIMI"
SERVICES = [
    ("p1", f"{BASE}/Gasetir_RI_2023_Penetapan_1/MapServer/0"),
    ("p2", f"{BASE}/Gasetir_RI_2023_Penetapan_2/MapServer/0"),
]
WHERE = (
    "FTYPE IN ('Pendidikan Dasar','Pendidikan Menengah Pertama',"
    "'Pendidikan Menengah Umum','Pendidikan Khusus') AND STATUS = 'Terima'"
)
OUT_FIELDS = "OBJECTID,ID_TOPONIM,NAMMAP,FTYPE,KOORDX,KOORDY"
PAGE_SIZE = 1000
MAX_PAGES = 10

# Restrict to Java so there is zero overlap with id_big_rbi (outer islands)
JAVA_BBOX = (105.00, 114.65, -8.90, -5.80)

# Areas already covered by higher-coverage local registers with management fields
EXCLUDED_ALL = [
    ("id_jakarta", (106.38, 107.08, -6.40, -5.13)),
    ("id_jateng_diy", (108.50, 111.80, -8.35, -5.65)),
    ("id_garut", (107.37, 108.34, -7.75, -6.85)),
]
EAST_JAVA_BBOX = (110.85, 116.36, -8.90, -4.90)

LEVELS = {
    "Pendidikan Dasar": "primary",
    "Pendidikan Menengah Pertama": "secondary",
    "Pendidikan Menengah Umum": "secondary",
    "Pendidikan Khusus": "unknown",
}

META = {
    "source": "id_big_gasetir",
    "country_iso3": "IDN",
    "name": "Gasetir Republik Indonesia 2023 (Penetapan 1 & 2) — Pendidikan, Java uncovered areas",
    "publisher": "Badan Informasi Geospasial (BIG)",
    "url": "https://geoservices.big.go.id/rbi/rest/services/TOPONIMI",
    "download_urls": [f"{svc}/query" for _, svc in SERVICES],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2023,
    "coverage": "gazetteer school points (incl. madrasahs) on Java outside Jakarta, Central Java, DIY, Garut and East Java upper secondary",
    "notes": ("Official 2023 National Gazetteer (Gasetir RI) verified education points (STATUS='Terima'). "
              "Restricted strictly to Java outside DKI Jakarta, Central Java, D.I. Yogyakarta, Garut "
              "(all levels) and East Java upper secondary schools (id_jatim), and excluding outer islands "
              "(id_big_rbi), so it duplicates no other Indonesian module. Locations only (no management field)."),
}


def _page_url(svc: str, offset: int) -> str:
    return f"{svc}/query?" + urlencode({
        "where": WHERE,
        "outFields": OUT_FIELDS,
        "resultOffset": offset,
        "resultRecordCount": PAGE_SIZE,
        "orderByFields": "OBJECTID ASC",
        "f": "json",
    })


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    for tag, svc in SERVICES:
        for page in range(MAX_PAGES):
            path = directory / f"gasetir-2023-{tag}-p{page}.json"
            if refresh or not path.exists():
                if page > 0:
                    time.sleep(0.5)
            common.fetch(_page_url(svc, page * PAGE_SIZE), path, refresh=refresh, tries=3, timeout=60,
                         note=f"BIG Gasetir RI 2023 {tag} page {page}")
            payload = json.loads(path.read_bytes())
            feats = payload.get("features", [])
            if not payload.get("exceededTransferLimit") and len(feats) < PAGE_SIZE:
                break


def build(log: DropLog) -> dict:
    source = META["source"]
    raw_mgmt = "No management field"
    category = load_crosswalk(source)[raw_mgmt]
    j_lon0, j_lon1, j_lat0, j_lat1 = JAVA_BBOX
    ej_lon0, ej_lon1, ej_lat0, ej_lat1 = EAST_JAVA_BBOX
    directory = raw_dir(META)

    candidates = []
    coord_counts: Counter[tuple[float, float]] = Counter()
    for tag, _ in SERVICES:
        for page in range(MAX_PAGES):
            path = directory / f"gasetir-2023-{tag}-p{page}.json"
            if not path.exists():
                break
            payload = json.loads(path.read_bytes())
            for feat in payload.get("features", []):
                a = feat["attributes"]
                tid = a.get("ID_TOPONIM")
                sid = str(int(tid)) if tid is not None else f"{tag}:{a['OBJECTID']}"
                ftype = (a.get("FTYPE") or "").strip()
                level = LEVELS.get(ftype)
                if level is None:
                    log.add(source, sid, "register_out_of_scope", ftype)
                    continue
                name = " ".join(str(a.get("NAMMAP") or "").split())
                lon, lat = a.get("KOORDX"), a.get("KOORDY")
                if lat is None or lon is None or not isfinite(lat) or not isfinite(lon) or (abs(lat) < 1e-6 and abs(lon) < 1e-6):
                    log.add(source, sid, "register_invalid_or_missing_coordinates", f"{lat},{lon}")
                    continue
                if not (j_lon0 <= lon <= j_lon1 and j_lat0 <= lat <= j_lat1):
                    log.add(source, sid, "register_outside_target_region", f"Non-Java: {lat},{lon}")
                    continue
                covered = None
                for area, (x0, x1, y0, y1) in EXCLUDED_ALL:
                    if x0 <= lon <= x1 and y0 <= lat <= y1:
                        covered = area
                        break
                if covered:
                    log.add(source, sid, "register_covered_by_local_register", covered)
                    continue
                if ftype == "Pendidikan Menengah Umum" and ej_lon0 <= lon <= ej_lon1 and ej_lat0 <= lat <= ej_lat1:
                    log.add(source, sid, "register_covered_by_local_register", "id_jatim")
                    continue
                pt = (round(float(lat), 5), round(float(lon), 5))
                coord_counts[pt] += 1
                candidates.append((sid, float(lat), float(lon), pt, level, name or None))

    rows = []
    for sid, lat, lon, pt, level, name in candidates:
        if coord_counts[pt] >= 3:
            log.add(source, sid, "register_reused_coordinates", f"{coord_counts[pt]} records at {pt[0]},{pt[1]}")
            continue
        rows.append((source, sid, META["country_iso3"], lat, lon, level, raw_mgmt,
                     category["mgmt_type"], META["reference_year"], name, category["group"]))

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
                level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)
        """)
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
