"""Pakistan: PIE/AEPAM Punjab private & non-SED schools (2016), KP NMDs (2017) and Gilgit-Baltistan (2017)."""
from __future__ import annotations

import json
import time
from collections import defaultdict, Counter
from math import isfinite
from urllib.parse import urlencode

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

WEBMAP_URL = "https://www.pie.gov.pk/"
BASE = "https://services3.arcgis.com/t6lYS2Pmd8iVx1fy/arcgis/rest/services"
LAYERS = [
    ("punjab_private", f"{BASE}/pak_punjab_edu_inst_aepam/FeatureServer/1", 2000, 35, "FID"),
    ("kp_nmd", f"{BASE}/pak_kpnmd_edu_inst_aepam/FeatureServer/0", 2000, 5, "FID"),
    ("gb", f"{BASE}/pak_gb_edu_inst_aepam/FeatureServer/0", 2000, 3, "FID"),
]
OUT_FIELDS = "FID,Inst_ID,Name,Province,District,Sector,Level_,Year,X,Y"
BBOX = (60.80, 77.90, 23.55, 37.15)

LEVELS = {
    "Primary": "primary",
    "Middle": "secondary",
    "High": "secondary",
    "Higher Secondary": "secondary",
}

NON_FORMAL_SECTORS = {
    "Non Formal Basic Education (NFBE)",
    "NCHD",
    "BECS (Federal Government)",
}


def _page_url(service_url: str, oid_field: str, offset: int, page_size: int) -> str:
    params = urlencode({
        "where": "1=1",
        "outFields": OUT_FIELDS,
        "outSR": "4326",
        "resultOffset": offset,
        "resultRecordCount": page_size,
        "orderByFields": f"{oid_field} ASC",
        "f": "json",
    })
    return f"{service_url}/query?{params}"


META = {
    "source": "pk_aepam",
    "country_iso3": "PAK",
    "name": "Pakistan Education Institutions GIS (Punjab Private/Non-SED 2016, KP NMDs 2017, Gilgit-Baltistan 2017)",
    "publisher": "Pakistan Institute of Education (PIE / formerly AEPAM) with UN WFP",
    "url": WEBMAP_URL,
    "download_urls": [f"{url}/query" for _, url, _, _, _ in LAYERS],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2016,
    "coverage": "private schools in Punjab (2016), and schools in Khyber Pakhtunkhwa's merged districts and Gilgit-Baltistan (2017)",
    "notes": ("Official AEPAM/PIE ArcGIS FeatureServers linked from pie.gov.pk (hosted with UN WFP). "
              "Covers only the three non-overlapping layers omitted by pk_darbar: Punjab Private/Non-SED "
              "institutions (2016), Khyber Pakhtunkhwa Newly Merged Districts (formerly FATA, 2017), and "
              "Gilgit-Baltistan (2017). Non-formal basic education programmes (NFBE, NCHD, BECS) and degree "
              "colleges are dropped as out of scope. Coordinates shared by three or more schools (to 5 decimal "
              "places) are dropped as village/markaz placeholder points."),
}


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    for tag, service_url, page_size, max_pages, oid_field in LAYERS:
        for page in range(max_pages):
            offset = page * page_size
            path = directory / f"{tag}-p{page:02d}.json"
            if refresh or not path.exists():
                if page > 0:
                    time.sleep(0.5)
            common.fetch(_page_url(service_url, oid_field, offset, page_size), path,
                         refresh=refresh, tries=3, timeout=90,
                         note=f"PIE/AEPAM {tag} FeatureServer page {page}")
            payload = json.loads(path.read_bytes())
            features = payload.get("features", [])
            if not payload.get("exceededTransferLimit") and len(features) < page_size:
                break


def _all_features():
    directory = raw_dir(META)
    for tag, _, _, max_pages, _ in LAYERS:
        for page in range(max_pages):
            path = directory / f"{tag}-p{page:02d}.json"
            if not path.exists():
                break
            payload = json.loads(path.read_bytes())
            for feat in payload.get("features", []):
                yield tag, feat


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    lon_min, lon_max, lat_min, lat_max = BBOX

    candidates = []
    unmapped: Counter[str] = Counter()
    coord_counts: Counter[tuple[float, float]] = Counter()
    coord_names: dict = defaultdict(set)
    for tag, feat in _all_features():
        a = feat["attributes"]
        fid = a.get("FID")
        inst_id = a.get("Inst_ID")
        sid = f"{tag}:{inst_id}" if inst_id not in (None, "", 0) else f"{tag}:fid:{fid}"

        sector = (a.get("Sector") or "").strip()
        if sector in NON_FORMAL_SECTORS:
            log.add(source, sid, "register_out_of_scope", f"non-formal sector: {sector}")
            continue

        lvl_raw = (a.get("Level_") or "").strip()
        level = LEVELS.get(lvl_raw)
        if level is None:
            log.add(source, sid, "register_out_of_scope", f"level: {lvl_raw}")
            continue

        name = " ".join((a.get("Name") or "").split())
        geom = feat.get("geometry") or {}
        lon = geom.get("x")
        lat = geom.get("y")
        if lat is None or lon is None or not isfinite(lat) or not isfinite(lon) or (abs(lat) < 1e-6 and abs(lon) < 1e-6):
            log.add(source, sid, "register_invalid_or_missing_coordinates", f"{lat},{lon}")
            continue
        if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
            log.add(source, sid, "register_coordinates_outside_country", f"Outside Pakistan: {lat},{lon}")
            continue

        pt = (round(float(lat), 5), round(float(lon), 5))
        coord_counts[pt] += 1
        coord_names[pt].add(" ".join((name or sid).casefold().split()))
        candidates.append((sid, float(lat), float(lon), pt, level, sector, a.get("Year"), name or None))

    rows = []
    for sid, lat, lon, pt, level, sector, yr, name in candidates:
        # A point shared by three or more differently named schools is a placeholder (a village or chak centroid);
        # rows of one school at one point are not.
        n_shared = len(coord_names[pt])
        if n_shared >= 3:
            log.add(source, sid, "register_reused_coordinates", f"{n_shared} differently named schools at {pt[0]},{pt[1]}")
            continue
        if n_shared == 2:
            log.add(source, sid, "register_shared_coordinates_flag", f"{pt[0]},{pt[1]}")

        category = crosswalk.get(sector)
        if category is None:
            unmapped[sector] += 1
            category = {"mgmt_type": "unknown", "group": "unknown"}

        year = int(yr) if yr not in (None, "", 0) else META["reference_year"]
        rows.append((source, sid, META["country_iso3"], lat, lon, level, sector,
                     category["mgmt_type"], year, name, category["group"]))

    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} schools")

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
                level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)
        """)
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
