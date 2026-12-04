"""China, Hubei: Yichang's register of primary and secondary schools (type-only register).

宜昌市学校信息 (dataset 1001319), published by the Yichang Municipal Education Bureau on the Yichang Public Data Open
Platform (data.yichang.gov.cn), lists 413 schools across all districts and counties of Yichang with school category
(学校类别), management type (学校性质: 公办 / 民办), district/county (所在地区) and supervising bureau, but no
coordinates. 03b_registers.py gives its type to OpenStreetMap schools in Yichang whose normalised
names match uniquely.

Scope. Kept: 小学 and 小学教学点 -> primary; 初中, 高中 and secondary 职业院校 (county vocational education centres and
secondary specialised schools) -> secondary; 九年一贯制 and 中小学 -> multiple; 特殊教育学校 -> unknown; two in-scope
schools with unspecified or miscoded category ('无', '公益二类') -> unknown. Drop 幼儿园 (kindergartens) and
三峡旅游职业技术学院, which the Hubei education department identifies as a higher-education institution. Collapse rows
with the same school name, district and address to one site. 宜昌市长江中学 has three levels at 江峡路9号.

Unit. Matching is within the prefecture-level city (code 420500), the union of the ten geoBoundaries CHN ADM2 polygons
listed in PREFECTURES (see _cn_prefectures).

Other Hubei portals checked on 2026-12-04: the provincial portal (data.hubei.gov.cn) and Xiaogan require login to
download; Wuhan and Huanggang timed out; Ezhou and Jingzhou had no full primary/secondary school register.
"""
from __future__ import annotations

import csv
import io
import zipfile
from collections import Counter

import duckdb

import common
from common import DropLog
from registers import _cn_prefectures as cnp
from registers import load_crosswalk, raw_dir, write_type_only

URL = "https://data.yichang.gov.cn/athena/file/dataSet/total/1001319/csv"
FILE = "yichang-schools-2026-11-03.zip"
LICENCE_URL = "https://data.yichang.gov.cn/athena/image/yichangshikaifangxieyi.pdf"
ADMIN_CODE = "420500"
META = {
    "source": "cn_hubei",
    "kind": "type_only",
    "country_iso3": "CHN",
    "name": "宜昌市学校信息 (Yichang schools), 2026",
    "publisher": "Yichang Municipal Education Bureau (宜昌市教育局), via the Yichang Public Data Open Platform (宜昌市公共数据开放平台)",
    "url": "https://data.yichang.gov.cn/kf/open/table/detail/1001319",
    "download_urls": [URL, cnp.cn_zhejiang.URL_BOUNDS],
    "licence": ("宜昌市公共数据开放平台数据开放授权许可使用协议 (allows copying, publication, use and sharing; requires "
                "platform and download-date attribution, filing the use with the platform, and passing the terms "
                "through to downstream users); geoBoundaries CHN ADM2: PDDL 1.0"),
    "licence_url": LICENCE_URL,
    "reference_year": 2026,
    "coverage": "Yichang prefecture-level city, Hubei",
    "notes": ("Source: 宜昌市公共数据开放平台 (dataset 1001319, updated 2026-11-03), downloaded 2026-12-04. The "
              "reference year denotes the catalogue version. Matches OpenStreetMap schools by prefecture and name. "
              "Kindergartens and one higher-education vocational college (三峡旅游职业技术学院) are dropped; "
              "multi-level rows for one school are collapsed to a single record. 民办 schools are private_unspecified."),
}

PREFECTURES = {
    ADMIN_CODE: ["17275852B17052950603257", "17275852B18196383175490", "17275852B22601938197057",
               "17275852B12593540550492", "17275852B5530362994921", "17275852B14993036892796",
               "17275852B30778979085880", "17275852B36390701523517", "17275852B99576930455664",
               "17275852B6085068218532"],
    # Yichangshi, Yichangxian (Yiling), Dangyangshi, Zhijiangxian, Zhichengshi (Yidu), Yuananxian, Xingshanxian,
    # Zhiguixian, Changyangtujiazuzizhixian, Wufengtujiazuzizhixian
}
LEVELS = {"小学": "primary", "小学教学点": "primary", "初中": "secondary", "高中": "secondary",
          "职业院校": "secondary", "九年一贯制": "multiple", "中小学": "multiple",
          "特殊教育学校": "unknown", "无": "unknown", "公益二类": "unknown"}
HIGHER_EDUCATION = {"三峡旅游职业技术学院"}
PROVINCE = "湖北省"


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh, timeout=90,
                 note="Yichang 宜昌市学校信息 (dataset 1001319, updated 2026-11-03), CSV in a zip")
    cnp.fetch_bounds(refresh)


def _read() -> list[dict]:
    with zipfile.ZipFile(raw_dir(META) / FILE) as z:
        members = [i for i in z.infolist() if not i.is_dir()]
        assert len(members) == 1, f"cn_hubei: expected one file in {FILE}"
        raw = z.read(members[0]).decode("utf-8-sig")
    return list(csv.DictReader(io.StringIO(raw)))


def build(log: DropLog) -> dict:
    src = META["source"]
    crosswalk = load_crosswalk(src)
    records = _read()
    unmapped: Counter[str] = Counter()
    sites: dict[tuple[str, str, str], list] = {}
    for r in sorted(records, key=lambda r: (r["xxmc"].strip(), int(r["xh"]))):
        school = r["xxmc"].strip()
        typ = r["xxlb"].strip()
        sid = f"{r['xh'].strip()}:{school}"
        if typ == "幼儿园":
            log.add(src, sid, "register_out_of_scope", "kindergarten")
            continue
        if school in HIGHER_EDUCATION:
            log.add(src, sid, "register_out_of_scope", f"higher education college: {school}")
            continue
        level = LEVELS.get(typ)
        if level is None:
            log.add(src, sid, "register_out_of_scope", f"type not in scope: {typ}")
            continue
        raw = r["xxxz"].strip()
        category = crosswalk.get(raw)
        if category is None:
            unmapped[raw] += 1
            category = {"mgmt_type": "unknown", "group": "unknown"}
        site = (school, r["szdq"].strip(), r["adress"].strip())
        if site in sites:
            prev = sites[site]
            prev[5] = prev[5] if prev[5] == level else "multiple"
            if prev[7] != category["mgmt_type"]:
                prev[7], prev[9] = "unknown", "unknown"
            log.add(src, sid, "register_collapsed_to_site", f"Additional level row ({typ}) for {school}")
            continue
        sites[site] = [src, sid, META["country_iso3"], ADMIN_CODE, school, level, raw, category["mgmt_type"],
                       META["reference_year"], category["group"]]
    for value, count in sorted(unmapped.items()):
        log.add(src, value, "register_unmapped_management_value_flag", f"{count} schools")
    with duckdb.connect() as con:
        con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR,
            name VARCHAR, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR)""")
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", sites.values())
        return write_type_only(con, "reg", META, log)


def admin_codes(lat, lon) -> list:
    return cnp.admin_codes(PREFECTURES, lat, lon)


def normalize(name) -> str:
    return cnp.normalize(name, PROVINCE)


def normalize_loose(name) -> str:
    return cnp.normalize_loose(name, PROVINCE)
