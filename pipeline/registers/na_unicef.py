"""Namibia's 2023 Annual Education Census school locations hosted by UNICEF."""
import json
from urllib.parse import urlencode

import common
from registers import raw_dir
from registers._point_rows import build_points

LAYER = "https://gis.unicef.org/server/rest/services/Hosted/NAM_school_geolocations_edu_stats_joined/FeatureServer/0"
PAGE_SIZE = 2000
OFFSETS = (0, 2000)
FIELDS = "fid,school_cod,school_nam,school_cat,school_typ"
META = {
    "source": "na_unicef",
    "country_iso3": "NAM",
    "name": "Namibia Annual Education Census school points, 2023",
    "publisher": "Namibia Ministry of Education, Arts and Culture via UNICEF",
    "url": LAYER,
    "download_urls": [
        LAYER + "/query?" + urlencode({
            "where": "1=1", "outFields": FIELDS, "outSR": 4326, "orderByFields": "fid",
            "resultOffset": offset, "f": "geojson",
        })
        for offset in OFFSETS
    ],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2023,
    "coverage": "2023 Annual Education Census",
    "notes": ("UNICEF's joined layer has the same state and private counts as the Ministry's 2023 census. "
              "School types S and P correspond to the census report's state and private categories."),
}
BBOX = (11.5, 25.5, -29.2, -16.8)
LEVELS = {
    "Primary": "primary", "Combined School": "multiple", "Secondary School": "secondary",
    "School for Special Education": "unknown", "Technical/Prevocational School": "secondary",
}


def fetch(refresh):
    for offset, url in zip(OFFSETS, META["download_urls"], strict=True):
        common.fetch(url, raw_dir(META) / f"schools-page-{offset}.geojson", refresh=refresh, note=META["name"])


def build(log):
    def rows():
        for offset in OFFSETS:
            path = raw_dir(META) / f"schools-page-{offset}.geojson"
            page = json.loads(path.read_text(encoding="utf-8"))
            features = page["features"]
            overflow = page.get("properties", {}).get("exceededTransferLimit", False)
            if offset == OFFSETS[-1]:
                assert not overflow, f"{META['source']}: school layer grew beyond the last configured page"
            else:
                assert len(features) == PAGE_SIZE, f"{META['source']}: incomplete GeoJSON page"
            for feature in features:
                data = feature["properties"]
                sid = data["school_cod"]
                category = data["school_cat"]
                if category not in LEVELS:
                    log.add(META["source"], sid, "register_out_of_scope", category)
                    continue
                geometry = feature["geometry"]
                lon, lat = geometry["coordinates"][:2] if geometry else (None, None)
                yield sid, data["school_nam"], LEVELS[category], data["school_typ"], lat, lon

    return build_points(rows(), META, BBOX, log)
