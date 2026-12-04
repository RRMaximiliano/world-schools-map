"""China, Shandong: Heze's register of primary and secondary schools (type-only register).

菏泽市各级各类学校基本信息, published by the Heze Municipal Education Bureau on the Shandong Public Data Open Platform
(data.sd.gov.cn), lists 2,019 schools with school type (办学类型), sponsor type (举办者类型), urban/rural group, county
and township names, but no codes or coordinates. Kindergartens are not in it. It adds no points: 03b_registers.py gives
its type to OpenStreetMap schools in Heze whose normalised names match uniquely.

Unit. The file names counties and development zones, not codes, so matching is within the prefecture-level city (code
371700), the union of the geoBoundaries CHN ADM2 polygons listed in PREFECTURES (see _cn_prefectures).

Other Shandong cities were checked on 2026-12-04 (see the China report): Yantai's and Weifang's coordinate files fit no
single datum and Weifang's lists most schools twice with different codes and points, so neither is used; Tai'an,
Dezhou, Qingdao, Jinan, Jining, Binzhou and Weihai publish lists without a public/private field or with partial cover.
"""
from __future__ import annotations

import csv
import io
from collections import Counter

import duckdb

import common
from common import DropLog
from registers import _cn_prefectures as cnp
from registers import load_crosswalk, raw_dir, write_type_only

CATALOG = "f4c3622452ef4d8a9f4511863422f09b"
DOC = "https://data.sd.gov.cn/rcservice/docouter?docid="
PARTS = {   # version 202506271823 (2,019 rows) comes in three parts: local file -> idInRc
    "heze-schools-202506271823_0.csv": "ADC0264DC3244809828776BAF826AA38",
    "heze-schools-202506271823_1.csv": "89F5A42603524E4887030632E06202C7",
    "heze-schools-202506271823_2.csv": "FF5BE503459C4036891DACF1CFDDDA0C",
}
META = {
    "source": "cn_shandong",
    "kind": "type_only",
    "country_iso3": "CHN",
    "name": "菏泽市各级各类学校基本信息 (Heze schools of all types, basic information), 2025",
    "publisher": "Heze Municipal Education Bureau (菏泽市教育局), via the Shandong Public Data Open Platform (山东公共数据开放平台)",
    "url": f"https://data.sd.gov.cn/portal/catalog/{CATALOG}",
    "download_urls": [DOC + i for i in PARTS.values()] + [cnp.cn_zhejiang.URL_BOUNDS],
    "licence": ("山东公共数据开放平台数据使用许可 (unconditionally open data may be freely used, spread and shared; "
                "results must cite the source); geoBoundaries CHN ADM2: PDDL 1.0"),
    "licence_url": f"https://data.sd.gov.cn/portal/catalog/{CATALOG}",
    "reference_year": 2025,
    "coverage": "Heze prefecture-level city, Shandong",
    "notes": ("Source: 山东公共数据开放平台, version of 2025-06-27 (three CSV parts), downloaded 2026-12-04. "
              "Undocumented endpoint: files are fetched from https://data.sd.gov.cn/rcservice/docouter?docid=<idInRc>, "
              "where the dataset page's download button redirects; three requests. No coordinates: it gives a type to "
              "OpenStreetMap schools in Heze whose names match uniquely. 民办 schools are private_unspecified."),
}

PREFECTURES = {
    "371700": ["17275852B17983837223036", "17275852B89808828265438", "17275852B27372587859268",
               "17275852B36689757932023", "17275852B37549313533883", "17275852B57791780751485",
               "17275852B88468623491072", "17275852B53595443021236", "17275852B55229175832107"],
    # Hezheshi (Mudan), Dingtaoxian, Caoxian, Danxian, Chengwuxian, Juyexian, Yunchengxian, Zhenchengxian (Juancheng),
    # Dongmingxian
}
LEVELS = {"小学": "primary", "小学教学点": "primary", "初级中学": "secondary", "高级中学": "secondary",
          "完全中学": "secondary", "调整后中等职业学校": "secondary", "调整后中职": "secondary",
          "职业高中学校": "secondary", "中等技术学校": "secondary",
          "九年一贯制学校": "multiple", "十二年一贯制学校": "multiple", "培智学校": "unknown", "聋人学校": "unknown",
          "盲人学校": "unknown", "其他特教学校": "unknown"}
PROVINCE = "山东省"


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for name, doc in PARTS.items():
        common.fetch(DOC + doc, d / name, refresh=refresh, note=f"Heze 各级各类学校基本信息, CSV part {name[-5]}")
    cnp.fetch_bounds(refresh)


def build(log: DropLog) -> dict:
    src = META["source"]
    crosswalk = load_crosswalk(src)
    records = []
    for name in sorted(PARTS):
        text = (raw_dir(META) / name).read_bytes().decode("gb18030").lstrip("﻿")
        records += list(csv.DictReader(io.StringIO(text)))
    unmapped: Counter[str] = Counter()
    rows = []
    for r in sorted(records, key=lambda r: r["机构名称"].strip()):
        school, typ = r["机构名称"].strip(), r["办学类型"].strip()
        sid = school   # no code in the file; names are unique
        level = LEVELS.get(typ)
        if level is None:
            log.add(src, sid, "register_out_of_scope", f"type not in scope: {typ}")
            continue
        raw = r["举办者类型"].strip()
        category = crosswalk.get(raw)
        if category is None:
            unmapped[raw] += 1
            category = {"mgmt_type": "unknown", "group": "unknown"}
        rows.append((src, sid, META["country_iso3"], "371700", school, level, raw, category["mgmt_type"],
                     META["reference_year"], category["group"]))
    for value, count in sorted(unmapped.items()):
        log.add(src, value, "register_unmapped_management_value_flag", f"{count} schools")
    with duckdb.connect() as con:
        con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR,
            name VARCHAR, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR)""")
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        dups = con.execute("SELECT source_id, count(*) FROM reg GROUP BY 1 HAVING count(*) > 1 ORDER BY 1").fetchall()
        for sid, n in dups:
            log.add(src, sid, "register_repeated_source_id", f"{n} rows with this name; kept the first")
        return write_type_only(con, "reg", META, log)


def admin_codes(lat, lon) -> list:
    return cnp.admin_codes(PREFECTURES, lat, lon)


def normalize(name) -> str:
    return cnp.normalize(name, PROVINCE)


def normalize_loose(name) -> str:
    return cnp.normalize_loose(name, PROVINCE)
