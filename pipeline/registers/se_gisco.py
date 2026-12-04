"""Sweden's school locations from Eurostat GISCO."""
import re

from common import DropLog
from registers import _gisco

META = {
    "source": "se_gisco",
    "country_iso3": "SWE",
    "name": "Skolenhetsregistret (Eurostat GISCO point release)",
    "publisher": "Statistics Sweden and Skolverket via Eurostat GISCO",
    "url": _gisco.METADATA,
    "download_urls": [_gisco.country_csv("SE", 2026)],
    "licence": "CC BY 4.0",
    "licence_url": "https://gisco-services.ec.europa.eu/pub/education/metadata.pdf#page=5",
    "reference_year": 2026,
    "notes": ("GISCO's March 2026 snapshot. Merge same-address school units named for divisions, grades or "
              "programmes of the same school. Private denotes the publicly funded fristående sector, as in the "
              "Skolverket type-only register. GISCO does not give confessional orientation; the type-only "
              "module retains that detail for unmatched OpenStreetMap schools."),
}

BBOX = (10.8, 24.3, 55.2, 69.2)
SECONDARY_UNIT = re.compile(
    r"\b(gymnasium|gymnasiet)\s+(?:\d+|ba|bf|ee|ek|el|es|fr|fs|ft|ha|ht|hu|in|na|nb|rl|sa|te|vf|vo)$"
)
UPPER_SECONDARY_SPECIAL_UNIT = re.compile(r"\bag\s*\d+$")
GRADE_UNIT = re.compile(r"\s+(?:f|[1-9])\s*[-–]\s*[1-9]$")


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)


def _site_key(row):
    name = (row["site_name"].strip() or row["name"].strip()).casefold()
    name = SECONDARY_UNIT.sub(r"\1", name)
    name = UPPER_SECONDARY_SPECIAL_UNIT.sub("ag", name)
    return GRADE_UNIT.sub("", name)


def build(log: DropLog) -> dict:
    return _gisco.build(META, BBOX, log, site_key=_site_key)
