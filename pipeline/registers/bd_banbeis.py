"""Bangladesh: school management from BANBEIS and DPE, matched by OCHA upazila."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from functools import lru_cache

import duckdb
from requests import RequestException

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only
from registers import _bd_ipemis as ipemis
from registers._cod_admin import boundary_index, point_codes, read_admin3
from registers.sk_cvti import _read_xls_rows

DIRECTORY = "https://data.gov.bd/api/download/?id=5ebda774-9bc9-431a-8ef6-e72f80bc6045"
BOUNDARIES = ("https://data.humdata.org/dataset/401d3fae-4262-48c9-891f-461fd776d49b/resource/"
              "05d85fe2-40c0-4b57-b1b5-be9c36a592fb/download/bgd_admin_boundaries.shp.zip")
DIRECTORY_FILE = "Institutional-Information-2014.xls"
BANBEIS_YEAR = 2014
BOUNDARY_FILE = "bgd_admin_boundaries.shp.zip"
LAYER = "bgd_admin3"
XLS_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
SECONDARY_LEVELS = {
    "Junior Secondary", "Secondary", "Higher Secondary", "Dakhil", "Alim",
    "S.S.C(Vocational Independent)", "H.S.C(B.M Independent)", "H.S.C(Vocational Independent)",
    "TECHNICAL SCHOOL AND COLLEGE",
}
IPEMIS_DISTRICT_SPELLINGS = {
    "brahmonbaria": "brahmanbaria",
    "chapainawabganj": "chapainababganj",
    "hobiganj": "habiganj",
    "jaipurhat": "joypurhat",
    "jhalokathi": "jhalokati",
    "kishorganj": "kishoreganj",
    "luxmipur": "lakshmipur",
    "netrokona": "netrakona",
}
META = {
    "source": "bd_banbeis",
    "country_iso3": "BGD",
    "name": "BANBEIS Institute Basic Information 2014 and DPE IPEMIS primary schools (type-only)",
    "publisher": ("Statistical Division, BANBEIS; Directorate of Primary Education (DPE); "
                  "Bangladesh Bureau of Statistics via UN OCHA for boundaries"),
    "url": "https://data.gov.bd/dataset/institute-basic-information",
    "download_urls": [DIRECTORY, BOUNDARIES, ipemis.DIRECTORY, ipemis.SCHOOLS, ipemis.DISTRICTS],
    "licence": ("BANBEIS: Not stated; DPE IPEMIS: Not stated; "
                "boundaries: Creative Commons Attribution for Intergovernmental Organisations (CC BY-IGO)"),
    "licence_url": "https://data.humdata.org/dataset/cod-ab-bgd",
    "reference_year": "2014 (BANBEIS); live directory (IPEMIS)",
    "kind": "type_only",
    "coverage": "BANBEIS secondary schools and madrasahs, and DPE's public primary school directory",
    "notes": (f"Undocumented endpoint: {ipemis.SCHOOLS} (district pages) and "
              f"{ipemis.DISTRICTS}{{division}} (district lists), cached with a two-second request interval. "
              "THANA_ID uses the same district and upazila components as COD-AB v03; the upazila component "
              "is four digits in COD-AB and division codes can change. Urban thanas without COD-AB polygons "
              "are omitted. Unresolved management cannot supply a type. MPO participation alone does not "
              "document a school-wide public funding share. IPEMIS supplies school-specific management for public "
              "primary schools, including those explicitly listed as newly nationalised. It supplies no points."),
}


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    common.fetch(DIRECTORY, directory / DIRECTORY_FILE, refresh=refresh, tries=1, timeout=90,
                 note="BANBEIS Institutional Information, 2014")
    common.fetch(BOUNDARIES, directory / BOUNDARY_FILE, refresh=refresh, tries=1, timeout=120,
                 note="Bangladesh OCHA COD-AB v03 subnational administrative boundaries")
    try:
        ipemis.fetch(directory / "ipemis", refresh)
    except (RequestException, ValueError) as exc:
        print(f"  IPEMIS download incomplete: {exc}. Checking cached files at build time.")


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


def _place_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.casefold()).replace("gonj", "ganj")


def _ipemis_upazilas() -> dict[tuple[str, str], str]:
    columns, _ = read_admin3(raw_dir(META) / BOUNDARY_FILE, LAYER, ["adm2_name", "adm3_name", "adm3_pcode"])
    candidates = defaultdict(set)
    for district, upazila, code in zip(*columns, strict=True):
        candidates[_place_key(district), _place_key(upazila)].add(code)
    return {key: next(iter(codes)) for key, codes in candidates.items() if len(codes) == 1}


def _ipemis_rows(log, crosswalk, unresolved_names, unmapped):
    source = META["source"]
    upazilas = _ipemis_upazilas()
    try:
        rows = list(ipemis.school_rows(raw_dir(META) / "ipemis"))
    except (FileNotFoundError, ValueError) as exc:
        log.add(source, "ipemis", "register_snapshot_unavailable_flag", str(exc))
        return
    school_codes = Counter((row["schoolCode"] or "").strip() for _, row in rows)
    for row_id, record in rows:
        school_code = (record["schoolCode"] or "").strip()
        sid = f"ipemis:{school_code}" if school_code else row_id
        district = record["districtName"] or ""
        upazila = record["upazilaName"] or ""
        district_key = _place_key(district)
        boundary_district = IPEMIS_DISTRICT_SPELLINGS.get(district_key, district_key)
        upazila_key = _place_key(upazila)
        if upazila_key == f"{district_key}sadar":
            upazila_key = f"{boundary_district}sadar"
        code = upazilas.get((boundary_district, upazila_key))
        name = (record["schoolName"] or "").strip()
        name_key = normalize(name)
        raw = f"IPEMIS: {(record['schoolTypeName'] or '').strip()}"
        category = crosswalk.get(raw)
        if not code or not name_key:
            log.add(source, sid, "register_no_municipality_or_name", f"{district} / {upazila}")
        elif not school_code or school_codes[school_code] != 1:
            unresolved_names.add((code, name_key))
            reason = "register_repeated_source_id" if school_code else "register_missing_school_id"
            log.add(source, sid, reason, row_id)
        elif category is None or category["mgmt_type"] == "unknown":
            if category is None:
                unmapped[raw] += 1
            unresolved_names.add((code, name_key))
            log.add(source, sid, "register_unresolved_management", raw)
        else:
            yield {"source_id": sid, "admin_code": code, "name": name, "mgmt_type_raw": raw,
                   "mgmt_type": category["mgmt_type"], "group": category["group"], "level": "primary", "year": None}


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
                     "mgmt_type": category["mgmt_type"], "group": category["group"], "level": "secondary",
                     "year": BANBEIS_YEAR}

    dpe_rows = list(_ipemis_rows(log, crosswalk, unresolved_names, unmapped))
    keys = Counter((record["admin_code"], normalize(record["name"])) for record in rows.values())
    keys.update((record["admin_code"], normalize(record["name"])) for record in dpe_rows)
    banbeis_primary = {
        (record["admin_code"], normalize(record["name"])): record["source_id"]
        for record in rows.values()
        if record["mgmt_type_raw"] == "GOVERNMENT PRIMARY"
    }
    for record in dpe_rows:
        key = (record["admin_code"], normalize(record["name"]))
        if keys[key] == 2 and key in banbeis_primary and record["mgmt_type"] == "public":
            log.add(source, record["source_id"], "register_repeated_school_across_sources", banbeis_primary[key])
        else:
            rows[record["source_id"]] = record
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
            CREATE TABLE reg AS SELECT *, ? AS source, ? AS country_iso3
            FROM (SELECT unnest(?::STRUCT(source_id VARCHAR, admin_code VARCHAR, name VARCHAR,
                mgmt_type_raw VARCHAR, mgmt_type VARCHAR, "group" VARCHAR, level VARCHAR, year INTEGER)[],
                recursive := true))
        """, [source, META["country_iso3"], eligible])
        return write_type_only(con, "reg", META, log)
