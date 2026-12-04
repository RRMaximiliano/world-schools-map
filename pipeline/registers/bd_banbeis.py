"""Bangladesh: BANBEIS's EIIN register, typed by OCHA upazila."""
from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only
from registers._cod_admin import boundary_index, point_codes, read_admin3
from registers.sk_cvti import _read_xls_rows

DIRECTORY = "https://data.gov.bd/api/download/?id=5ebda774-9bc9-431a-8ef6-e72f80bc6045"
BOUNDARIES = ("https://data.humdata.org/dataset/401d3fae-4262-48c9-891f-461fd776d49b/resource/"
              "05d85fe2-40c0-4b57-b1b5-be9c36a592fb/download/bgd_admin_boundaries.shp.zip")
DIRECTORY_FILE = "Institutional-Information-2014.xls"
BOUNDARY_FILE = "bgd_admin_boundaries.shp.zip"
LAYER = "bgd_admin3"
XLS_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
SECONDARY_LEVELS = {
    "Junior Secondary", "Secondary", "Higher Secondary", "Dakhil", "Alim",
    "S.S.C(Vocational Independent)", "H.S.C(B.M Independent)", "H.S.C(Vocational Independent)",
    "TECHNICAL SCHOOL AND COLLEGE",
}
META = {
    "source": "bd_banbeis",
    "country_iso3": "BGD",
    "name": "Institute Basic Information 2014 (type-only)",
    "publisher": "Statistical Division, BANBEIS; Bangladesh Bureau of Statistics via UN OCHA for boundaries",
    "url": "https://data.gov.bd/dataset/institute-basic-information",
    "download_urls": [DIRECTORY, BOUNDARIES],
    "licence": "Institute register: Not stated; boundaries: CC BY 3.0 IGO",
    "licence_url": "https://data.humdata.org/dataset/cod-ab-bgd",
    "reference_year": 2014,
    "kind": "type_only",
    "coverage": "BANBEIS's largely secondary EIIN roster, where an OCHA upazila code resolves",
    "notes": ("THANA_ID uses the same district and upazila components as COD-AB v03; the upazila component "
              "is four digits in COD-AB and division codes can change. Urban thanas without COD-AB polygons "
              "are omitted. Unresolved management cannot supply a type. MPO participation alone does not "
              "document a school-wide public funding share."),
}


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    common.fetch(DIRECTORY, directory / DIRECTORY_FILE, refresh=refresh, tries=1, timeout=90,
                 note="BANBEIS Institutional Information, 2014")
    common.fetch(BOUNDARIES, directory / BOUNDARY_FILE, refresh=refresh, tries=1, timeout=120,
                 note="Bangladesh OCHA COD-AB v03 subnational administrative boundaries")


@lru_cache(maxsize=1)
def _boundary_index():
    return boundary_index(raw_dir(META) / BOUNDARY_FILE, LAYER)


def admin_codes(lat, lon) -> list:
    return point_codes(_boundary_index(), lat, lon)


def normalize(name) -> str:
    replacements = {"govt": "government", "sch": "school", "sc": "school", "madrasha": "madrasa",
                    "madrasah": "madrasa", "madrassa": "madrasa", "eng": "english", "md": "mohammad"}
    words = re.findall(r"[^\W_]+", (name or "").casefold())
    return "".join(replacements.get(word, word) for word in words)


def _school_rows():
    data = (raw_dir(META) / DIRECTORY_FILE).read_bytes()
    # data.gov.bd inserts an HTML advertising tag before the workbook.
    start = data.find(XLS_SIGNATURE)
    if start < 0:
        raise ValueError("BANBEIS download does not contain an OLE workbook")
    rows = _read_xls_rows(data[start:])
    header = rows[1]
    if header[:3] != ["INSTITUTE NAME", "EIIN", "INSTITUTE_TYPE"]:
        raise ValueError("Unexpected BANBEIS workbook headers")
    for row in rows[2:]:
        yield dict(zip(header, row, strict=True))


def _upazila_codes() -> dict[str, str]:
    (codes,), _ = read_admin3(raw_dir(META) / BOUNDARY_FILE, LAYER, ["adm3_pcode"])
    # The district component is unique nationally. Ignoring the division retains
    # the same upazila through changes such as the creation of Mymensingh Division.
    keys = [code[4:6] + code[-2:] for code in codes]
    counts = Counter(keys)
    return {key: code for key, code in zip(keys, codes, strict=True) if counts[key] == 1}


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    upazilas = _upazila_codes()
    unmapped: Counter[str] = Counter()
    rows = {}
    unresolved_names = set()
    for index, record in enumerate(_school_rows(), start=3):
        sid = record["EIIN"].strip()
        record_id = sid or f"row:{index}"
        name = record["INSTITUTE NAME"].strip()
        institution = record["INSTITUTE_TYPE"].strip()
        offer = record["EDUCATION_LEVEL"].strip()
        if offer not in SECONDARY_LEVELS and institution != "School and College":
            log.add(source, record_id, "register_out_of_scope", f"{institution} / {offer}")
            continue
        if not sid:
            log.add(source, record_id, "register_missing_school_id", name)
            continue
        locality = record["THANA_ID"].strip()
        code = upazilas.get(locality[2:]) if re.fullmatch(r"\d{6}", locality) else None
        if code is None or not name:
            log.add(source, record_id, "register_no_municipality_or_name",
                    f"{locality} / {record['DISTRICT']} / {record['THANA']}")
            continue
        raw = record["MANAGEMENT_TYPE"].strip()
        if raw == "NON-GOVERNMENT" and institution == "Madrasha":
            raw = "NON-GOVERNMENT / Madrasha"
        category = crosswalk.get(raw)
        if category is None:
            unmapped[raw] += 1
        if category is None or category["mgmt_type"] == "unknown":
            unresolved_names.add((code, normalize(name)))
            log.add(source, record_id, "register_unresolved_management", raw)
            continue
        if sid in rows:
            log.add(source, record_id, "register_repeated_source_id", f"Workbook row {index}: {name}")
            continue
        rows[sid] = {"source_id": sid, "admin_code": code, "name": name, "mgmt_type_raw": raw,
                     "mgmt_type": category["mgmt_type"], "group": category["group"]}

    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} schools")
    eligible = []
    for record in rows.values():
        if (record["admin_code"], normalize(record["name"])) in unresolved_names:
            log.add(source, record["source_id"], "register_ambiguous_school_name", record["name"])
        else:
            eligible.append(record)
    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg AS SELECT *, ? AS source, ? AS country_iso3, ?::INTEGER AS year, 'secondary' AS level
            FROM (SELECT unnest(?::STRUCT(source_id VARCHAR, admin_code VARCHAR, name VARCHAR,
                mgmt_type_raw VARCHAR, mgmt_type VARCHAR, "group" VARCHAR)[], recursive := true))
        """, [source, META["country_iso3"], META["reference_year"], eligible])
        return write_type_only(con, "reg", META, log)
