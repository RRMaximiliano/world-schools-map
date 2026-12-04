"""Latvian school locations from GISCO verified against active VIIS enrolment files."""
import csv
from collections import defaultdict

import common
from common import DropLog
from registers import _gisco, raw_dir
from registers.lv_izm import FILE_PROF, FILE_VISP, KEEP_VEIDS, PRIM_GRADES, SEC_GRADES, URL_PROF, URL_VISP, _has_enrol

META = {
    "source": "lv_gisco",
    "country_iso3": "LVA",
    "name": "Ministry school contacts (Eurostat GISCO) and VIIS enrolment",
    "publisher": "Latvian Ministry of Education and Science via Eurostat GISCO",
    "url": _gisco.METADATA,
    "download_urls": [_gisco.country_csv("LV", 2023), URL_VISP, URL_PROF],
    "licence": "Latvian Freedom of Information Act public-sector reuse; VIIS releases CC0 1.0",
    "licence_url": "https://likumi.lv/ta/en/id/50601-freedom-of-information-law",
    "reference_year": 2022,
    "coverage": "GISCO sites verified active and in scope in the January 2026 VIIS releases",
    "notes": ("The Ministry makes the source school contacts public and publishes VIIS releases as CC0. "
              "Keep only 2022 GISCO locations with a school registration number in the January 2026 CC0 "
              "enrolment files, using enrolled grades for levels. Exclude the Cēsis and Valmiera municipal-office "
              "geocodes shared by multiple schools. GISCO's private category does not distinguish funding."),
}

BBOX = (20.8, 28.3, 55.6, 58.2)
SPECIAL_VOCATIONAL = "Prof_pamatizgl_programmas_pie_specialas_izgl_iestadem"
MUNICIPAL_OFFICES = ("RAUNAS IELA 4, CĒSIS,", "LĀČPLĒŠA IELA 2, VALMIERA,")


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)
    for url, filename in ((URL_VISP, FILE_VISP), (URL_PROF, FILE_PROF)):
        common.fetch(url, raw_dir(META) / filename, refresh=refresh)


def _active_school_levels():
    levels = defaultdict(set)
    for filename in (FILE_VISP, FILE_PROF):
        with (raw_dir(META) / filename).open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if row["Iestades_veids"].strip() not in KEEP_VEIDS:
                    continue
                sid = f"LV_{row['Iestades_registracijas_Nr'].strip()}"
                if _has_enrol(row, PRIM_GRADES):
                    levels[sid].add("1")
                if filename == FILE_PROF or _has_enrol(row, [*SEC_GRADES, SPECIAL_VOCATIONAL]):
                    levels[sid].add("2")
    return levels


def _exclude(row):
    if row["address"].startswith(MUNICIPAL_OFFICES):
        return "register_municipal_office_geocode", row["address"]
    return None


def build(log: DropLog) -> dict:
    active = _active_school_levels()
    return _gisco.build(META, BBOX, log, levels_for=lambda row: active.get(row["id"], ()), exclude=_exclude)
