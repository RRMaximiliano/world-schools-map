"""Philippines: DepEd's 2020/21 basic school roster, typed by OCHA municipality."""
from __future__ import annotations

import csv
import io
import re
import unicodedata
import zipfile
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import numpy as np
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only
from registers._cod_admin import point_codes, read_admin3

DIRECTORY = ("https://www.kaggle.com/api/v1/datasets/download/"
             "bendlikeabamboo/philippines-deped-basic-education-master-list-2020")
BOUNDARIES = ("https://data.humdata.org/dataset/caf116df-f984-4deb-85ca-41b349d3f313/resource/"
              "3fa0dbcf-e07d-4506-9821-ba15baa6da07/download/phl_admin_boundaries.gdb.zip")
DIRECTORY_FILE = "deped-masterlist-2020.zip"
BOUNDARY_FILE = "phl_admin_boundaries.gdb.zip"
LAYER = "phl_admin3"
REGIONS = {
    "Region I": "PH01", "Region II": "PH02", "Region III": "PH03", "Region IV-A": "PH04",
    "Region V": "PH05", "Region VI": "PH06", "Region VII": "PH07", "Region VIII": "PH08",
    "Region IX": "PH09", "Region X": "PH10", "Region XI": "PH11", "Region XII": "PH12",
    "NCR": "PH13", "CAR": "PH14", "CARAGA": "PH16", "Region IV-B": "PH17", "BARMM": "PH19",
}
LEVELS = {
    "purely_es": "primary", "purely_jhs": "secondary", "purely_shs": "secondary",
    "es_and_jhs": "multiple", "jhs_with_shs": "secondary", "all_offering": "multiple",
}
PLACE_ALIASES = {
    "kalookan": "caloocan",
    "ozamis": "ozamiz",
    "baliuag": "baliwag",
    "barauen": "burauen",
    "pinamungahan": "pinamungajan",
    "prescarlospgarcia": "presidentcarlospgarcia",
    "sultangumander": "picong",
    "datumontawal": "pagagawan",
}
MANILA_DISTRICTS = frozenset({
    "binondo", "ermita", "intramuros", "malate", "paco", "pandacan", "portarea", "quiapo",
    "sampaloc", "sanmiguel", "sannicolas", "santaana", "santacruz", "tondo",
})
META = {
    "source": "ph_deped",
    "country_iso3": "PHL",
    "name": "PH Basic Education School Master List, SY 2020/21 (type-only)",
    "publisher": "Department of Education via BetterGov and bendlikeabamboo; OCHA Philippines for boundaries",
    "url": "https://data.bettergov.ph/datasets/41",
    "download_urls": [DIRECTORY, BOUNDARIES],
    "licence": "Master list: CC BY 4.0; boundaries: CC BY 3.0 IGO",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2020,
    "kind": "type_only",
    "coverage": "National DepEd master list where region and municipality names resolve to a COD-AB code",
    "notes": ("Third-party CSV copy of the official DepEd master list. Municipality names within each region "
              "link to OCHA COD-AB v03 using spelling aliases, DepEd division and the documented move of "
              "Cotabato City to BARMM. Manila's sub-city districts map to Manila. Private funding is unreported."),
}


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    common.fetch(DIRECTORY, directory / DIRECTORY_FILE, refresh=refresh, tries=1, timeout=90,
                 note="DepEd master list SY 2020/21, CC BY copy linked by BetterGov")
    common.fetch(BOUNDARIES, directory / BOUNDARY_FILE, refresh=refresh, tries=1, timeout=180,
                 note="Philippines OCHA COD-AB v03 subnational administrative boundaries")


def _read_boundaries(fields: list[str], *, geometry: bool = False):
    # A zipped FileGDB repeatedly decompresses the same data during random reads.
    with TemporaryDirectory() as directory, zipfile.ZipFile(raw_dir(META) / BOUNDARY_FILE) as archive:
        archive.extractall(directory)
        path = Path(directory) / "phl_admin_boundaries.gdb"
        return read_admin3(path, LAYER, fields, geometry=geometry)


@lru_cache(maxsize=1)
def _boundary_index() -> tuple[np.ndarray, shapely.STRtree]:
    (codes,), wkb = _read_boundaries(["adm3_pcode"], geometry=True)
    return codes, shapely.STRtree(shapely.from_wkb(wkb))


def admin_codes(lat, lon) -> list:
    return point_codes(_boundary_index(), lat, lon)


