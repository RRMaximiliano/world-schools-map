"""Norfolk Island Central School from the Queensland Department of Education."""
from urllib.parse import urlencode

import common
from registers import raw_dir
from registers._point_rows import build_points

SERVICE = ("https://spatial-gis.information.qld.gov.au/arcgis/rest/services/"
           "Society/SchoolsAndSchoolCatchments/MapServer/6/query")
URL = SERVICE + "?" + urlencode({
    "where": "centre_code = 'B059'", "outFields": "centre_code,centre_name,data_currency", "outSR": 4326,
    "f": "geojson",
})
FILE = "school-sites-2026-layer-6.geojson"
META = {
    "source": "nf_qed",
    "country_iso3": "NFK",
    "name": "Queensland state school locations — Norfolk Island",
    "publisher": "State of Queensland (Department of Education)",
    "url": "https://www.data.qld.gov.au/dataset/queensland-state-schools-geographic-information",
    "download_urls": [URL],
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2026,
    "coverage": "Queensland state school locations on Norfolk Island",
    "notes": ("The senior-secondary point identifies the island's state school, B059. The Queensland School "
              "Directory lists its year levels as Prep to 12: https://schoolsdirectory.eq.edu.au/Details/B059."),
}
BBOX = (167.87, 168.03, -29.12, -28.97)


def fetch(refresh):
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, tries=1, timeout=60, note=META["name"])


def build(log):
    features = common.read_json(raw_dir(META) / FILE)["features"]
    assert features, "Norfolk Island Central School missing from state school layer"

    def rows():
        for feature in features:
            props = feature["properties"]
            lon, lat = (feature["geometry"] or {}).get("coordinates", (None, None))[:2]
            yield props["centre_code"], props["centre_name"], "multiple", "State school layer", lat, lon

    return build_points(rows(), META, BBOX, log)
