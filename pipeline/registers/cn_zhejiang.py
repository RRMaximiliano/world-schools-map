"""China, Zhejiang: the provincial 学校基本信息 (school basic information) register (type-only register).

The register lists every school in the province with its 10-digit school identification code (学校标识码), school type
(办学类型), sponsor type (举办者类型) and 12-digit village-level administrative code (行政区划代码), but no coordinates.
It adds no points: 03b_registers.py gives its type to OpenStreetMap schools in the same prefecture-level city whose
normalised names match uniquely. The export holds one cohort, 年度 2024 (records refreshed June 2025).

Scope. Kept: 小学 and 小学教学点 (primary teaching points, physical sites the national count does not number as
schools) -> primary; 初级中学, 高级中学, 完全中学, 职业高中学校, 中等技术学校, 其他中职机构 -> secondary; 九年一贯制
and 十二年一贯制 -> multiple; special schools (培智, 聋人, 盲人, 其他特教) -> unknown level. Dropped: kindergartens,
adult secondary schools (成人中等专业学校) and higher education.

Units. The first four digits of 行政区划代码 give the prefecture-level city (11 in Zhejiang). The only open polygons
found for Chinese county-level units are geoBoundaries' CHN ADM2 layer (source: National Administration of Surveying,
Mapping and Geoinformation, PDDL). Its units are older than today's (for example Yuhangxian, Shaoxingxian, Quxian) and
generalised: central Wenzhou falls inside the Yongjia polygon. Matching at county level would therefore put about 4%
of schools in the wrong unit, so the module matches within prefecture-level cities, each the union of the old county
polygons listed in PREFECTURES. Checked on 2026-12-03 against OpenStreetMap schools whose names match a register school
exactly and uniquely: 762 of 765 lie inside the polygon union of their register prefecture.
"""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from collections import Counter
from functools import lru_cache

import duckdb
import numpy as np
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only

DATASET = "7nRF7FffQby50uLOGOJJoQ%3D%3D"
DETAIL_URL = f"https://data.zjzwfw.gov.cn/dopServer/dataCatalog/dataSetDetail/{DATASET}"
DETAIL_FILE = "zj-dataset-detail.json"
URL_BOUNDS = ("https://www.geoboundaries.org/data/snapshots/"
              "1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc/"
              "gbOpen/CHN/ADM2/geoBoundaries-CHN-ADM2.geojson")
FILE_BOUNDS = "geoBoundaries-CHN-ADM2.geojson"

META = {
    "source": "cn_zhejiang",
    "kind": "type_only",
    "country_iso3": "CHN",
    "name": "学校基本信息 (Zhejiang school basic information), 2024",
    "publisher": "Zhejiang Provincial Data Bureau, Zhejiang Public Data Open Platform (浙江省数据开放平台)",
    "url": "https://data.zjzwfw.gov.cn/dopServer/#/datadetail?id=" + DATASET,
    "download_urls": [DETAIL_URL, "https://data.zjzwfw.gov.cn/dopServer/storageFile/dataFileDownload/"
                      "02a27aa7312849ffbdbda97a0848e819", URL_BOUNDS],
    "licence": ("浙江省数据开放平台数据开放授权许可使用协议 (free copying, publication and sharing with attribution "
                "to the platform and the download date); geoBoundaries CHN ADM2: PDDL 1.0"),
    "licence_url": "https://data.zjzwfw.gov.cn/dopServer/#/datadetail?id=" + DATASET,   # agreement shown on the page
    "reference_year": 2024,
    "coverage": "Zhejiang province",
    "notes": ("Source: 浙江省数据开放平台, downloaded 2026-12-03. Undocumented endpoint: the current file link is read "
              "from POST " + DETAIL_URL + " (dataDownloadList), the JSON behind the dataset page; one request. Every "
              "primary and secondary school in Zhejiang for 2024, without coordinates: it gives a type to "
              "OpenStreetMap schools whose prefecture-level city and name match uniquely. 民办 (privately run) "
              "schools are private_unspecified because the register does not say how they are funded."),
}

