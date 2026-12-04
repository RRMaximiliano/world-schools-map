"""Luxembourg's school locations from Eurostat GISCO."""
from common import DropLog
from registers import _gisco

META = {
    "source": "lu_gisco",
    "country_iso3": "LUX",
    "name": "Adresses des bâtiments scolaires 2021 (Eurostat GISCO 2023 release)",
    "publisher": "Luxembourg Ministry of Education via Eurostat GISCO",
    "url": _gisco.METADATA,
    "download_urls": [_gisco.country_csv("LU", 2023)],
    "licence": "CC0 1.0",
    "licence_url": "https://data.public.lu/fr/datasets/adresses-des-batiments-scolaires-2021/",
    "reference_year": 2021,
    "coverage": "2020/21 public primary school buildings and listed secondary school buildings",
    "notes": ("GISCO's 2023 vintage cites the CC0 ministry building list for school year 2020/21. Its 2026 vintage "
              "cites a different source for secondary schools whose website terms restrict redistribution. "
              "The CSV leaves public_private blank; lu_men retains public-primary typing for unmatched OSM schools."),
}

BBOX = (5.7, 6.6, 49.4, 50.2)


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)


def build(log: DropLog) -> dict:
    return _gisco.build(META, BBOX, log)
