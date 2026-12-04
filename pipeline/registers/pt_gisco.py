"""Portugal's GesEdu school network via Eurostat GISCO."""
from common import DropLog
from registers import _gisco
from registers._point_rows import coordinate

META = {
    "source": "pt_gisco",
    "country_iso3": "PRT",
    "name": "Pesquisa Rede Escolar (Eurostat GISCO)",
    "publisher": "Agência para a Gestão do Sistema Educativo via Eurostat GISCO",
    "url": _gisco.METADATA,
    "download_urls": [_gisco.country_csv("PT", 2026)],
    "licence": "Portuguese public-sector reuse (Law 26/2016 as amended by Law 68/2021, arts. 19–20)",
    "licence_url": "https://diariodarepublica.pt/dr/detalhe/lei/68-2021-170221042",
    "reference_year": 2026,
    "notes": ("GISCO names GesEdu's publicly accessible Rede Escolar. Portuguese law permits commercial and "
              "non-commercial reuse of online administrative documents with attribution and the update date; "
              "GISCO's download is dated 22 September 2026. Includes mainland Portugal, the Azores and Madeira. "
              "The private category combines private and cooperative schools with different funding arrangements."),
}

BBOX = (-31.4, -6.1, 32.3, 42.3)
AREAS = ((-9.6, -6.1, 36.8, 42.3), (-31.4, -24.6, 36.7, 40.1), (-17.4, -16.1, 32.3, 33.2))


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)


def _exclude(row):
    lat, lon = coordinate(row["lat"]), coordinate(row["lon"])
    if lat is not None and lon is not None and not any(
        west <= lon <= east and south <= lat <= north for west, east, south, north in AREAS
    ):
        return "register_coordinates_outside_country", f"{lat},{lon}"
    return None


def build(log: DropLog) -> dict:
    return _gisco.build(META, BBOX, log, exclude=_exclude)
