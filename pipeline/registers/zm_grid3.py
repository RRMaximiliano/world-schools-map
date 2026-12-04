"""Zambia's explicitly labelled community schools in the GRID3 point register."""
import json
from urllib.parse import urlencode

import common
from registers import raw_dir
from registers._point_rows import build_points

LAYER = "https://services3.arcgis.com/BU6Aadhn6tbBEdyk/ArcGIS/rest/services/ZMB_EPI_School/FeatureServer/6"
URL = LAYER + "/query?" + urlencode({
    "where": "Type='School' AND SubType='Community School'",
    "outFields": "OBJECTID,GlobalID,Name,SubType,Type,Data_year",
    "outSR": 4326,
    "orderByFields": "OBJECTID",
    "resultOffset": 0,
    "f": "geojson",
})
FILE = "schools-0.geojson"
META = {
    "source": "zm_grid3",
    "country_iso3": "ZMB",
    "name": "GRID3 Zambia Operational School Points and Names, version 01",
    "publisher": "Zambia Ministry of General Education, ZamStats and CIESIN / GRID3",
    "url": LAYER,
    "download_urls": [URL],
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2020,
    "coverage": "community school subtype only",
    "notes": ("The source compiles government inventories, mostly from 2010 with some later collections. "
              "Only the explicit Community School subtype identifies a managing body. Zambia's Ministry "
              "recognizes community schools as a primary education provider."),
}
BBOX = (21.8, 33.8, -18.2, -8.1)


def fetch(refresh):
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, note=META["name"])


def build(log):
    data = json.loads((raw_dir(META) / FILE).read_text(encoding="utf-8"))
    assert not data.get("properties", {}).get("exceededTransferLimit"), "GRID3 school query was truncated"

    def rows():
        seen = set()
        for feature in data["features"]:
            school = feature["properties"]
            sid = school["GlobalID"] or str(school["OBJECTID"])
            category = school["SubType"]
            if school["Type"] != "School" or category != "Community School":
                log.add(META["source"], sid, "register_out_of_scope", category)
                continue
            geometry = feature["geometry"]
            lon, lat = geometry["coordinates"][:2] if geometry else (None, None)
            name = " ".join((school["Name"] or "").split())
            key = (name.casefold(), lat, lon)
            if name and geometry and key in seen:
                log.add(META["source"], sid, "register_collapsed_to_site", name)
                continue
            seen.add(key)
            yield sid, name, "primary", category, lat, lon

    return build_points(rows(), META, BBOX, log)
