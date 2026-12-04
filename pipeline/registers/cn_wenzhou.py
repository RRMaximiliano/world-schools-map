"""China, Wenzhou: primary, junior secondary and senior secondary school locations (point register).

Wenzhou's natural resources and planning bureau publishes three location files on the Zhejiang Public Data Open
Platform: 小学地理位置信息 (primary), 初中地理位置信息 (junior secondary) and 温州市高中地理位置信息 (senior secondary).
Each row is a school with its name, address and a point; there is no level or management field, so the level comes
from the file.

Coordinates. WGS84 (CGCS2000), unlike Hangzhou's GCJ-02 list. Against OpenStreetMap schools with the same name (111
unique exact matches across the three files, checked 2026-12-04) the median distance is 49-64 m read as WGS84, 521-541 m
after a GCJ-02 shift and about 1,080 m as BD-09; WGS84 is the best fit for every one of the 111. The header names are
not reliable (the senior file labels longitude 坐标Y轴, the primary file labels it 坐标X轴), so longitude and latitude
are told apart by value: longitude is the value above 90.

Scope and management. The files are a place-names layer, not a register: besides current schools they hold campuses,
informal names ('平阳三中') and former village schools ('原小学', '坳后村老学校'). Only rows that the Zhejiang provincial
register (cn_zhejiang, 2024) confirms are kept: the normalised name, the loose name (brackets and leading place names
removed) or, for a campus ('...小学南校区'), the school's name must match exactly one in-scope register school in Wenzhou
(prefecture 330300). Kept rows take the register's 举办者类型 through pipeline/crosswalks/cn_zhejiang.csv. The other
rows (843 of 1,834 on 2026-12-04, including some current schools listed under informal names) are logged as
register_not_in_current_register.

Sites. Rows matched to the same register school within 300 m (a nine-year school in the primary and junior files) are
one site with level 'multiple'; campuses of one school at different points stay separate points.
"""
from __future__ import annotations

import csv
import io
import math
import re
import unicodedata
import zipfile
from collections import Counter

import duckdb

import common
from common import DropLog
from registers import cn_zhejiang, load_crosswalk, raw_dir, write_points

BASE = "https://data.wenzhou.gov.cn/jdop_front/resource/data/"
FILES = {   # key -> (download URL, local file, level, dataset id on the Zhejiang platform)
    "primary": (BASE + "downloadNew.do?fileType=csv&iid=5306", "wenzhou-primary-2026-07-23.zip", "primary",
                "RqQyWfhAmLtIwkY1rDuSaw%3D%3D"),
    "junior": (BASE + "downloadNew.do?fileType=csv&iid=6208", "wenzhou-junior-2026-07-23.zip", "secondary",
               "RKta4uws66%2B_Jkn8%2BFvbHA%3D%3D"),
    "senior": (BASE + "download.do?fileType=csv&iid=5308", "wenzhou-senior-2026-04-02.zip", "secondary",
               "p999urcWYadULqPeFUnZEw%3D%3D"),
}
PAGE = "https://data.zjzwfw.gov.cn/dopServer/#/datadetail?id="
META = {
    "source": "cn_wenzhou",
    "country_iso3": "CHN",
    "name": "温州市小学、初中、高中地理位置信息 (Wenzhou primary, junior and senior secondary school locations)",
    "publisher": ("Wenzhou Municipal Bureau of Natural Resources and Planning (温州市自然资源和规划局), via the Zhejiang "
                  "Public Data Open Platform (浙江省数据开放平台)"),
    "url": PAGE + FILES["primary"][3],
    "download_urls": [v[0] for v in FILES.values()],
    "licence": ("浙江省数据开放平台数据开放授权许可使用协议 (free copying, publication and sharing with attribution to "
                "the platform and the download date)"),
    "licence_url": PAGE + FILES["primary"][3],
    "reference_year": 2026,
    "coverage": "Wenzhou (Zhejiang), schools confirmed by the provincial register",
    "notes": ("Source: 浙江省数据开放平台 (Wenzhou catalogue; primary and junior files updated 2026-07-23, senior "
              "2026-04-02), downloaded 2026-12-04; the links point to the Wenzhou portal's file store. Coordinates are "
              "WGS84. Kept only where the Zhejiang provincial register (cn_zhejiang) confirms the school by a unique name "
              "within Wenzhou; public or private comes from that register."),
}

BBOX = (119.30, 121.40, 27.00, 28.60)   # Wenzhou, WGS84 (west, east, south, north)
SAME_SITE_M = 300
WENZHOU = "330300"


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for key, (url, name, _, _) in FILES.items():
        common.fetch(url, d / name, refresh=refresh, note=f"Wenzhou {key} school locations, CSV in a zip")
    # The provincial register (management type), shared with cn_zhejiang; its boundary file is not needed here.
    zd = raw_dir(cn_zhejiang.META)
    common.fetch(cn_zhejiang.DETAIL_URL, zd / cn_zhejiang.DETAIL_FILE, refresh=refresh, method="POST",
                 note="Zhejiang open data platform: dataset detail with the current file links (dataDownloadList)")
    url, name = cn_zhejiang._csv_link()
    common.fetch(url, zd / name, refresh=refresh, note="Zhejiang 学校基本信息, CSV export")


