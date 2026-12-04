"""China, Jiangsu: Changzhou's register of primary and secondary schools (type-only register).

全市中小学学校（机构）信息, published by the Changzhou Municipal Education Bureau on the Changzhou government open data
portal, lists every primary and secondary school with its 10-digit school identification code (学校标识码), school type
(办学类型), sponsor (举办者) and 12-digit village-level administrative code (属地代码), but no coordinates. The export
holds four yearly snapshots (2021, 2023, 2024 and 2025); only the latest is used. It adds no points: 03b_registers.py
gives its type to OpenStreetMap schools in Changzhou whose normalised names match uniquely.

Unit. Matching is within the prefecture-level city (320400), the union of the geoBoundaries CHN ADM2 polygons listed in
PREFECTURES (see _cn_prefectures).

The export has no header row; the columns follow the field list on the dataset page: 举办者代码, 举办者名称, 是否新设立,
双语班, 所在区, 学校名称, 学校标识码, 城乡分类, 城乡类别, 办学类型代码, 办学类型名称, 属地代码, 属地教育行政部门,
更新时间.

Other Jiangsu portals were checked on 2026-12-04: Suzhou and Nanjing need a login to download, the provincial portal,
Wuxi, Nantong and Yangzhou did not answer or blocked the request.
"""
from __future__ import annotations

import csv
import io
import re
from collections import Counter

import duckdb

import common
from common import DropLog
from registers import _cn_prefectures as cnp
from registers import load_crosswalk, raw_dir, write_type_only

PAGE = "https://opendata.changzhou.gov.cn/open/index/apidetail/1757-city"
EXPORT = "https://opendata.changzhou.gov.cn/index.php?m=open&c=index&a=downtype"
FILE = "changzhou-schools-export-2026-12-04.csv"
COLUMNS = ["举办者代码", "举办者名称", "是否新设立", "双语班", "所在区", "学校名称", "学校标识码", "城乡分类", "城乡类别",
           "办学类型代码", "办学类型名称", "属地代码", "属地教育行政部门", "更新时间"]
META = {
    "source": "cn_jiangsu",
    "kind": "type_only",
    "country_iso3": "CHN",
    "name": "常州市全市中小学学校（机构）信息 (Changzhou primary and secondary schools), 2025",
    "publisher": "Changzhou Municipal Education Bureau (常州市教育局), via the Changzhou government open data portal",
    "url": PAGE,
    "download_urls": [EXPORT, cnp.cn_zhejiang.URL_BOUNDS],
    "licence": "Not stated (data marked 无条件开放, unconditionally open); geoBoundaries CHN ADM2: PDDL 1.0",
    "licence_url": None,
    "reference_year": 2025,
    "coverage": "Changzhou prefecture-level city, Jiangsu",
    "notes": ("Source: 常州市政府数据开放平台, dataset 1757 (updated 2026-01-04), downloaded 2026-12-04. Undocumented "
              "endpoint: the page's 导出当前数据 (export) button, POST " + EXPORT + " with form fields data_resid=1757, "
              "down_type=csv, datapage=1 and the page as Referer; one request, which returns the whole table as GB18030 "
              "CSV without a header. Snapshot of 2025-12-31 only. 民办 schools are private_unspecified."),
}

PREFECTURES = {
    "320400": ["17275852B46074982775581", "17275852B43126330817922", "17275852B11407259911678",
               "17275852B59245154361238"],
    # Changzhoushi, Wujinxian, Jintanshi, Liyangshi
}
LEVELS = {"小学": "primary", "小学教学点": "primary", "初级中学": "secondary", "高级中学": "secondary",
          "完全中学": "secondary", "职业高中学校": "secondary", "中等技术学校": "secondary",
          "九年一贯制学校": "multiple", "十二年一贯制学校": "multiple", "培智学校": "unknown", "聋人学校": "unknown",
          "盲人学校": "unknown", "其他特教学校": "unknown"}
PROVINCE = "江苏省"


def fetch(refresh: bool) -> None:
    common.fetch(EXPORT, raw_dir(META) / FILE, refresh=refresh, method="POST",
                 data={"datapage": "1", "data_filename": "", "data_keywords": "", "down_type": "csv", "pv": "0",
                       "data_resid": "1757"},
                 headers={"Referer": PAGE, "Origin": "https://opendata.changzhou.gov.cn"},
                 note="Changzhou 全市中小学学校（机构）信息, CSV export of the whole table (four yearly snapshots)")
    cnp.fetch_bounds(refresh)


def _date(text: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", text)[:3])


def build(log: DropLog) -> dict:
    src = META["source"]
    crosswalk = load_crosswalk(src)
    text = (raw_dir(META) / FILE).read_bytes().decode("gb18030").lstrip("﻿")
    records = [dict(zip(COLUMNS, r)) for r in csv.reader(io.StringIO(text)) if r]
    assert all(len(r) == len(COLUMNS) for r in records), "cn_jiangsu: unexpected column count"
    latest = max(_date(r["更新时间"]) for r in records)
    unmapped: Counter[str] = Counter()
    rows = []
    for r in sorted(records, key=lambda r: (r["学校标识码"], r["更新时间"])):
        sid = r["学校标识码"].strip()
        if _date(r["更新时间"]) != latest:
            continue   # earlier snapshots of the same register
        typ = r["办学类型名称"].strip()
        level = LEVELS.get(typ)
        if level is None:
            log.add(src, sid, "register_out_of_scope", f"type not in scope: {typ}")
            continue
        code = r["属地代码"].strip()
        unit = code[:4] + "00" if re.fullmatch(r"\d{12}", code) else None
        if unit not in PREFECTURES:
            log.add(src, sid, "register_no_municipality_or_name", f"administrative code {code!r}")
            continue
        raw = r["举办者名称"].strip()
        category = crosswalk.get(raw)
        if category is None:
            unmapped[raw] += 1
            category = {"mgmt_type": "unknown", "group": "unknown"}
        rows.append((src, sid, META["country_iso3"], unit, r["学校名称"].strip(), level, raw, category["mgmt_type"],
                     META["reference_year"], category["group"]))
    for value, count in sorted(unmapped.items()):
        log.add(src, value, "register_unmapped_management_value_flag", f"{count} schools")
    with duckdb.connect() as con:
        con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR,
            name VARCHAR, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR)""")
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        stats = write_type_only(con, "reg", META, log)
    stats["snapshot"] = "-".join(str(x) for x in latest)
    return stats


def admin_codes(lat, lon) -> list:
    return cnp.admin_codes(PREFECTURES, lat, lon)


def normalize(name) -> str:
    return cnp.normalize(name, PROVINCE)


def normalize_loose(name) -> str:
    return cnp.normalize_loose(name, PROVINCE)
