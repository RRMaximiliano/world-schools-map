"""China, Hangzhou: primary and junior secondary school campuses of the Hangzhou Education Bureau (point register).

杭州市小学和初中学校（校区）信息 lists one row per campus with the school identification code (学校机构标识码), campus
name, school type, sponsor type (举办者类型: 非民办 / 民办) and longitude and latitude. It covers the education bureaus
of every district and county of Hangzhou except Yuhang and Linping, and has no senior high schools except a few
private schools that run all grades.

Coordinates. The file gives longitude and latitude without naming the datum. They are GCJ-02, the obfuscated datum that
Chinese law requires for published maps: against OpenStreetMap schools with the same name (177 unique exact matches,
checked 2026-12-03) the median distance is 521 m read as WGS84 and 38 m after the GCJ-02 to WGS84 conversion below
(BD-09 gives 920 m). gcj02_to_wgs84() inverts the published GCJ-02 forward formula by fixed-point iteration, to well
under a centimetre.

Sites. A school's campuses are separate rows and stay separate points (source_id '<code>:<campus>'). Two campuses of one
school at the same point are collapsed. Two rows carry the placeholder point (120, 30) and are dropped as missing.
"""
from __future__ import annotations

import csv
import math
from collections import Counter

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL = "https://data.hangzhou.gov.cn/dop/upload/2701549/download.action"
FILE = "hangzhou-campuses-2026-07.csv"
CATALOG = "i9ha_mKs%2B4aU_5OY4lxcBg%3D%3D"
META = {
    "source": "cn_hangzhou",
    "country_iso3": "CHN",
    "name": "杭州市小学和初中学校（校区）信息 (Hangzhou primary and junior secondary school campuses)",
    "publisher": "Hangzhou Municipal Education Bureau, via the Zhejiang Public Data Open Platform (浙江省数据开放平台)",
    "url": "https://data.zjzwfw.gov.cn/dopServer/#/dataCatalogDetail?id=" + CATALOG,
    "download_urls": [URL],
    "licence": ("浙江省数据开放平台数据开放授权许可使用协议 (free copying, publication and sharing with attribution to "
                "the platform and the download date)"),
    "licence_url": "https://data.zjzwfw.gov.cn/dopServer/#/dataCatalogDetail?id=" + CATALOG,
    "reference_year": 2026,
    "coverage": "primary and lower secondary campuses in Hangzhou, except Yuhang and Linping",
    "notes": ("Source: 浙江省数据开放平台 (Hangzhou catalogue, updated 2026-07-21), downloaded 2026-12-03. The download "
              "link redirects to the Hangzhou portal's file store. Coordinates are GCJ-02 and converted to WGS84. "
              "非民办 (not privately run) is coded public; 民办 is private_unspecified because funding is not "
              "recorded. Senior high schools are not in the list."),
}

LEVELS = {"小学": "primary", "初中": "secondary", "完全中学": "secondary", "九年一贯制": "multiple",
          "十二年一贯制": "multiple"}
BBOX = (118.30, 120.80, 29.10, 30.60)   # Hangzhou, WGS84 (west, east, south, north)
PLACEHOLDER = {(120.0, 30.0)}


def fetch(refresh: bool) -> None:
    common.fetch(URL, raw_dir(META) / FILE, refresh=refresh,
                 note="Hangzhou primary and junior secondary school campuses (catalogue updated 2026-07-21)")


# --------------------------------------------------------------------------- GCJ-02 -> WGS84

_A, _EE = 6378245.0, 0.00669342162296594323   # Krasovsky 1940 ellipsoid used by the GCJ-02 formula


