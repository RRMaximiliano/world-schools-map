"""Poland: Wykaz szkół i placówek oświatowych (SIO, 30 September 2025) with coordinates from the RSPO website's map.

The ministry's bulk list on dane.gov.pl (CC BY 4.0) has one row per school or institution with its RSPO number, type,
publiczność, type of operating body (typ organu prowadzącego), pupil category and parent complex, but no coordinates.
The RSPO search site's map draws every active institution from POST https://rspo.gov.pl/api/Institution/Geotag, a
public endpoint that needs no login and returns up to 2,000 records per page (RSPO number, name, hqGeotag latitude and
longitude). fetch() reads it in about 29 pages ordered by RSPO number, one second apart. The two are joined on RSPO.

Scope. Rows with "Czy szkoła" = 1 only (complexes, psychological-pedagogical clinics, boarding houses, continuing-
education centres and other non-school institutions are dropped). Kept types: szkoła podstawowa (8 years, ISCED 1-2),
liceum ogólnokształcące, technikum, branżowa szkoła I and II stopnia, szkoła specjalna przysposabiająca do pracy, and
the art schools that also give general education (ogólnokształcące szkoły muzyczne I and II stopnia, szkoła baletowa,
liceum sztuk plastycznych, Poznańska szkoła chóralna) plus Bednarska Szkoła Realna. Dropped: przedszkola, punkty
przedszkolne and zespoły wychowania przedszkolnego (pre-primary), szkoły policealne and the Kolegium Pracowników Służb
Społecznych (post-secondary), music schools I and II stopnia, dance, circus and other art schools that give no general
education (part-time or vocational art tuition), schools in the pupil category Dorośli (adults), schools in prisons
and remand centres (adult), and schools in healthcare units (hospital classes, as for Italy). Schools in youth
correctional and care institutions are kept.

Sites. Schools in one complex (same parent, idPodmiotNadrzedny) at the same RSPO map coordinates are collapsed to
one site, named after the complex and identified by the RSPO number of its first school (primary first, then
general secondary, technical, vocational). Every other school is its own site.

Classification (pipeline/crosswalks/pl_rspo.csv, value "<Publiczność>|<Typ organu prowadzącego>"): public schools run by
a gmina, city with powiat rights, powiat, voivodeship or a minister are public. Schools run by a public university or a
local-government legal person are public too (public authority, RULES.md), whatever their publiczność. Public schools
run by any other body are private_government_dependent (they receive the per-pupil subsidy and follow public-school
rules); non-public schools are private_unspecified (non-public schools also receive the subsidy, but the funding share
is not in the file). Group: organizacje wyznaniowe -> religious; associations, foundations, other social
organisations, trade unions and cooperatives -> community; others private.
"""
from __future__ import annotations

import json
import math
import time

import duckdb
import openpyxl

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

BULK_URL = ("https://api.dane.gov.pl/media/resources/20260216/"
            "Wykaz_szk%C3%B3%C5%82_i_plac%C3%B3wek_o%C5%9Bwiatowych_30.09.2025_.xlsx")
BULK_FILE = "Wykaz_szkol_i_placowek_oswiatowych_30.09.2025.xlsx"
GEOTAG_URL = "https://rspo.gov.pl/api/Institution/Geotag"
PAGE = 2000
BBOX = (14.0, 24.2, 49.0, 54.9)   # Poland (lon_min, lon_max, lat_min, lat_max)

META = {
    "source": "pl_rspo",
    "country_iso3": "POL",
    "name": "Wykaz szkół i placówek oświatowych (SIO, 30.09.2025) with RSPO map coordinates",
    "publisher": "Ministerstwo Edukacji Narodowej (dane.gov.pl dataset 839; RSPO, Rejestr Szkół i Placówek Oświatowych)",
    "url": "https://dane.gov.pl/pl/dataset/839,wykaz-szkol-i-placowek-oswiatowych",
    "download_urls": [BULK_URL, GEOTAG_URL],
    "licence": "CC BY 4.0 (dane.gov.pl bulk file); RSPO map coordinates: Not stated",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2025,
    "notes": ("Primary and secondary schools from the SIO list of 30 September 2025, with coordinates joined on the RSPO "
              "number. Undocumented endpoint: POST https://rspo.gov.pl/api/Institution/Geotag?PageOffset=<n>&PageSize="
              "2000&OrderBy=Rspo&IsDescending=false with body {} (the RSPO website's map; no login; about 29 requests, "
              "one second apart). Schools in one complex at the same point are collapsed to one site. Non-public "
              "schools are private_unspecified: they get the per-pupil subsidy, but the file has no funding share."),
}

