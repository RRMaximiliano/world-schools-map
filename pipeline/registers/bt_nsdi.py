"""Bhutan NSDI Education Centers: named school locations and management."""
from urllib.parse import urlencode

import common
from registers import raw_dir
from registers._point_rows import build_points

LAYER = "https://nsdi.systems.gov.bt/server/rest/services/Hosted/Education_Centers/FeatureServer/0"
URL = LAYER + "/query?" + urlencode({
    "where": "1=1", "outFields": "fid,school,ftype,category,gewog,dzongkhag_,remarks_1",
    "outSR": 4326, "f": "geojson",
})
FILE = "education-centers-2026-12-04.geojson"
ITEM = "https://nsdi.systems.gov.bt/map?l=4959d9acb1e141e0a363b8dd91ac803b"
META = {
    "source": "bt_nsdi",
    "country_iso3": "BTN",
    "name": "Education Centers - Schools",
    "publisher": "Bhutan National Spatial Data Infrastructure, National Land Commission Secretariat",
    "url": ITEM,
    "download_urls": [URL],
    "licence": "Open (publisher item)",
    "licence_url": ITEM,
    "reference_year": 2025,
    "coverage": "School sites in the published NSDI Education Centers layer",
    "notes": ("Use constraints on the NSDI item are marked Open. The item was updated in July 2025 and "
              "does not specify a school census year. Extended classrooms are separate sites providing "
              "primary education. Each feature's MultiPoint geometry contains one point."),
}
BBOX = (88.68, 92.29, 26.62, 28.35)
LEVELS = {
    "Primary School": "primary",
    "Extended Classroom": "primary",
    "Lower Secondary School": "secondary",
    "Middle Secondary School": "secondary",
    "Higher Secondary School": "secondary",
}


def fetch(refresh):
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, tries=1, timeout=60, note=META["name"])


def build(log):
    data = common.read_json(raw_dir(META) / FILE)
    features = data["features"]
    assert features and not data.get("exceededTransferLimit"), "Bhutan Education Centers layer is empty or truncated"

    def rows():
        for feature in features:
            props = feature["properties"]
            sid = str(props["fid"])
            typ = props["ftype"].strip()
            if typ not in LEVELS:
                log.add(META["source"], sid, "register_out_of_scope", typ)
                continue
            points = (feature["geometry"] or {}).get("coordinates") or []
            if len(points) > 1:
                log.add(META["source"], sid, "register_ambiguous_multipoint", f"{len(points)} candidate coordinates")
                continue
            lon, lat = points[0][:2] if points else (None, None)
            yield sid, props["school"].strip(), LEVELS[typ], props["category"].strip(), lat, lon

    return build_points(rows(), META, BBOX, log)
