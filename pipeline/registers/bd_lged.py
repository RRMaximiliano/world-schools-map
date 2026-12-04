"""Bangladesh: school points from LGED's public institution map."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from math import isfinite
from urllib.parse import urlencode

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

MAP = "https://gis.lged.gov.bd/Map/Public/published-map"
ENDPOINT = "https://gis.lged.gov.bd/GeoServerGateway/wfs"
FILE = "lged-dpe-2026-12.geojson"
URL = ENDPOINT + "?" + urlencode({
    "service": "WFS", "version": "1.1.0", "request": "GetFeature", "typeName": "lged:dpe",
    "outputFormat": "application/json", "srsName": "EPSG:4326", "sortBy": "gid A",
    "propertyName": "gid,geom,institutio,category,type,upazila_id,dist_id",
})
BBOX = (88.0, 92.8, 20.5, 26.7)
LEVELS = {
    "A": "primary", "B": "primary", "C": "multiple", "D": "primary",
    "F": "primary", "G": "primary", "H": "multiple",
    "L": "secondary", "M": "secondary", "P": "secondary",
    "R": "primary", "S": "secondary",
}
META = {
    "source": "bd_lged",
    "country_iso3": "BGD",
    "name": "LGED GIS Portal – educational institution points",
    "publisher": "Local Government Engineering Department (LGED), Bangladesh",
    "url": MAP,
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": "Undated",
    "coverage": "historical primary and secondary sites mapped by LGED, including madrasahs",
    "notes": ("Official GeoServer WFS layer lged:dpe. December 2026 snapshot of undated survey data; the "
              "portal's 2017 user guide documents the school layers. The institution field is a category, "
              "with no school names, national IDs or operating status. Legacy non-government and community "
              "primary categories are type unknown because DPE documents their nationalisation from 2013."),
}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, tries=1, timeout=120,
                 note="LGED public WFS institution points, December 2026 snapshot")


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    payload = json.loads((raw_dir(META) / FILE).read_bytes())
    features = payload["features"]
    if len(features) != payload["totalFeatures"]:
        raise ValueError("LGED WFS response is incomplete")

    lon_min, lon_max, lat_min, lat_max = BBOX
    sites = defaultdict(list)
    point_counts: Counter[tuple[float, float]] = Counter()
    for feature in features:
        geometry = feature["geometry"] or {}
        if geometry.get("type") == "Point":
            point_counts[tuple(geometry["coordinates"])] += 1
    for feature in features:
        sid = feature["id"]
        raw = feature["properties"]["category"]
        if raw not in LEVELS:
            log.add(source, sid, "register_out_of_scope", feature["properties"]["institutio"] or "")
            continue
        geometry = feature["geometry"] or {}
        if geometry.get("type") != "Point":
            log.add(source, sid, "register_invalid_or_missing_coordinates", str(geometry.get("type")))
            continue
        lon, lat = geometry["coordinates"]
        if not (isfinite(lon) and isfinite(lat)) or (lon, lat) == (0, 0):
            log.add(source, sid, "register_invalid_or_missing_coordinates", f"{lat},{lon}")
            continue
        if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
            log.add(source, sid, "register_coordinates_outside_country", f"{lat},{lon}")
            continue
        if point_counts[lon, lat] >= 3:
            log.add(source, sid, "register_placeholder_coordinates", f"{point_counts[lon, lat]} records at {lat},{lon}")
            continue
        sites[lon, lat].append((sid, raw))

    rows = []
    for (lon, lat), records in sites.items():
        records.sort()
        sid = records[0][0]
        raw = "+".join(sorted({value for _, value in records}))
        levels = {LEVELS[value] for _, value in records}
        level = levels.pop() if len(levels) == 1 else "multiple"
        category = crosswalk[raw] if len(raw) == 1 else crosswalk["Mixed categories"]
        for duplicate, _ in records[1:]:
            log.add(source, duplicate, "register_collapsed_to_site", sid)
        rows.append({"source_id": sid, "lat": lat, "lon": lon, "level": level, "mgmt_type_raw": raw,
                     "mgmt_type": category["mgmt_type"], "group": category["group"]})

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg AS
            SELECT *, ? AS source, ? AS country_iso3, NULL::INTEGER AS year, NULL::VARCHAR AS name
            FROM (SELECT unnest(?::STRUCT(source_id VARCHAR, lat DOUBLE, lon DOUBLE, level VARCHAR,
                mgmt_type_raw VARCHAR, mgmt_type VARCHAR, "group" VARCHAR)[], recursive := true))
        """, [source, META["country_iso3"], rows])
        return write_points(con, "reg", META, log)
