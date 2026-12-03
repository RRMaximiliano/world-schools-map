"""Korea: national elementary, middle and high school location standard data (전국초중등학교위치표준데이터).

Published on data.go.kr as public-data standard 15021148 (provider: Korea Educational Facilities Safety Service,
on behalf of the Ministry of Education). The portal's open JSON download needs no key and returns at most
perPage rows per page; fetch() saves every page, starting at 1, until a page comes back short.

Columns used: SCHOOL_ID, SCHOOL_NM, SCHOOL_SE (학교급구분), FOND_TYPE (설립형태), BNHH_SE (본교/분교),
OPER_STTUS (운영상태), LATITUDE, LONGITUDE, REFERENCE_DATE. Branch schools (분교) are kept as separate locations.
"""
from __future__ import annotations

import json

import duckdb
import numpy as np

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

BASE = ("https://www.data.go.kr/download/standard.json?publicDataPk=15021148"
        "&svcTableNm=tn_pubr_public_elesch_mskul_lc_svc&totalCount=12004&perPage={per}&page={page}")
PER_PAGE = 10000
COLS = ["SCHOOL_ID", "SCHOOL_NM", "SCHOOL_SE", "FOND_TYPE", "BNHH_SE", "OPER_STTUS", "LATITUDE", "LONGITUDE",
        "REFERENCE_DATE"]
N_PAGES_EXPECTED = 2  # 12,004 rows in the 2026-10-01 release


def _url(page: int) -> str:
    return BASE.format(per=PER_PAGE, page=page) + "".join(f"&colNmList={c}" for c in COLS)


META = {
    "source": "kr_moe",
    "country_iso3": "KOR",
    "name": "National elementary, middle and high school location standard data (전국초중등학교위치표준데이터)",
    "publisher": "Ministry of Education, Korea (data by the Korea Educational Facilities Safety Service), on data.go.kr",
    "url": "https://www.data.go.kr/data/15021148/standard.do",
    "download_urls": [_url(p) for p in range(1, N_PAGES_EXPECTED + 1)],
    "licence": "Free use without restriction (data.go.kr public data, 이용허락범위 제한 없음)",
    "licence_url": "https://www.data.go.kr/ugs/selectPortalPolicyView.do",
    "reference_year": 2026,
    "notes": ("Every elementary, middle and high school approved under the Elementary and Secondary Education Act "
              "(reference date 2026-10-01), with branch schools (분교) as separate points; special schools and "
              "kindergartens are not in this dataset. Most private secondary schools are publicly subsidised, "
              "but no field shows it, so private schools are private_unspecified."),
}

# Rough bounding box of South Korea including Jeju, Ulleungdo and Dokdo (lon_min, lon_max, lat_min, lat_max).
BBOX = (124.0, 132.0, 33.0, 39.0)
LEVELS = {"초등학교": "primary", "중학교": "secondary", "고등학교": "secondary"}
OPEN_STATUS = "운영"  # operating


def _page_path(page: int):
    return raw_dir(META) / f"elesch_mskul_lc_page{page}.json"


def fetch(refresh: bool) -> None:
    page = 1
    while True:
        p = common.fetch(_url(page), _page_path(page), refresh=refresh,
                         note=f"data.go.kr standard data 15021148, JSON download page {page} ({PER_PAGE} rows per page)")
        rows = json.loads(p.read_text(encoding="utf-8"))
        assert isinstance(rows, list), f"kr_moe: page {page} is not a JSON list"
        if len(rows) < PER_PAGE:
            break
        page += 1


def _rows() -> list:
    """Rows of every saved page, up to the first short page (a stale later page from an older release is ignored)."""
    out, page = [], 1
    while _page_path(page).exists():
        rows = json.loads(_page_path(page).read_text(encoding="utf-8"))
        out += rows
        if len(rows) < PER_PAGE:
            break
        page += 1
    return out


