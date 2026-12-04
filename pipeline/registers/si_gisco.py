"""Slovenia's education ministry register via Eurostat GISCO."""
from common import DropLog
from registers import _gisco

META = {
    "source": "si_gisco",
    "country_iso3": "SVN",
    "name": "Evidenca zavodov in programov (Eurostat GISCO)",
    "publisher": "Slovenian Ministry of Education via Eurostat GISCO",
    "url": _gisco.METADATA,
    "download_urls": [_gisco.country_csv("SI", 2026)],
    "licence": "Slovenian public-sector reuse (ZDIJZ); OPSI links the source under CC BY 4.0",
    "licence_url": "https://www.gov.si/teme/informacije-javnega-znacaja/",
    "reference_year": 2025,
    "coverage": "Primary and secondary establishments listed in GISCO; branch sites are not systematically listed",
    "notes": ("GISCO's 2026 country file dates the register 14 January 2025. Slovenia's OPSI open-data portal "
              "links the same Ministry register from a CC BY 4.0 entry for Ankaran. The national register is "
              "publicly accessible and covered by Slovenia's public-sector reuse rules. GISCO supplies no ownership."),
}

BBOX = (13.3, 16.7, 45.4, 47.0)


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)


def build(log: DropLog) -> dict:
    return _gisco.build(META, BBOX, log)