KEEP = {   # Typ podmiotu -> level
    "Szkoła podstawowa": "primary",
    "Liceum ogólnokształcące": "secondary",
    "Technikum": "secondary",
    "Branżowa szkoła I stopnia": "secondary",
    "Branżowa szkoła II stopnia": "secondary",
    "Szkoła specjalna przysposabiająca do pracy": "secondary",
    "Liceum sztuk plastycznych": "secondary",
    "Ogólnokształcąca szkoła muzyczna I stopnia": "primary",
    "Ogólnokształcąca szkoła muzyczna II stopnia": "secondary",
    "Ogólnokształcąca szkoła baletowa": "multiple",
    "Poznańska szkoła chóralna": "multiple",
    "Bednarska Szkoła Realna": "secondary",
}
PRIORITY = list(KEEP)   # which school of a collapsed site gives its id
OUT_ADULT_SETTINGS = {"przy zakładzie karnym": "school in a prison (adult)",
                      "przy areszcie śledczym": "school in a remand centre (adult)",
                      "w podmiocie leczniczym": "school in a healthcare unit (hospital classes)"}
COLS = ["RSPO", "Czy szkoła", "Typ podmiotu", "Nazwa placówki", "Publiczność", "Typ organu prowadzącego",
        "Kategoria uczniów", "Związanie organizacyjne", "idPodmiotNadrzedny", "Typ podmiotu nadrzędnego"]


def _geotag_dir():
    d = raw_dir(META) / "geotag"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _page(offset: int, refresh: bool):
    path = _geotag_dir() / f"geotag_{offset:06d}.json"
    if refresh or not path.exists():
        time.sleep(1.0)   # pause between requests to the undocumented endpoint
    common.fetch(f"{GEOTAG_URL}?PageOffset={offset}&PageSize={PAGE}&OrderBy=Rspo&IsDescending=false", path,
                 refresh=refresh, method="POST", data="{}", headers={"Content-Type": "application/json"},
                 note="RSPO website map endpoint (undocumented), body {}")
    return json.loads(path.read_text(encoding="utf-8"))


def fetch(refresh: bool) -> None:
    common.fetch(BULK_URL, raw_dir(META) / BULK_FILE, refresh=refresh,
                 note="MEN Wykaz szkół i placówek oświatowych wg stanu bazy SIO na 30.09.2025 (dane.gov.pl, CC BY 4.0)")
    if refresh:
        for p in _geotag_dir().glob("geotag_*.json"):
            p.unlink()
    total = _page(0, refresh)["totalCount"]
    for offset in range(PAGE, total, PAGE):
        _page(offset, refresh)


def _geotags() -> dict[str, tuple[float, float]]:
    out: dict[str, tuple[float, float]] = {}
    pages = sorted(_geotag_dir().glob("geotag_*.json"))
    total = None
    for p in pages:
        d = json.loads(p.read_text(encoding="utf-8"))
        total = d["totalCount"] if total is None else total
        assert d["totalCount"] == total, "pl_rspo: geotag pages come from different states of the register"
        for it in d["items"]:
            g = it.get("hqGeotag") or {}
            out[str(it["rspo"])] = (g.get("latitude"), g.get("longitude"))
    assert total and len(pages) == math.ceil(total / PAGE) and len(out) == total, \
        f"pl_rspo: geotag pages incomplete ({len(out)} of {total})"
    return out


def _bulk() -> list[dict]:
    ws = openpyxl.load_workbook(raw_dir(META) / BULK_FILE, read_only=True).worksheets[0]
    rows = ws.iter_rows(values_only=True)
    head = [str(h or "").strip() for h in next(rows)]
    idx = [head.index(c) for c in COLS]
    out = []
    for r in rows:
        if r[idx[0]] in (None, ""):
            continue
        out.append({c: ("" if r[i] is None else str(r[i]).strip()) for c, i in zip(COLS, idx)})
    return sorted(out, key=lambda r: int(r["RSPO"]))


