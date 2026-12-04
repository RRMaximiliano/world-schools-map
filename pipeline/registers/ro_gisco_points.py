"""Romania's SIIIR school sites via Eurostat GISCO, alongside the SIRUTA type-only register."""
from common import DropLog
from registers import _gisco

META = {
    "source": "ro_gisco_points",
    "country_iso3": "ROU",
    "name": "Rețeaua școlară 2024–2025 (Eurostat GISCO point release)",
    "publisher": "Romanian Ministry of Education via Eurostat GISCO",
    "url": _gisco.METADATA,
    "download_urls": [_gisco.country_csv("RO", 2026)],
    "licence": "OGI-ROU-1.0",
    "licence_url": "https://gisco-services.ec.europa.eu/pub/education/metadata.pdf#page=5",
    "reference_year": 2025,
    "notes": ("Ministry SIIIR site records dated 28 April 2025. GISCO supplies WGS84 coordinates and ownership; "
              "some sites with different listed addresses share a geocode and are flagged. The SIRUTA type-only "
              "module can still type unmatched OpenStreetMap schools by municipality."),
}

BBOX = (20.2, 30.0, 43.5, 48.4)


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)


def build(log: DropLog) -> dict:
    return _gisco.build(META, BBOX, log)