def build(log: DropLog) -> dict:
    src = META["source"]
    con = duckdb.connect()
    rows = _rows()
    assert rows, f"{src}: no rows; run fetch() first"
    cols = {c: np.asarray([r.get(c) for r in rows], dtype=object) for c in COLS}
    con.execute("CREATE OR REPLACE TABLE raw AS SELECT * FROM cols")
    con.execute("""CREATE OR REPLACE TABLE raw AS SELECT trim(SCHOOL_ID) AS sid, SCHOOL_NM AS name, SCHOOL_SE AS se,
            FOND_TYPE AS fond, BNHH_SE AS bnhh, OPER_STTUS AS status, REFERENCE_DATE AS ref_date,
            try_cast(trim(LATITUDE) AS DOUBLE) AS lat, try_cast(trim(LONGITUDE) AS DOUBLE) AS lon FROM raw""")
    n_null = con.execute("SELECT count(*) FROM raw WHERE sid IS NULL OR sid = ''").fetchone()[0]
    assert n_null == 0, f"{src}: {n_null} rows without SCHOOL_ID"

    # Scope: school levels other than elementary, middle and high school (none in the 2026 release).
    for sid, se in con.execute("SELECT sid, se FROM raw WHERE se IS NULL OR se NOT IN (SELECT unnest($k)) "
                               "ORDER BY sid", {"k": sorted(LEVELS)}).fetchall():
        log.add(src, sid, "register_out_of_scope", f"SCHOOL_SE={se}")
    con.execute("CREATE OR REPLACE TABLE s AS SELECT * FROM raw WHERE se IN (SELECT unnest($k))",
                {"k": sorted(LEVELS)})

    # Closed or suspended schools (every school is 운영 in the 2026 release).
    for sid, st in con.execute("SELECT sid, status FROM s WHERE status IS DISTINCT FROM $o ORDER BY sid",
                               {"o": OPEN_STATUS}).fetchall():
        log.add(src, sid, "register_inactive", f"OPER_STTUS={st}")
    con.execute("CREATE OR REPLACE TABLE s AS SELECT * FROM s WHERE status = $o", {"o": OPEN_STATUS})

    # Coordinates outside Korea (missing or (0, 0) points are left to write_points).
    lon0, lon1, lat0, lat1 = BBOX
    outside = f"""lat IS NOT NULL AND lon IS NOT NULL AND NOT (abs(lat) < 1e-6 AND abs(lon) < 1e-6)
        AND NOT (lon BETWEEN {lon0} AND {lon1} AND lat BETWEEN {lat0} AND {lat1})"""
    for sid, lat, lon in con.execute(f"SELECT sid, lat, lon FROM s WHERE {outside} ORDER BY 1").fetchall():
        log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
    con.execute(f"CREATE OR REPLACE TABLE s AS SELECT * FROM s WHERE NOT ({outside})")

    # Management through the crosswalk; unmapped values become unknown and are flagged once per value.
    xw = load_crosswalk(src)
    con.execute("CREATE OR REPLACE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    for value, n in con.execute("""SELECT coalesce(fond, 'NULL'), count(*) FROM s
            WHERE fond IS NULL OR fond NOT IN (SELECT value FROM xw) GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, value, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")

    lv = ", ".join(f"('{k}', '{v}')" for k, v in sorted(LEVELS.items()))
    con.execute(f"""CREATE OR REPLACE TABLE reg AS
        SELECT '{src}' AS source, s.sid AS source_id, '{META['country_iso3']}' AS country_iso3,
               s.lat::DOUBLE AS lat, s.lon::DOUBLE AS lon, lv.level, s.fond AS mgmt_type_raw,
               coalesce(xw.mgmt_type, 'unknown') AS mgmt_type, {META['reference_year']}::INTEGER AS year,
               nullif(trim(s.name), '') AS name, coalesce(xw.grp, 'unknown') AS "group"
        FROM s
        JOIN (VALUES {lv}) AS lv(se, level) ON s.se = lv.se
        LEFT JOIN xw ON s.fond = xw.value
        ORDER BY source_id""")
    return write_points(con, "reg", META, log)
