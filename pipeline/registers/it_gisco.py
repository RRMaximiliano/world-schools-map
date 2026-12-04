"""GISCO point locations for Italian schools verified in MIM's 2025/26 site lists."""
import csv

import common
from common import DropLog
from registers import _gisco, raw_dir
from registers.it_mim import BASE, _classify_state, _level

STATE = "SCUANAGRAFESTAT20252620250901.csv"
PARITARIA = "SCUANAGRAFEPAR20252620250901.csv"
META = {
    "source": "it_gisco",
    "country_iso3": "ITA",
    "name": "Anagrafe scuole statali e paritarie 2025/26 (Eurostat GISCO points)",
    "publisher": "Ministero dell'Istruzione e del Merito via Eurostat GISCO",
    "url": _gisco.METADATA,
    "download_urls": [_gisco.country_csv("IT", 2026), BASE + STATE, BASE + PARITARIA],
    "licence": "Italian Open Data Licence 2.0",
    "licence_url": "https://gisco-services.ec.europa.eu/pub/education/metadata.pdf#page=4",
    "reference_year": 2025,
    "coverage": "schools in both the Eurostat file and the 2025/26 ministry registers",
    "notes": ("The GISCO file includes administrative groupings and non-teaching sites. Verify the school code "
              "and scope in the same year's openly licensed MIM files using the type-only module's scope rules. "
              "State units of one institute at the same address and point are collapsed to a teaching site. "
              "The national files do not cover all autonomous provinces. Paritarie remain private_unspecified, "
              "in line with it_mim."),
}

BBOX = (6.6, 18.7, 35.4, 47.2)


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)
    for filename in (STATE, PARITARIA):
        common.fetch(BASE + filename, raw_dir(META) / filename, refresh=refresh)


def _school_sites(filename):
    with (raw_dir(META) / filename).open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            kind = row["DESCRIZIONETIPOLOGIAGRADOISTRUZIONESCUOLA"].strip()
            if filename == STATE:
                level, _, _ = _classify_state(
                    kind, row["DESCRIZIONECARATTERISTICASCUOLA"].strip(), row["SEDESCOLASTICA"].strip()
                )
            else:
                level = _level(kind)
            if level:
                code = row["CODICESCUOLA"].strip()
                yield code, row.get("CODICEISTITUTORIFERIMENTO", "").strip() or code


def build(log: DropLog) -> dict:
    managed_sites = {
        "PUBLIC": dict(_school_sites(STATE)),
        "PRIVATE": dict(_school_sites(PARITARIA)),
    }

    def in_coverage(row):
        return row["id"].removeprefix("IT_") in managed_sites.get(row["public_private"].strip().upper(), ())

    def site_key(row):
        if row["public_private"].strip().upper() == "PUBLIC" and row["address"].strip():
            return managed_sites["PUBLIC"][row["id"].removeprefix("IT_")]
        return (row["site_name"].strip() or row["name"].strip()).casefold()

    return _gisco.build(META, BBOX, log, in_coverage=in_coverage, site_key=site_key)
