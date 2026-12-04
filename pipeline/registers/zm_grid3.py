"""Zambia: all operational schools in the GRID3 point register."""
from __future__ import annotations

import json
from urllib.parse import urlencode

import common
from common import DropLog
from registers import raw_dir
from registers._point_rows import build_points

LAYER = "https://services3.arcgis.com/BU6Aadhn6tbBEdyk/ArcGIS/rest/services/ZMB_EPI_School/FeatureServer/6"
PAGE_SIZE = 2000
OFFSETS = range(0, 8000, PAGE_SIZE)

URLS = [
    LAYER + "/query?" + urlencode({
        "where": "Type='School'",
        "outFields": "OBJECTID,GlobalID,Name,SubType,Type,Source,Data_year",
        "outSR": 4326,
        "orderByFields": "OBJECTID",
        "resultOffset": offset,
        "resultRecordCount": PAGE_SIZE,
        "f": "geojson",
    })
    for offset in OFFSETS
]

META = {
    "source": "zm_grid3",
    "country_iso3": "ZMB",
    "name": "GRID3 Zambia Operational School Points and Names, version 01",
    "publisher": "Zambia Ministry of General Education, ZamStats and CIESIN / GRID3",
    "url": LAYER,
    "download_urls": URLS,
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2020,
    "coverage": "operational schools compiled mainly from 2010–2018 government inventories",
    "notes": ("Compiles ZamStats (2010), MoGE (prior to 2015) and MWDSEP (2017–2018) school inventories; "
              "not derived from OpenStreetMap. Pre-schools, nurseries and non-school affiliated infrastructure "
              "are dropped. Only the explicit Community School subtype identifies a managing body "
              "(mapped to private_unspecified / community); all other school subtypes carry type unknown."),
}

BBOX = (21.8, 33.8, -18.2, -8.1)
LEVELS = {
    "Primary School": "primary",
    "Community School": "primary",
    "Basic School": "multiple",
    "Middle School": "secondary",
    "Secondary School": "secondary",
    "High School": "secondary",
    "School": "unknown",
    "School for the Blind": "unknown",
    "School for the Deaf": "unknown",
}


def fetch(refresh: bool) -> None:
    for offset, url in zip(OFFSETS, URLS, strict=True):
        common.fetch(url, raw_dir(META) / f"schools-all-{offset}.geojson", refresh=refresh, note=META["name"])


def build(log: DropLog) -> dict:
    src = META["source"]

    def rows():
        seen = set()
        for offset in OFFSETS:
            data = json.loads((raw_dir(META) / f"schools-all-{offset}.geojson").read_text(encoding="utf-8"))
            features = data["features"]
            if offset == OFFSETS[-1]:
                assert not data.get("properties", {}).get("exceededTransferLimit"), f"{src}: query truncated"
            for feature in features:
                school = feature["properties"]
                sid = school["GlobalID"] or str(school["OBJECTID"])
                category = (school["SubType"] or "").strip()
                if school["Type"] != "School" or category not in LEVELS:
                    log.add(src, sid, "register_out_of_scope", f"{school['Type']}/{category}")
                    continue
                geometry = feature["geometry"]
                lon, lat = geometry["coordinates"][:2] if geometry else (None, None)
                name = " ".join((school["Name"] or "").split())
                key = (name.casefold(), lat, lon)
                if name and geometry and key in seen:
                    log.add(src, sid, "register_collapsed_to_site", name)
                    continue
                seen.add(key)
                yield sid, name, LEVELS[category], category, lat, lon

    return build_points(rows(), META, BBOX, log)
