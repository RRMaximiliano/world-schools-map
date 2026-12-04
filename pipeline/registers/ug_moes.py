"""Uganda government schools listed by MoES, matched within sub-counties."""
import csv
from functools import lru_cache
import json

import common
from registers import raw_dir
from registers._municipal import build_types, codes_at, polygon_index, words

BASE = "https://opendata.ssmusoke.dev/download/"
SCHOOLS = "schools/schools.csv"
BOUNDARIES = "administrative-boundaries/sub-counties.geojson"
META = {
    "source": "ug_moes",
    "country_iso3": "UGA",
    "public_only": True,   # lists public schools only, or mostly (see DECISIONS.md)
    "name": "Government primary and secondary schools in Uganda",
    "publisher": "Uganda Ministry of Education and Sports via Uganda Open Data",
    "url": "https://opendata.ssmusoke.dev/public/datasets/schools",
    "download_urls": [BASE + path for path in (SCHOOLS, BOUNDARIES)],
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2016,
    "kind": "type_only",
    "coverage": "government schools with joinable sub-county codes",
    "notes": ("The third-party download transcribes the 2016 MoES primary school list and the MoES "
              "secondary school list and links their names to its own sub-county IDs. "
              "Boundaries supplied by Uganda Open Data under CC BY 4.0. The school file has no GPS."),
}
GENERIC = {"school", "schools", "primary", "secondary", "p", "s", "ps", "ss"}


def fetch(refresh):
    for path in (SCHOOLS, BOUNDARIES):
        common.fetch(BASE + path, raw_dir(META) / path.rsplit("/", 1)[1], refresh=refresh, note=META["name"])
    _boundaries.cache_clear()


@lru_cache(maxsize=1)
def _boundaries():
    dataset = json.loads((raw_dir(META) / "sub-counties.geojson").read_text(encoding="utf-8"))
    return polygon_index(dataset["features"], "id")


def admin_codes(lat, lon):
    return codes_at(*_boundaries(), lat, lon)


def normalize(name):
    return " ".join(word for word in words(name) if word not in GENERIC)


def build(log):
    boundary_codes = set(_boundaries()[1])
    seen = set()

    def rows():
        with (raw_dir(META) / "schools.csv").open(encoding="utf-8-sig", newline="") as file:
            for school in csv.DictReader(file):
                sid, name, code = school["id"], school["name"], school["sub_county_id"]
                level, ownership = school["level"], school["ownership"]
                if level not in {"primary", "secondary"}:
                    log.add(META["source"], sid, "register_out_of_scope", level)
                    continue
                if not code or code not in boundary_codes:
                    log.add(META["source"], sid, "register_no_matching_sub_county", code)
                    continue
                key = (code, school["emis_number"], name.strip().casefold(), level, ownership)
                if key in seen:
                    log.add(META["source"], sid, "register_collapsed_to_site", name)
                    continue
                seen.add(key)
                yield sid, code, name, level, ownership

    return build_types(rows(), META, log)
