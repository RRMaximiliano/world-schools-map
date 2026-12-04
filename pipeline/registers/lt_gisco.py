"""Lithuanian ŠMIR schools outside Vilnius City Municipality via Eurostat GISCO."""
from collections import defaultdict

from pyogrio.raw import read

import common
from common import DropLog
from registers import _gisco, raw_dir

SOURCE_ZIP = "LT_svietimo_istaigos.zip"
SOURCE = f"https://www.geoportal.lt/download/opendata/svietimo_istaigos/{SOURCE_ZIP}"
META = {
    "source": "lt_gisco",
    "country_iso3": "LTU",
    "name": "ŠMIR educational establishments (Eurostat GISCO)",
    "publisher": "National Agency for Education and Lithuania's Geoportal via Eurostat GISCO",
    "url": _gisco.METADATA,
    "download_urls": [_gisco.country_csv("LT", 2023), SOURCE],
    "licence": "Lithuanian Geoportal open-data terms (no named licence in catalogue)",
    "licence_url": "https://data.gov.lt/datasets/3395/",
    "reference_year": 2022,
    "coverage": "Active schools with verified ŠMIR codes outside Vilnius City Municipality",
    "notes": ("The official open-data catalogue lists the identical Geoportal download as open. "
              "Join GISCO identifiers to the August 2022 ŠMIR source for municipal code and deregistration date. "
              "Keep formal school groups only; exclude Vilnius municipality code 461, covered by lt_vilnius. "
              "GISCO supplies no ownership."),
}

BBOX = (20.8, 26.9, 53.8, 56.5)
SCHOOL_GROUPS = {"Bendrojo ugdymo mokykla", "Profesinio mokymo įstaiga"}


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)
    common.fetch(SOURCE, raw_dir(META) / SOURCE_ZIP, refresh=refresh)


def _schools():
    path = raw_dir(META) / SOURCE_ZIP
    meta, _, _, arrays = read(
        f"/vsizip/{path}/SMIR_istaigos.shp", read_geometry=False,
        columns=["Inst_kodas", "Sav_kodas", "Isreg_data", "Grupe", "Pagr_paskr", "Paskirtis"],
    )
    schools = defaultdict(set)
    for values in zip(*arrays):
        row = dict(zip(meta["fields"], values))
        schools[row["Inst_kodas"]].add(
            (row["Sav_kodas"], row["Isreg_data"], row["Grupe"], row["Pagr_paskr"], row["Paskirtis"])
        )
    return schools


def _exclude(row, schools):
    records = schools.get(row["id"].removeprefix("LT_"), ())
    if len(records) != 1:
        return "register_no_unique_school_code", "No unique ŠMIR record"
    (municipality, closed, group, principal_purpose, purposes), = records
    if closed:
        return "register_inactive", closed
    if group not in SCHOOL_GROUPS:
        return "register_out_of_scope", group or ""
    if "suaugusiųjų" in (principal_purpose or "") and all(
        "suaugusiųjų" in purpose for purpose in (purposes or principal_purpose).split(";") if purpose.strip()
    ):
        return "register_out_of_scope", principal_purpose
    if not municipality or municipality == "461":
        return "register_outside_coverage", municipality or "Missing municipality code"
    return None


def build(log: DropLog) -> dict:
    schools = _schools()
    return _gisco.build(META, BBOX, log, exclude=lambda row: _exclude(row, schools))
