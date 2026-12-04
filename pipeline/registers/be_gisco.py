"""GISCO's German-speaking Community school supplement for Belgium."""
from common import DropLog
from registers import _gisco

META = {
    "source": "be_gisco",
    "country_iso3": "BEL",
    "name": "German-speaking Community school supplement (Eurostat GISCO)",
    "publisher": "Eurostat GISCO via Open Data Wallonie-Bruxelles",
    "url": _gisco.METADATA,
    "download_urls": [_gisco.country_csv("BE", 2026)],
    "licence": "CC BY 4.0",
    "licence_url": "https://gisco-services.ec.europa.eu/pub/education/metadata.pdf#page=2",
    "reference_year": 2026,
    "coverage": "German-speaking Community sites identified in the GISCO supplement",
    "notes": ("GISCO v2026_04 documents the addition of missing German-speaking Community sites. "
              "This module uses their explicit FASE IDs from the 2026 CSV and excludes the French-language "
              "communal school in Eupen. The German-speaking Community identifies the private sites in this "
              "supplement as subsidised Catholic schools."),
}

BBOX = (2.5, 6.5, 49.4, 51.6)
# The supplement contains 24 entries with no ref_date. Only the named German-speaking
# sites are eligible; the French-language primary site 5480_9095 is outside scope.
GERMAN_SITES = {
    "5463_9077", "5479_9094", "5481_9096", "5482_9097", "5483_9098", "5484_9099",
    "5485_9100", "5486_9101", "5487_9102", "5488_9103", "5489_9105", "5490_9106",
    "5491_9107", "5492_9108", "5500_9140", "5502_9141", "5503_9142", "5504_9143",
    "5505_9144", "5506_9145", "5507_9146", "5508_9147", "5509_9148",
}


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)


def build(log: DropLog) -> dict:
    return _gisco.build(META, BBOX, log, in_coverage=_in_coverage)


def _in_coverage(row):
    return row["id"].startswith("BE_W01_") and row["id"].removeprefix("BE_W01_") in GERMAN_SITES
