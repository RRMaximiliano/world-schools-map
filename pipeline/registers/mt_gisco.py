"""Malta's Ministry school and college directory from Eurostat GISCO."""
from common import DropLog
from registers import _gisco

META = {
    "source": "mt_gisco",
    "country_iso3": "MLT",
    "name": "Ministry school and college directory (Eurostat GISCO)",
    "publisher": "Malta Ministry for Education via Eurostat GISCO",
    "url": _gisco.METADATA,
    "download_urls": [_gisco.country_csv("MT", 2026)],
    "licence": "Malta Re-Use of Public Sector Information Act (Cap. 546, ss. 7 and 17)",
    "licence_url": "https://legislation.mt/eli/cap/546/eng/pdf",
    "reference_year": 2026,
    "coverage": "Primary and secondary sites listed by the Ministry",
    "notes": ("GISCO sources the November 2026 file from the Ministry's public school and college directory. "
              "Malta's public-sector reuse Act allows commercial and non-commercial reuse by default for covered "
              "public-body information. Use branch names when supplied and leave management unknown."),
}

BBOX = (14.1, 14.7, 35.7, 36.1)


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)


def build(log: DropLog) -> dict:
    return _gisco.build(META, BBOX, log)
