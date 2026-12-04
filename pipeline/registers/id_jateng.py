"""Indonesia: Central Java education department's school map."""
from __future__ import annotations

import json
import time
from urllib.parse import urlencode

import common
from common import DropLog
from registers import raw_dir
from registers._indonesia import write_schools

MAP = "https://dikdaya.pdk.jatengprov.go.id/sipdp/sekolah"
ENDPOINT = "https://dikdaya.pdk.jatengprov.go.id/sipdp/peta-kordinat-sekolah"
SEMESTER = 20261
SCHOOL_FORMS = {5: "SD", 6: "SMP", 9: "MI", 10: "MTs", 13: "SMA", 15: "SMK", 16: "MA", 29: "SLB", 55: "SPK"}
STATUS = {1: "Negeri", 2: "Swasta"}
BBOX = (108.50, 111.80, -8.35, -5.65)

# Unrelated schools in distinct villages share these points in the same subdistrict.
PLACEHOLDERS = {(-7.366, 109.1888), (-6.981, 109.0423)}


def _files():
    for form_id, form in SCHOOL_FORMS.items():
        for status_id, status in STATUS.items():
            query = urlencode({"semester_id": SEMESTER, "bentuk_pendidikan_id": form_id,
                               "status_sekolah_id": status_id})
            yield f"jateng-{SEMESTER}-{form_id}-{status_id}.json", f"{ENDPOINT}?{query}", form, status


META = {
    "source": "id_jateng",
    "country_iso3": "IDN",
    "name": "SIPDP Peta Titik Lokasi Sekolah Jawa Tengah, 2026/27 semester 1",
    "publisher": "Dinas Pendidikan Provinsi Jawa Tengah",
    "url": MAP,
    "download_urls": [url for _, url, _, _ in _files()],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "Central Java only; SD, SMP, SMA, SMK, SLB and SPK with coordinates; madrasah filters returned no rows",
    "notes": (f"Undocumented endpoint: {ENDPOINT}, the public school map's semester, form and status filters "
              "at one-second intervals. Sector is the official Negeri or Swasta filter. No funding or activity "
              "field is supplied. Two exact coordinates shared by unrelated schools were excluded."),
}


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    for filename, url, _, _ in _files():
        path = directory / filename
        if refresh or not path.exists():
            time.sleep(1)
        common.fetch(url, path, refresh=refresh, tries=1, timeout=60,
                     headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
                     note="Central Java school map, 2026/27 semester 1")


def _schools():
    for filename, _, form, status in _files():
        rows = json.loads((raw_dir(META) / filename).read_bytes())
        if not isinstance(rows, list):
            raise ValueError(f"{filename}: expected the school's map array")
        for index, row in enumerate(rows, start=1):
            if row["jenjang"] != form:
                raise ValueError(f"{filename}: unexpected school form {row['jenjang']!r}")
            npsn = row["npsn"]
            yield (npsn or f"{filename}:{index}", npsn, row["nama_sekolah"].strip(), form, status,
                   row["latitude"], row["longitude"])


def build(log: DropLog) -> dict:
    return write_schools(META, _schools(), BBOX, log, PLACEHOLDERS)
