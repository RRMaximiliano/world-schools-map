"""Liberia: school locations from UNMEER / LISGIS / Ministry of Education inventory (2015)."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from urllib.parse import urlencode

import common
from common import DropLog
from registers import raw_dir
from registers._point_rows import build_points

LAYER = "https://services.arcgis.com/5T5nSi527N4F7luB/ArcGIS/rest/services/UNMEER_Liberia_IM_Schools_WebMappingApp/FeatureServer/0"
PAGE_SIZE = 2000
OFFSETS = range(0, 6000, PAGE_SIZE)

URLS = [
    LAYER + "/query?" + urlencode({
        "where": "1=1",
        "outFields": "OBJECTID,GlobalID,COUNTY,DISTRICT,F_COD,F_NAM,LEVEL_",
        "outSR": 4326,
        "orderByFields": "OBJECTID",
        "resultOffset": offset,
        "resultRecordCount": PAGE_SIZE,
        "f": "geojson",
    })
    for offset in OFFSETS
]

META = {
    "source": "lr_unmeer",
    "country_iso3": "LBR",
    "name": "Liberia Schools (UNMEER Information Management / MoE-LISGIS, 2015)",
    "publisher": "UNMEER / Liberia Ministry of Education and LISGIS (hosted on WHO/ER ArcGIS)",
    "url": LAYER,
    "download_urls": URLS,
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2015,
    "coverage": "schools with distinct coordinates in the 2015 UNMEER/MoE inventory",
    "notes": ("Historical UNMEER/MoE/LISGIS point inventory (not derived from OpenStreetMap). Has no "
              "structured management field (school names cannot be used to infer ownership), so all schools "
              "carry type unknown unless matched to OpenStreetMap. Standalone kindergarten/nursery/pre-primary "
              "units and exact coordinates shared by three or more differently named schools (settlement "
              "centroids) are dropped."),
}

BBOX = (-11.6, -7.3, 4.3, 8.6)
LEVELS = {"1": "primary", "2": "secondary", "3": "multiple"}
PRE_ONLY = re.compile(r"\b(?:PRE[- ]?PRIMARY|PRE[- ]?SCHOOL|KINDERGARTEN|NURSERY|KG)\b", re.IGNORECASE)
KEEP_SCHOOL = re.compile(r"\b(?:ELEM|PRIM|HIGH|JR|SR|SEC|SCHOOL)\b", re.IGNORECASE)


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for offset, url in zip(OFFSETS, URLS, strict=True):
        common.fetch(url, d / f"unmeer-2015-{offset}.geojson", refresh=refresh, note=META["name"])


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)

    raw_records = []
    for offset in OFFSETS:
        page = json.loads((d / f"unmeer-2015-{offset}.geojson").read_text(encoding="utf-8"))
        if offset == OFFSETS[-1]:
            assert not page.get("properties", {}).get("exceededTransferLimit"), f"{src}: query truncated"
        for feat in page["features"]:
            p = feat["properties"]
            sid = str(p.get("GlobalID") or p["OBJECTID"]).strip()
            name = " ".join(str(p.get("F_NAM") or "").split())
            if PRE_ONLY.search(name) and not KEEP_SCHOOL.search(name):
                log.add(src, sid, "register_out_of_scope", f"pre-primary only: {name}")
                continue
            lv_raw = str(p.get("LEVEL_") or "").strip()
            level = LEVELS.get(lv_raw, "unknown")
            geom = feat["geometry"]
            lon, lat = geom["coordinates"][:2] if geom else (None, None)
            raw_records.append((sid, name, level, lat, lon))

    by_coord: dict[tuple[float, float], list[str]] = defaultdict(list)
    for _, name, _, lat, lon in raw_records:
        if lat is not None and lon is not None:
            by_coord[(round(lat, 5), round(lon, 5))].append(name.casefold())

    def rows():
        seen = set()
        for sid, name, level, lat, lon in raw_records:
            if lat is not None and lon is not None:
                c_key = (round(lat, 5), round(lon, 5))
                distinct_names = set(by_coord[c_key])
                if len(distinct_names) >= 3:
                    log.add(src, sid, "register_reused_coordinates",
                            f"{len(distinct_names)} distinct names at {lat:.5f},{lon:.5f}")
                    continue
                if len(by_coord[c_key]) == 2 and len(distinct_names) == 2:
                    log.add(src, sid, "register_shared_coordinates_flag", f"{lat:.5f},{lon:.5f}")
                s_key = (name.casefold(), c_key)
                if name and s_key in seen:
                    log.add(src, sid, "register_collapsed_to_site", name)
                    continue
                seen.add(s_key)
            yield sid, name, level, "Not recorded", lat, lon

    return build_points(rows(), META, BBOX, log)