def build(log: DropLog) -> dict:
    src = META["source"]
    geo = _geotags()
    rows = _bulk()
    assert len({r["RSPO"] for r in rows}) == len(rows), f"{src}: RSPO is not unique in the bulk file"
    lon0, lon1, lat0, lat1 = BBOX
    kept = []
    n_bulk = len(rows)
    for r in rows:
        sid, typ = r["RSPO"], r["Typ podmiotu"]
        if r["Czy szkoła"] != "1":
            log.add(src, sid, "register_out_of_scope", f"not a school: {typ}")
            continue
        if typ not in KEEP:
            log.add(src, sid, "register_out_of_scope", typ)
            continue
        if r["Kategoria uczniów"] == "Dorośli":
            log.add(src, sid, "register_out_of_scope", f"school for adults; {typ}")
            continue
        if r["Związanie organizacyjne"] in OUT_ADULT_SETTINGS:
            log.add(src, sid, "register_out_of_scope", f"{OUT_ADULT_SETTINGS[r['Związanie organizacyjne']]}; {typ}")
            continue
        lat, lon = geo.get(sid, (None, None))
        if sid not in geo:
            log.add(src, sid, "register_not_on_rspo_map", f"RSPO {sid} not returned by the map endpoint (closed "
                                                         f"since 30.09.2025 or never geotagged); {typ}")
            continue
        if lat is not None and lon is not None and not (lat0 <= lat <= lat1 and lon0 <= lon <= lon1):
            log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
            continue
        parent = r["idPodmiotNadrzedny"] if r["idPodmiotNadrzedny"] not in ("", sid) else ""
        kept.append((sid, lat, lon, KEEP[typ], PRIORITY.index(typ), f"{r['Publiczność']}|{r['Typ organu prowadzącego']}",
                     r["Nazwa placówki"], parent))

    con = duckdb.connect()
    con.execute("""CREATE TABLE s (sid VARCHAR, lat DOUBLE, lon DOUBLE, level VARCHAR, prio INTEGER, raw VARCHAR,
        name VARCHAR, parent VARCHAR)""")
    con.executemany("INSERT INTO s VALUES (?, ?, ?, ?, ?, ?, ?, ?)", kept)
    con.execute("CREATE TABLE names (rspo VARCHAR, name VARCHAR)")
    con.executemany("INSERT INTO names VALUES (?, ?)", [(r["RSPO"], r["Nazwa placówki"]) for r in rows])
    # Site: schools of one complex at the same point; otherwise the school itself.
    con.execute("""CREATE TABLE s2 AS SELECT *, CASE WHEN parent <> '' AND lat IS NOT NULL AND lon IS NOT NULL
            THEN 'p:' || parent || '@' || lat::VARCHAR || ',' || lon::VARCHAR ELSE 'r:' || sid END AS site FROM s""")
    con.execute("""CREATE TABLE site_mgmt AS SELECT site, raw FROM (SELECT site, raw,
            row_number() OVER (PARTITION BY site ORDER BY count(*) DESC, raw) AS rk FROM s2 GROUP BY site, raw) WHERE rk = 1""")
    for site, detail in con.execute("""SELECT site, string_agg(raw || ':' || n, '; ' ORDER BY n DESC, raw) FROM (
            SELECT site, raw, count(*) AS n FROM s2 GROUP BY ALL) GROUP BY site HAVING count(*) > 1 ORDER BY site""").fetchall():
        log.add(src, site, "register_site_mixed_management_flag", f"kept the most common; {detail}")
    con.execute("""CREATE TABLE m AS SELECT s2.*, row_number() OVER (PARTITION BY s2.site
            ORDER BY (s2.raw <> sm.raw), s2.prio, s2.sid::BIGINT) AS rk, count(*) OVER (PARTITION BY s2.site) AS n_site
        FROM s2 JOIN site_mgmt sm USING (site)""")
    for sid, site in con.execute("SELECT sid, site FROM m WHERE rk > 1 ORDER BY sid::BIGINT").fetchall():
        log.add(src, sid, "register_collapsed_to_site", site)

    xw = load_crosswalk(src)
    con.execute("CREATE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    con.execute(f"""CREATE TABLE reg AS
        WITH lv AS (SELECT site, count(DISTINCT level) AS n_lvl, min(level) AS one_lvl FROM m GROUP BY site)
        SELECT '{src}' AS source, m.sid AS source_id, '{META["country_iso3"]}' AS country_iso3, m.lat, m.lon,
               CASE WHEN lv.n_lvl > 1 THEN 'multiple' ELSE lv.one_lvl END AS level,
               m.raw AS mgmt_type_raw, coalesce(xw.mgmt_type, 'unknown') AS mgmt_type,
               {META["reference_year"]}::INTEGER AS year,
               CASE WHEN m.n_site > 1 THEN coalesce(p.name, m.name) ELSE m.name END AS name,
               coalesce(xw.grp, 'unknown') AS "group"
        FROM m JOIN lv USING (site) LEFT JOIN xw ON xw.value = m.raw LEFT JOIN names p ON p.rspo = m.parent
        WHERE m.rk = 1 ORDER BY source_id""")
    for value, n in con.execute("""SELECT mgmt_type_raw, count(*) FROM reg WHERE mgmt_type_raw NOT IN (SELECT value FROM xw)
            GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, value, "register_unmapped_management_value_flag", f"{n} sites; mapped to unknown")
    stats = write_points(con, "reg", META, log)
    stats["n_bulk_rows"] = n_bulk
    stats["n_schools_in_scope"] = len(kept)
    stats["n_geotag_records"] = len(geo)
    stats["by_level"] = dict(con.execute("SELECT level, count(*) FROM _ok GROUP BY 1 ORDER BY 2 DESC").fetchall())
    con.close()
    return stats