def _fold(name: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", name.casefold()) if not unicodedata.combining(c))


def normalize(name) -> str:
    words = re.findall(r"[^\W_]+", _fold(name or ""))
    name = " ".join(words)
    name = re.sub(r"\b(?:integrated school|elementary school|national high school|high school|"
                  r"primary school|central school|senior high school|junior high school|es|nhs|hs|is)\b", "", name)
    return re.sub(r"\s+", "", name)


def _place(name: str) -> str:
    name = re.sub(r"\(.*?\)", "", _fold(name))
    name = re.sub(r"^\s*(?:city|municipality) (?:of\s+)?|\s+city\s*$", "", name)
    name = re.sub(r"\bsto\b\.?\s*", "santo ", name)
    key = re.sub(r"[^a-z0-9]+", "", name)
    return PLACE_ALIASES.get(key, key)


def _boundary_names():
    fields = ["adm1_pcode", "adm2_name", "adm3_name", "adm3_pcode"]
    columns, _ = _read_boundaries(fields)
    lookup = defaultdict(set)
    for region, province, municipality, code in zip(*columns, strict=True):
        is_city = bool(re.search(r"\bcity\b", municipality, re.IGNORECASE))
        lookup[region, _place(municipality)].add((code, _place(province), is_city))
    return lookup


def _locate(lookup, row: dict) -> str | None:
    region = REGIONS.get(row["region"])
    town = _place(row["municipality"])
    division = _place(row["division"])
    if region == "PH13" and division == "manila" and town in MANILA_DISTRICTS:
        town = "manila"
    if region == "PH12" and division == town == "cotabato":
        region = "PH19"  # Cotabato City is in Region XII in the 2020 master list and BARMM in COD-AB.
    candidates = lookup.get((region, town), set())
    if len(candidates) > 1 and re.search(r"\bcity\b", row["municipality"], re.IGNORECASE):
        candidates = {entry for entry in candidates if entry[2]}
    if len(candidates) == 1:
        return next(iter(candidates))[0]
    division_base = re.sub(r"\s+(?:-\s*)?[IVX]+(?:,.*)?$", "", row["division"])
    province_key = _place(division_base)
    matches = {code for code, province, _ in candidates if province in (division, province_key)}
    if not matches and province_key == "maguindanao":
        matches = {code for code, province, _ in candidates if province.startswith("maguindanao")}
    return next(iter(matches)) if len(matches) == 1 else None


def _school_rows():
    with zipfile.ZipFile(raw_dir(META) / DIRECTORY_FILE) as archive:
        with archive.open("basic_education_institutions.csv") as stream:
            yield from csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline=""))


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    lookup = _boundary_names()
    unmapped: Counter[str] = Counter()
    rows = {}
    for index, record in enumerate(_school_rows(), start=2):
        sid = record["beis_school_id"].strip()
        record_id = sid or f"row:{index}"
        name = record["school_name"].strip()
        offer = record["modified_cultural_offering_classification"]
        level = LEVELS.get(offer)
        if level is None or re.search(r"\badult\b", name, re.IGNORECASE):
            log.add(source, record_id, "register_out_of_scope", offer)
            continue
        if not sid:
            log.add(source, record_id, "register_missing_school_id", name)
            continue
        code = _locate(lookup, record)
        if code is None or not name:
            log.add(source, record_id, "register_no_municipality_or_name",
                    f"{record['region']} / {record['division']} / {record['municipality']}")
            continue
        raw = record["sector"]
        if raw == "private":
            raw = f"private / {record['school_subclassification']}"
        category = crosswalk.get(raw)
        if category is None:
            unmapped[raw] += 1
            category = {"mgmt_type": "unknown", "group": "unknown"}
        if sid in rows:
            log.add(source, record_id, "register_repeated_source_id", f"CSV row {index}: {name}")
            continue
        rows[sid] = {"source_id": sid, "admin_code": code, "name": name, "level": level, "mgmt_type_raw": raw,
                     "mgmt_type": category["mgmt_type"], "group": category["group"]}

    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} schools")
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg AS SELECT *, ? AS source, ? AS country_iso3, ?::INTEGER AS year
            FROM (SELECT unnest(?::STRUCT(source_id VARCHAR, admin_code VARCHAR, name VARCHAR,
                level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, "group" VARCHAR)[], recursive := true))
        """, [source, META["country_iso3"], META["reference_year"], list(rows.values())])
        return write_type_only(con, "reg", META, log)