def _offset_lat(x: float, y: float) -> float:
    r = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    r += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    r += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    r += (160.0 * math.sin(y / 12.0 * math.pi) + 320.0 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return r


def _offset_lon(x: float, y: float) -> float:
    r = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    r += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    r += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    r += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return r


def wgs84_to_gcj02(lat: float, lon: float) -> tuple[float, float]:
    """The published GCJ-02 forward transform (valid inside mainland China)."""
    dlat, dlon = _offset_lat(lon - 105.0, lat - 35.0), _offset_lon(lon - 105.0, lat - 35.0)
    rad = math.radians(lat)
    magic = 1 - _EE * math.sin(rad) ** 2
    sq = math.sqrt(magic)
    dlat = dlat * 180.0 / ((_A * (1 - _EE)) / (magic * sq) * math.pi)
    dlon = dlon * 180.0 / (_A / sq * math.cos(rad) * math.pi)
    return lat + dlat, lon + dlon


def gcj02_to_wgs84(lat: float, lon: float) -> tuple[float, float]:
    """Inverse of wgs84_to_gcj02 by fixed-point iteration: stops when the forward image is within 1e-10 degrees."""
    wlat, wlon = lat, lon
    for _ in range(20):
        glat, glon = wgs84_to_gcj02(wlat, wlon)
        dlat, dlon = glat - lat, glon - lon
        wlat, wlon = wlat - dlat, wlon - dlon
        if abs(dlat) < 1e-10 and abs(dlon) < 1e-10:
            break
    return wlat, wlon


# The eviltransform test vector: WGS84 (31.1774276, 121.5272106) -> GCJ-02 (31.17530398364597, 121.531541859215).
assert abs(wgs84_to_gcj02(31.1774276, 121.5272106)[0] - 31.17530398364597) < 1e-12


def _number(text: str) -> float | None:
    try:
        v = float((text or "").strip())
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def build(log: DropLog) -> dict:
    src = META["source"]
    crosswalk = load_crosswalk(src)
    with open(raw_dir(META) / FILE, encoding="utf-8-sig", newline="") as f:
        records = list(csv.DictReader(f))
    west, east, south, north = BBOX
    sites: dict[tuple, list] = {}
    unmapped: Counter[str] = Counter()
    for r in sorted(records, key=lambda r: (r["学校机构标识码"], r["校区名称"] or "", r["经度"] or "", r["维度"] or "")):
        code, campus = r["学校机构标识码"].strip(), (r["校区名称"] or "").strip()
        sid = f"{code}:{campus}" if campus else code
        typ = r["学校类型"].strip()
        level = LEVELS.get(typ)
        if level is None:
            log.add(src, sid, "register_out_of_scope", f"type not in scope: {typ}")
            continue
        lon, lat = _number(r["经度"]), _number(r["维度"])
        if lon is not None and lat is not None and (lon, lat) in PLACEHOLDER:
            log.add(src, sid, "register_placeholder_coordinates", f"{lat},{lon}; treated as missing")
            lon = lat = None
        if lon is not None and lat is not None:
            lat, lon = gcj02_to_wgs84(lat, lon)
            if not (west <= lon <= east and south <= lat <= north):
                log.add(src, sid, "register_coordinates_outside_country", f"Outside Hangzhou: {lat},{lon}")
                continue
        raw = r["举办者类型"].strip()
        category = crosswalk.get(raw)
        if category is None:
            unmapped[raw] += 1
            category = {"mgmt_type": "unknown", "group": "unknown"}
        name = r["学校机构名称"].strip() + (f"（{campus}）" if campus else "")
        key = (code, lat, lon) if lat is not None else (sid,)
        if key in sites:
            previous = sites[key]
            previous[5] = level if previous[5] == level else "multiple"
            log.add(src, sid, "register_collapsed_to_site", f"Same school code and point as {previous[1]}")
            continue
        sites[key] = [src, sid, META["country_iso3"], lat, lon, level, raw, category["mgmt_type"],
                      META["reference_year"], name, category["group"]]
    for value, count in sorted(unmapped.items()):
        log.add(src, value, "register_unmapped_management_value_flag", f"{count} schools")
    rows = [tuple(v) for v in sites.values()]
    points = Counter((r[3], r[4]) for r in rows if r[3] is not None)
    for r in rows:
        if r[3] is not None and points[(r[3], r[4])] > 1:
            log.add(src, r[1], "register_shared_coordinates_flag", "Different school codes share a point")
    with duckdb.connect() as con:
        con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE,
            lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR,
            "group" VARCHAR)""")
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
