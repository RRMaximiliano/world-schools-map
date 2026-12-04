"""Indonesia: Garut Regency education department's SADATA school map."""
from __future__ import annotations

import json

import common
from common import DropLog
from registers import raw_dir
from registers._indonesia import write_schools

MAP = "https://sadata-disdik.garutkab.go.id/peta"
URL = f"{MAP}/satuan.json"
FILE = "garut-schools-2026.json"
BBOX = (107.37, 108.34, -7.75, -6.85)
META = {
    "source": "id_garut",
    "country_iso3": "IDN",
    "name": "SADATA Peta Satuan Pendidikan",
    "publisher": "Dinas Pendidikan Kabupaten Garut",
    "url": MAP,
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "Garut Regency, West Java, only; primary and lower secondary schools with recorded locations",
    "notes": (f"Undocumented endpoint: {URL}, the public map's school points, December 2026 snapshot. "
              "The map explicitly omits schools without coordinates and reports sector without "
              "a funding or school operating status field."),
}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, tries=1, timeout=60,
                 note="Garut SADATA school map, December 2026 snapshot")


def _schools():
    data = json.loads((raw_dir(META) / FILE).read_bytes())
    for index, feature in enumerate(data["features"], start=1):
        row = feature["properties"]
        lon, lat = feature["geometry"]["coordinates"]
        npsn = row["npsn"]
        yield (npsn or f"feature:{index}", npsn, row["nama"].strip(), row["bentuk"], row["status_sekolah"], lat, lon)


def build(log: DropLog) -> dict:
    return write_schools(META, _schools(), BBOX, log)
