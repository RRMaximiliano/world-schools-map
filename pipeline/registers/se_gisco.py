"""Sweden's school locations from Eurostat GISCO."""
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
    "notes": ("GISCO's March 2026 snapshot. Private denotes the publicly funded fristående sector, as in the "
              "Skolverket type-only register. GISCO does not give confessional orientation; the type-only "
              "module retains that detail for unmatched OpenStreetMap schools."),
}

BBOX = (10.8, 24.3, 55.2, 69.2)


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)


def build(log: DropLog) -> dict:
    return _gisco.build(META, BBOX, log)
