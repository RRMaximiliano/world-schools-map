"""Ningbo, Zhejiang: school locations for Ninghai County's primary provision.

The county publishes the coordinates and national school code. Keep schools whose code is in the 2024 Zhejiang
school register for Ninghai (330226), and take their sponsor type from that register. The export's primary level
describes the provision listed at the point, including the primary provision of a combined school.

The export does not name a datum. Three unambiguous same-school checks against OpenStreetMap (Xidian Central,
Guanlan and Wenzheng primary schools) give distances of 39, 63 and 44 m as WGS84, versus 507, 447 and 521 m after
a GCJ-02 conversion. Keep the reported coordinates as WGS84. The export rounds longitude to three decimal places.
"""
from __future__ import annotations

import csv
import json
import zipfile

import common
from common import DropLog
from registers import cn_zhejiang, raw_dir
from registers._point_rows import build_points

DATASET = "LPhev5gbq5Juepkteo0QSg%3D%3D"
PAGE = "https://data.zjzwfw.gov.cn/dopServer/#/datadetail?id=" + DATASET
URL = ("https://data.zjzwfw.gov.cn/nb_api/ftp/downloadFile3?url=/private/uploadFile/"
       "dbc5e5f0-5840-4100-b952-950f5240b215/2025-04-27/DD868204-4EDC-C5C3-C471-7F3956EBAD1BJSONAll.zip")
FILE = "ninghai-primary-json-2025-04-27.zip"
COUNTY = "330226"
BBOX = (121.05, 121.85, 28.95, 29.70)

META = {
    "source": "cn_ningbo",
    "country_iso3": "CHN",
    "name": "宁海县小学信息 (Ninghai County primary schools), 2025",
    "publisher": "Ninghai County (宁海县), via the Zhejiang Public Data Open Platform (浙江省数据开放平台)",
    "url": PAGE,
    "download_urls": [URL, *cn_zhejiang.META["download_urls"][:2]],
    "licence": ("浙江省数据开放平台数据开放授权许可使用协议 (allows copying, publication, use and sharing; requires "
                "platform and download-date attribution, filing the use with the platform, and passing the terms "
                "through to downstream users)"),
    "licence_url": PAGE,
    "reference_year": 2025,
    "coverage": "Ninghai County, Ningbo (Zhejiang), primary provision confirmed by the provincial register",
    "notes": ("Source: 浙江省数据开放平台, downloaded 2026-12-04. The JSON export has school coordinates and "
              "identification codes. School codes are joined to Zhejiang's 2024 register within Ninghai County to "
              "verify coverage and obtain management. Coordinates are rounded and read as WGS84."),
}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh,
                 note="Ninghai County 宁海县小学信息, JSON export dated 2025-04-27")
    province = raw_dir(cn_zhejiang.META)
    common.fetch(cn_zhejiang.DETAIL_URL, province / cn_zhejiang.DETAIL_FILE, refresh=refresh, method="POST",
                 note="Zhejiang open data platform: dataset detail with the current file links (dataDownloadList)")
    url, name = cn_zhejiang._csv_link()
    common.fetch(url, province / name, refresh=refresh, note="Zhejiang 学校基本信息, CSV export")


def build(log: DropLog) -> dict:
    source = META["source"]
    _, name = cn_zhejiang._csv_link()
    with (raw_dir(cn_zhejiang.META) / name).open(encoding="utf-8-sig", newline="") as handle:
        province = {r["学校标识码"].strip(): r for r in csv.DictReader(handle)
                    if r["行政区划代码"].strip().startswith(COUNTY) and r["办学类型"].strip() in cn_zhejiang.LEVELS}
    with zipfile.ZipFile(raw_dir(META) / FILE) as archive:
        member, = [entry for entry in archive.infolist() if not entry.is_dir()]
        schools = json.loads(archive.read(member))

    rows = []
    for school in sorted(schools, key=lambda row: row["xxdm"].strip()):
        code, name, typ = (school[key].strip() for key in ("xxdm", "xxmc", "bxlx"))
        if typ not in cn_zhejiang.LEVELS:
            log.add(source, code, "register_out_of_scope", typ)
            continue
        reference = province.get(code)
        if reference is None:
            log.add(source, code, "register_not_in_current_register", f"{name}: code absent from the county register")
            continue
        rows.append((code, name, cn_zhejiang.LEVELS[typ], reference["举办者类型"].strip(),
                     school["jgwd"], school["jgjd"]))
    return build_points(rows, META, BBOX, log)
