"""Romania's SIIIR school sites via Eurostat GISCO, alongside the SIRUTA type-only register."""
from common import DropLog
from registers import _gisco
from registers._point_rows import coordinate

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
              "three inspected geocodes copied across unrelated addresses are dropped and other shared geocodes "
              "are flagged. The SIRUTA type-only module can still type unmatched OpenStreetMap schools."),
}

BBOX = (20.2, 30.0, 43.5, 48.4)
# These coordinates are assigned to schools in different towns or widely
# separated addresses in Voluntari and Craiova.
PLACEHOLDERS = {(46.3091343, 27.6765197), (44.4902779, 26.1772794), (44.32278, 23.7799)}


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)


def _exclude(row):
    point = coordinate(row["lat"]), coordinate(row["lon"])
    if point in PLACEHOLDERS:
        return "register_placeholder_geocode", f"{point[0]},{point[1]}"
    return None


def build(log: DropLog) -> dict:
    return _gisco.build(META, BBOX, log, exclude=_exclude)