# Prefecture-level city (first four digits of the code + '00') -> geoBoundaries CHN ADM2 shapeIDs of the old county
# units that make it up today. Names follow each line.
PREFECTURES = {
    "330100": ["17275852B71370953459893", "17275852B80148882172064", "17275852B66962615782513",
               "17275852B53059710714494", "17275852B56334810083917", "17275852B78492057192398",
               "17275852B42869172782924", "17275852B95109993079714"],
    # Hangzhoushi, Yuhangxian, Xiaoshanshi, Fuyangshi, Linanxian, Tongluxian, Cunanxian, Jiandeshi
    "330200": ["17275852B47532353262214", "17275852B28001364673929", "17275852B16277870573564",
               "17275852B40414648244388", "17275852B90975196028640", "17275852B75685650180995",
               "17275852B15154532755577"],
    # Ningboshi, Yingxian, Fenghuashi, Xiangshanxian, Ninghaixian, Yuyaoshi, Cixishi
    "330300": ["17275852B29365851049062", "17275852B43707425356039", "17275852B12443275471591",
               "17275852B60568982990722", "17275852B69233894766016", "17275852B31753067259114",
               "17275852B8657294857468", "17275852B3879764169207", "17275852B82537963815987"],
    # Wenzhoushi, Ouhaixian, Yongjiaxian, Pingyangxian, Changnanxian (Cangnan, with Longgang), Wenchengxian,
    # Taishunxian, Ruianshi, Leqingxian
    "330400": ["17275852B78816749784203", "17275852B19798754149723", "17275852B71290929913135",
               "17275852B57618783853866", "17275852B97964298438185", "17275852B3726458161276"],
    # Jiaxingshi, Jiashanxian, Haiyanxian, Hainingshi, Pinghushi, Tongxiangshi
    "330500": ["17275852B92006637325800", "17275852B31429968474935", "17275852B2433692358799",
               "17275852B2047862171292"],
    # Huzhoushi, Deqingxian, Changxingxian, Anjixian
    "330600": ["17275852B90270417137698", "17275852B98379602519550", "17275852B7795452989931",
               "17275852B50974554768856", "17275852B26545854509310", "17275852B46998996515844"],
    # Shaoxingshi, Shaoxingxian, Shangyushi, Xinchangxian, Zhujishi, Shengxian
    "330700": ["17275852B71369345081906", "17275852B82056417042325", "17275852B27557602684751",
               "17275852B38667129164520", "17275852B41425356149959", "17275852B71820490263286",
               "17275852B47804746725670", "17275852B93478142128701"],
    # Jinhuashi, Wuyixian, Pujiangxian, Pananxian, Lanxishi, Yiwushi, Dongyangshi, Yongkangshi
    "330800": ["17275852B8079983127742", "17275852B85014187933164", "17275852B23032274093284",
               "17275852B62466362466217", "17275852B50934595514046", "17275852B46630816811728"],
    # Quxian (two units), Changshanxian, Kaihuaxian, Longyouxian, Jiangshanshi
    "330900": ["17275852B13333769593378", "17275852B91399175623236", "17275852B98852550499473"],
    # Zhoushanshi, Daishanxian, Shengsixian
    "331000": ["17275852B23391188567726", "17275852B37463175613953", "17275852B98717202018932",
               "17275852B77187634403002", "17275852B62298947029961", "17275852B40934974334003",
               "17275852B49260746635311"],
    # Taizhoushi, Sanmenxian, Tiantaixian, Xianjuxian, Wenlingshi, Linhaishi, Yuhuanxian
    "331100": ["17275852B87182296846240", "17275852B98251292892168", "17275852B80322806028087",
               "17275852B26344796891704", "17275852B89940388970234", "17275852B6292026436391",
               "17275852B47416526759176", "17275852B85592550914884", "17275852B73340521246225"],
    # Lishuishi, Qingtianxian, Jinyunxian, Suichangxian, Songyangxian, Yunhexian, Qingyuanxian, Jingning, Longquanshi
}

LEVELS = {"小学": "primary", "小学教学点": "primary", "初级中学": "secondary", "高级中学": "secondary",
          "完全中学": "secondary", "职业高中学校": "secondary", "中等技术学校": "secondary", "其他中职机构": "secondary",
          "九年一贯制学校": "multiple", "十二年一贯制学校": "multiple", "培智学校": "unknown", "聋人学校": "unknown",
          "盲人学校": "unknown", "其他特教学校": "unknown"}
OUT_OF_SCOPE = {"幼儿园": "kindergarten", "成人中等专业学校": "adult secondary school"}
HIGHER = {"大学", "学院", "独立学院", "高等专科学校", "高等职业学校", "职业本科", "职工高校", "教育学院", "广播电视大学"}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(DETAIL_URL, d / DETAIL_FILE, refresh=refresh, method="POST",
                 note="Zhejiang open data platform: dataset detail with the current file links (dataDownloadList)")
    url, name = _csv_link()
    common.fetch(url, d / name, refresh=refresh, note="Zhejiang 学校基本信息, CSV export")
    common.fetch(URL_BOUNDS, d / FILE_BOUNDS, refresh=refresh,
                 note="geoBoundaries CHN ADM2 (county-level, PDDL), snapshot 1c423398")
    _tree.cache_clear()


