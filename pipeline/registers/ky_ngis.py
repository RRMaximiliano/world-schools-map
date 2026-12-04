"""Cayman Islands school points from NGIS, typed with the OES directory."""
import html
import re
from urllib.parse import urlencode

import common
from registers import raw_dir
from registers._municipal import words
from registers._point_rows import build_points

LAYER = "https://adapter1.caymanlandinfo.ky/wahost/rest/services/Navigation_FreeViewer/MapServer/4"
POINTS_URL = LAYER + "/query?" + urlencode({
    "where": "Type = 'Educational Institution'", "outFields": "OBJECTID,Type,LANDREF,Name,ISLAND",
    "outSR": 4326, "f": "geojson",
})
OES_URL = "https://www.oes.gov.ky/education-institutions"
POINTS = "education-campus-points-2026-12-04.geojson"
DIRECTORY = "oes-directory-2026-12-04.html"
META = {
    "source": "ky_ngis",
    "country_iso3": "CYM",
    "name": "National GIS campus points and OES Educational Institutions directory",
    "publisher": "Cayman Islands Lands & Survey Department and Office of Education Standards",
    "url": OES_URL,
    "download_urls": [POINTS_URL, OES_URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "Geocoded and verified school sites on Grand Cayman",
    "notes": ("National GIS Campus Points filtered to Educational Institution, joined to the Office of Education "
              "Standards directory by name with aliases for renamed schools. Only NGIS sites matched to an "
              "in-scope directory record are used. The Cayman Prep primary and high school are separate campuses. "
              "John Gray's NGIS point predates its campus move and is omitted pending a verified location."),
}
BBOX = (-81.47, -79.66, 19.21, 19.76)
CARD = re.compile(r'<h2><a href="[^"]+/education-institutions/([^"/]+)"[^>]*class="cm_title">([^<]+)</a></h2>')
FIELD = re.compile(r'<span class="sh_title">([^<]+)</span>\s*<p class="sh_sb_det">([^<]+)</p>')
ALIASES = {
    "Bodden Town Primary School": "Theoline L. McCoy Primary School",
    "Cayman Prep & High School": "Cayman Prep and High School",
    "Cayman Prep & High School - Infant Site": "Cayman Prep and High School",
    "Clifton Hunter Campus": "Clifton Hunter High School",
    "George Town Primary School": "Marie Martin Primary School",
    "John A Cumber Primary School": "Sir John A. Cumber Primary School",
    "North Side Primary School/Public Library": "Edna M Moyle Primary School",
    "Savannah Primary School": "Joanna Clarke Primary School",
    "St. Ignatius Prep School": "St. Ignatius Catholic School",
}
SITE_LEVEL = {"Cayman Prep & High School": "secondary", "Cayman Prep & High School - Infant Site": "primary"}


def fetch(refresh):
    directory = raw_dir(META)
    for url, filename in [(POINTS_URL, POINTS), (OES_URL, DIRECTORY)]:
        common.fetch(url, directory / filename, refresh=refresh, tries=1, timeout=60, note=META["name"])


def _directory(path):
    pages = CARD.split(path.read_text(encoding="utf-8"))
    schools = {}
    for start in range(1, len(pages), 3):
        slug, name, body = pages[start:start + 3]
        fields = {key: html.unescape(value).strip() for key, value in FIELD.findall(body)}
        if "Key Stage:" not in fields or "Institute Type:" not in fields:
            continue
        name = html.unescape(name).strip()
        key = tuple(words(name))
        record = slug, name, fields["Key Stage:"].casefold(), fields["Institute Type:"]
        assert key not in schools or schools[key] == record, f"Ambiguous OES directory entry: {name}"
        schools[key] = record
    assert schools, "No school cards parsed from the OES directory"
    return schools


def build(log):
    directory = raw_dir(META)
    verified = _directory(directory / DIRECTORY)
    data = common.read_json(directory / POINTS)
    features = data["features"]
    assert features and not data.get("exceededTransferLimit"), "Cayman GIS school layer is empty or truncated"

    def rows():
        for feature in features:
            props = feature["properties"]
            sid = str(props["OBJECTID"])
            label = props["Name"].strip()
            match = verified.get(tuple(words(ALIASES.get(label, label))))
            if match is None:
                log.add(META["source"], sid, "register_unverified_current_school", label)
                continue
            slug, name, stage, management = match
            if slug == "john-gray-high-school":
                log.add(META["source"], sid, "register_unverified_current_coordinates", "Campus moved in 2023")
                continue
            primary, secondary = "primary" in stage, "secondary" in stage
            if not (primary or secondary):
                log.add(META["source"], sid, "register_out_of_scope", f"{name}: {stage}")
                continue
            level = SITE_LEVEL.get(label, "multiple" if primary and secondary else "primary" if primary else "secondary")
            if label in SITE_LEVEL:
                name = f"{name} ({level} campus)"
            lon, lat = (feature["geometry"] or {}).get("coordinates", (None, None))[:2]
            yield sid, name, level, management, lat, lon

    return build_points(rows(), META, BBOX, log)
