"""Åland's school locations from Statistics Finland's 2025 WFS."""
from urllib.parse import urlencode

import common
from registers import raw_dir
from registers._point_rows import build_points
from registers.fi_stat import ALAND_BBOX, LEVEL_BY_OLTYP

WFS = "https://geo.stat.fi/geoserver/oppilaitokset/wfs"
WEST, EAST, SOUTH, NORTH = ALAND_BBOX
URL = WFS + "?" + urlencode({
    "service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": "oppilaitokset:oppilaitokset",
    "outputFormat": "application/json", "srsName": "EPSG:4326",
    "bbox": f"{SOUTH},{WEST},{NORTH},{EAST},urn:ogc:def:crs:EPSG::4326",
})
FILE = "oppilaitokset-aland-2025.geojson"
META = {
    "source": "ax_stat",
    "country_iso3": "ALA",
    "name": "Educational Institutions 2025 — Åland",
    "publisher": "Statistics Finland (Tilastokeskus)",
    "url": "https://stat.fi/en/services/statistical-data-services/geographic-data/educational-institutions",
    "download_urls": [URL],
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2025,
    "coverage": "Geocoded comprehensive and general upper-secondary schools",
    "notes": ("Åland is a separate map unit. The Statistics Finland WFS supplies WGS84 coordinates and school "
              "types. No management is provided for Åland in this source. Vocational upper secondary is outside "
              "the published WFS layer."),
}


def fetch(refresh):
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, tries=1, timeout=60, note=META["name"])


def build(log):
    data = common.read_json(raw_dir(META) / FILE)
    features = data["features"]
    assert features and len(features) == data["numberMatched"], "Åland schools WFS is empty or truncated"

    def rows():
        for feature in features:
            props = feature["properties"]
            sid = props["tunn"]
            if props["olo"] not in ("0", "", None):
                log.add(META["source"], sid, "register_inactive", f"olo={props['olo']}")
                continue
            typ = props["oltyp"]
            if typ not in LEVEL_BY_OLTYP:
                log.add(META["source"], sid, "register_out_of_scope", props["oltyp_nimi"])
                continue
            lon, lat = (feature["geometry"] or {}).get("coordinates", (None, None))[:2]
            yield sid, props["onimi"].strip(), LEVEL_BY_OLTYP[typ], "Not recorded", lat, lon

    return build_points(rows(), META, ALAND_BBOX, log)
