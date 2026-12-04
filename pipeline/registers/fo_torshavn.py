"""Tórshavn municipality's official school map and directory, Faroe Islands."""
from urllib.parse import urlencode

import common
from registers import raw_dir
from registers._point_rows import build_points

LAYER = "https://gis.torshavn.fo/arcgis/rest/services/heimasida/poi_heimasida/MapServer/1"
URL = LAYER + "/query?" + urlencode({
    "where": "1=1", "outFields": "OBJECTID,name,city,address,feature_type", "outSR": 4326, "f": "geojson",
})
FILE = "schools-2026-12-04.geojson"
META = {
    "source": "fo_torshavn",
    "country_iso3": "FRO",
    "name": "Skúlar og frískúlar — Tórshavnar kommuna",
    "publisher": "Tórshavnar kommuna",
    "url": "https://www.torshavn.fo/dagstovnur-og-skuli/skuli/finn-skula/",
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "Primary and lower-secondary schools listed by Tórshavn municipality",
    "notes": ("The municipal school's map and directory share ArcGIS object IDs. The directory identifies "
              "municipal, frískúli and special-school sites. Section 18 of the Faroese Frískúlar Act provides "
              "government and municipal financing to frískúlar. School-specific grade spans are absent."),
}
BBOX = (-7.75, -6.13, 61.35, 62.43)
# The ten municipal schools listed under “Kommunalir fólkaskúlar” in Finn skúla.
MUNICIPAL_IDS = {437, 439, 440, 441, 443, 444, 445, 446, 448, 449}
MANAGEMENT = {**dict.fromkeys(MUNICIPAL_IDS, "Kommunalir fólkaskúlar"), 442: "Frískúli", 447: "Serskúli"}


def fetch(refresh):
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, tries=1, timeout=60, note=META["name"])


def build(log):
    data = common.read_json(raw_dir(META) / FILE)
    assert data["features"] and not data.get("exceededTransferLimit"), "Tórshavn school layer is empty or truncated"

    def rows():
        for feature in data["features"]:
            props = feature["properties"]
            oid = props["OBJECTID"]
            lon, lat = (feature["geometry"] or {}).get("coordinates", (None, None))[:2]
            yield str(oid), props["name"].strip(), "unknown", MANAGEMENT.get(oid, "Not recorded"), lat, lon

    return build_points(rows(), META, BBOX, log)