def _read(name: str) -> list[dict]:
    with zipfile.ZipFile(raw_dir(META) / name) as z:
        members = [i for i in z.infolist() if not i.is_dir()]
        assert len(members) == 1, f"cn_wenzhou: expected one file in {name}"
        raw = z.read(members[0])
    return list(csv.DictReader(io.StringIO(raw.decode("gb18030").lstrip("﻿"))))


def _point(r: dict) -> tuple[float, float] | None:
    """(lat, lon) from the two coordinate columns, whichever way round they are labelled."""
    vals = []
    for col in ("坐标X轴", "坐标Y轴"):
        try:
            v = float((r.get(col) or "").strip())
        except ValueError:
            return None
        if not math.isfinite(v):
            return None
        vals.append(v)
    lon, lat = max(vals), min(vals)
    return (lat, lon) if lon > 90 else None


CAMPUS = re.compile(r"^(.*?(?:小学|中学|学校|初中|高中))[^()（）]*?校区$")


def _register() -> list[tuple[str, dict]]:
    """Wenzhou's in-scope schools in the provincial register: (raw 举办者类型, row)."""
    _, name = cn_zhejiang._csv_link()
    with open(raw_dir(cn_zhejiang.META) / name, encoding="utf-8-sig", newline="") as f:
        return [r for r in csv.DictReader(f) if r["行政区划代码"].strip().startswith(WENZHOU[:4])
                and r["办学类型"].strip() in cn_zhejiang.LEVELS]


def _matcher(register: list[dict]):
    """Return match(name) -> (pass, register row) or None. Passes: exact normalised name, loose name (brackets and
    leading place names removed), then a campus name ('...小学南校区') reduced to its school. A key must occur once
    among the register schools."""
    keyfuns = [("full", cn_zhejiang.normalize), ("loose", cn_zhejiang.normalize_loose)]
    index = []
    for pname, kf in keyfuns:
        keys = Counter(kf(r["学校名称"]) for r in register)
        index.append((pname, kf, {kf(r["学校名称"]): r for r in register if kf(r["学校名称"]) and keys[kf(r["学校名称"])] == 1}))

    def match(name: str):
        for pname, kf, idx in index:
            if kf(name) in idx:
                return pname, idx[kf(name)]
        m = CAMPUS.match(cn_zhejiang.PAREN.sub("", unicodedata.normalize("NFKC", name)))
        if m:
            for pname, kf, idx in index:
                if kf(m[1]) in idx:
                    return f"campus_{pname}", idx[kf(m[1])]
        return None
    return match


def _dist(a: tuple, b: tuple) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(h))


def build(log: DropLog) -> dict:
    src = META["source"]
    xw = load_crosswalk("cn_zhejiang")
    match = _matcher(_register())
    west, east, south, north = BBOX
    sites: list[list] = []
    by_school: dict[str, list[list]] = {}
    passes: Counter[str] = Counter()
    unmapped: Counter[str] = Counter()
    for key, (_, name, level, _) in FILES.items():
        rows = _read(name)
        for r in sorted(rows, key=lambda r: int(r.get("编号") or r.get("ID"))):
            sid = f"{key}:{(r.get('编号') or r.get('ID')).strip()}"
            school = r["名称"].strip()
            pt = _point(r)
            if pt is None:
                log.add(src, sid, "register_invalid_or_missing_coordinates", f"{r.get('坐标X轴')},{r.get('坐标Y轴')}")
                continue
            lat, lon = pt
            if not (west <= lon <= east and south <= lat <= north):
                log.add(src, sid, "register_coordinates_outside_country", f"Outside Wenzhou: {lat},{lon}")
                continue
            hit = match(school)
            if hit is None:
                log.add(src, sid, "register_not_in_current_register",
                        f"{school!r} not found once in the 2024 provincial register (Wenzhou); may be closed or renamed")
                continue
            pname, reg = hit
            code = reg["学校标识码"].strip()
            same = next((s for s in by_school.get(code, []) if _dist(s[3:5], (lat, lon)) <= SAME_SITE_M), None)
            if same is not None:
                same[5] = same[5] if same[5] == level else "multiple"
                log.add(src, sid, "register_collapsed_to_site", f"Same register school {code} and point as {same[0]}")
                continue
            passes[pname] += 1
            raw = reg["举办者类型"].strip()
            cat = xw.get(raw)
            if cat is None:
                unmapped[raw] += 1
                cat = {"mgmt_type": "unknown", "group": "unknown"}
            rec = [sid, code, school, lat, lon, level, raw, cat["mgmt_type"], cat["group"]]
            by_school.setdefault(code, []).append(rec)
            sites.append(rec)
    for value, count in sorted(unmapped.items()):
        log.add(src, value, "register_unmapped_management_value_flag", f"{count} schools")
    rows = [(src, sid, META["country_iso3"], lat, lon, level, raw, mt, META["reference_year"], school, grp)
            for sid, _, school, lat, lon, level, raw, mt, grp in sites]
    with duckdb.connect() as con:
        con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE,
            lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR,
            "group" VARCHAR)""")
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        stats = write_points(con, "reg", META, log)
    stats["n_by_match_pass"] = dict(sorted(passes.items()))
    return stats