def _csv_link() -> tuple[str, str]:
    """(URL, local file name) of the CSV in the cached dataset detail; the name carries the export date."""
    detail = json.loads((raw_dir(META) / DETAIL_FILE).read_text(encoding="utf-8"))
    files = [f for f in detail["result"]["dataDownloadList"] if f["fileType"] == "Csv"]
    assert len(files) == 1, f"cn_zhejiang: expected one CSV export, found {len(files)}"
    stamp = re.search(r"(\d{8})", files[0]["fileName"])
    assert stamp, f"cn_zhejiang: no date in export name {files[0]['fileName']!r}"
    return files[0]["filePath"], f"zhejiang-schools-{stamp[1]}.csv"


def build(log: DropLog) -> dict:
    src = META["source"]
    crosswalk = load_crosswalk(src)
    _, name = _csv_link()
    with open(raw_dir(META) / name, encoding="utf-8-sig", newline="") as f:
        records = sorted(csv.DictReader(f), key=lambda r: r["学校标识码"])
    unmapped: Counter[str] = Counter()
    rows = []
    for r in records:
        sid, typ = r["学校标识码"].strip(), r["办学类型"].strip()
        if typ in OUT_OF_SCOPE or typ in HIGHER:
            log.add(src, sid, "register_out_of_scope", OUT_OF_SCOPE.get(typ, f"higher education: {typ}"))
            continue
        level = LEVELS.get(typ)
        if level is None:
            log.add(src, sid, "register_out_of_scope", f"type not in scope: {typ}")
            continue
        code = r["行政区划代码"].strip()
        unit = code[:4] + "00" if re.fullmatch(r"33\d{10}", code) else None
        if unit not in PREFECTURES:
            log.add(src, sid, "register_no_municipality_or_name", f"administrative code {code!r}")
            continue
        raw = r["举办者类型"].strip()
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
        return write_type_only(con, "reg", META, log)


# --------------------------------------------------------------------------- prefecture of a point

@lru_cache(maxsize=1)
def _tree():
    layer = json.loads((raw_dir(META) / FILE_BOUNDS).read_text(encoding="utf-8"))
    shapes = {f["properties"]["shapeID"]: shapely.geometry.shape(f["geometry"]) for f in layer["features"]}
    codes = sorted(PREFECTURES)
    missing = [i for c in codes for i in PREFECTURES[c] if i not in shapes]
    assert not missing, f"cn_zhejiang: shapeIDs not in the boundary file: {missing}"
    geoms = [shapely.union_all([shapes[i] for i in PREFECTURES[c]]) for c in codes]
    return np.array(codes, dtype=object), shapely.STRtree(geoms)


def admin_codes(lat, lon) -> list:
    """Prefecture-level city code ('330100' ...) of the polygon union containing each point, else None.

    A point on a shared border takes the lowest code."""
    codes, tree = _tree()
    pts = shapely.points(np.asarray(lon, dtype=float), np.asarray(lat, dtype=float))
    out: list = [None] * len(pts)
    pi, gi = tree.query(pts, predicate="intersects")
    for p, c in sorted(zip(pi.tolist(), codes[gi].tolist())):
        if out[p] is None:
            out[p] = c
    return out


# --------------------------------------------------------------------------- name normalisers

PAREN = re.compile(r"[(（][^)）]*[)）]")
ADMIN_PREFIX = re.compile(r"^(?:[一-鿿]{1,3}?[市县区])+")


def normalize(name) -> str:
    """Full width to half width (NFKC), punctuation and spaces removed, a leading '浙江省' removed."""
    s = unicodedata.normalize("NFKC", name or "")
    return re.sub(r"[\W_]+", "", s).removeprefix("浙江省")


def normalize_loose(name) -> str:
    """Second pass: also drop bracketed text (campus or alias notes) and leading city, county or district names, so
    'Hangzhou City Wenxi Middle School' (杭州市文溪中学) and '文溪中学' agree. Keys under four characters give none.

    Dry run on 2026-12-03 against the OpenStreetMap extract: 766 unique matches with normalize(), 910 more with this
    key; a sample of 40 pairs read by hand were all the same school."""
    s = PAREN.sub("", unicodedata.normalize("NFKC", name or ""))
    s = re.sub(r"[\W_]+", "", s).removeprefix("浙江省")
    s = ADMIN_PREFIX.sub("", s)
    return s if len(s) >= 4 else ""
