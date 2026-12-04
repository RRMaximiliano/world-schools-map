"""Saint Lucia's public GeoServer school points."""
from urllib.parse import urlencode

import common
from registers import raw_dir
from registers._point_rows import build_points

SERVICE = "https://geoservices.govt.lc/geoserver/edu/wfs"
URL = SERVICE + "?" + urlencode({
    "service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": "edu:schools",
    "outputFormat": "application/json", "srsName": "EPSG:4326",
})
FILE = "schools-2026-12-04.geojson"
META = {
    "source": "lc_gis",
    "country_iso3": "LCA",
    "name": "Saint Lucia Schools (edu:schools)",
    "publisher": "Government of Saint Lucia, GeoServices",
    "url": "https://geoservices.govt.lc/maps/schools/",
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "Schools in the published GeoServices layer",
    "notes": ("The official WFS exposes WGS84 points and a Public/Private field. The map carries no data vintage "
              "or operating status; 2026 is the snapshot year. Infant schools are part of primary education "
              "in Saint Lucia. Vieux Fort Comprehensive has two distinct sites."),
}
BBOX = (-61.12, -60.85, 13.69, 14.13)
OUT_OF_SCOPE = {"schools.16": "CARE vocational training provider outside the school system",
                "schools.38": "Sir Arthur Lewis Community College (post-secondary)"}
SPECIAL = {"schools.48", "schools.58", "schools.109"}
LEVELS = {1: "primary", 2: "secondary"}


def fetch(refresh):
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, timeout=60, tries=1, note=META["name"])


def build(log):
    data = common.read_json(raw_dir(META) / FILE)
    features = data["features"]
    assert features and len(features) == data["numberMatched"], "Saint Lucia schools WFS returned a partial response"

    def rows():
        for feature in features:
            sid = feature["id"]
            props = feature["properties"]
            if sid in OUT_OF_SCOPE:
                log.add(META["source"], sid, "register_out_of_scope", OUT_OF_SCOPE[sid])
                continue
            if sid == "schools.89" and props["NAME_"] == "Anglican Primary":
                log.add(META["source"], sid, "register_collapsed_to_site", "Duplicate of schools.88 (Anglican Primary)")
                continue
            level = "unknown" if sid in SPECIAL else LEVELS[props["ID"]]
            if sid == "schools.30":
                level = "secondary"
            lon, lat = (feature["geometry"] or {}).get("coordinates", (None, None))[:2]
            yield sid, props["NAME_"].strip(), level, props["Type"], lat, lon

    return build_points(rows(), META, BBOX, log)
