"""Croatia's school locations from Eurostat GISCO."""
from common import DropLog
from registers import _gisco

META = {
    "source": "hr_gisco",
    "country_iso3": "HRV",
    "name": "e-Matica primary and secondary schools (Eurostat GISCO)",
    "publisher": "Croatian Ministry of Science, Education and Youth via Eurostat GISCO",
    "url": _gisco.METADATA,
    "download_urls": [_gisco.country_csv("HR", 2026)],
    "licence": "CC BY (GISCO metadata); Croatian Open Licence (current ministry listings)",
    "licence_url": "https://gisco-services.ec.europa.eu/pub/education/metadata.pdf#page=4",
    "reference_year": 2026,
    "coverage": "e-Matica institutions in the GISCO release; branch campuses are not systematically listed",
    "notes": ("The April 2026 release combines the ministry's primary and secondary school lists. "
              "GISCO leaves public_private blank; the e-Matica type-only register retains founder detail "
              "for unmatched OpenStreetMap schools."),
}

BBOX = (13.3, 19.6, 42.3, 46.6)


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)


def build(log: DropLog) -> dict:
    return _gisco.build(META, BBOX, log)
