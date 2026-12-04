"""Moldova: SIME (Sistemul Informațional de Management în Educație) school register (point register).

Downloads the live 2025/2026 school map and institution registers from the Ministry of Education and Research's
public SIME open-data portal (`sime.md`, Oracle APEX):
  1. Page 88 (`GET_INSTITUTIONS_MAP`): coordinates (WGS84 `lat`/`lng`), category, type, and grade-level class counts
     (`pclase`, `gclase`, `lclase`) for all 1,121 general education and 81 vocational/technical institutions.
  2. Page 2 (`GET_INST_DATA`, `P2_STUDY_YEAR=2026`) queried by official founder (`P2_FOUNDER_ID` = 3, 4, 5, 10, 11,
     13): exact legal founder (`APL II - Consiliul raional`, `APL II - Consiliul municipal`, `Consiliul Executiv`,
     `APL I - Primaria`, `Ministerul Educației`, `Privat`) for all 1,124 general schools, joined 100% by normalized
     `(district, name)`. Using `P2_FOUNDER_ID` avoids a known bug in SIME's `is_public` boolean field, which
     mis-flags ~49 public Bălți and village schools as 0.
  3. Page 131 (`GET_P131_TABLE`, `x01=2025`): public/private status (`prop`: `Publică`/`Privată`) and founder for all
     vocational/technical institutions (`categoryId=3`, upper-secondary/post-secondary EQF 3–4).

Kindergartens (`categoryId=1`, `Educație timpurie`) are dropped as out of scope. Coverage is government-controlled
Moldova (the register includes only the Romanian-script schools administered by Chișinău in Bender/Tiraspol, not
schools run by de facto Transnistrian authorities).
"""
from __future__ import annotations

import json
import re
import time
import unicodedata

import duckdb
import requests

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

PORTAL_URL = "https://sime.md/"
AJAX_URL = "https://sime.md/ords/wwv_flow.ajax"
FILE_MAP = "sime_map_2026.json"
FILE_VET = "sime_vet_2025_2026.json"
STUDY_YEAR_GEN = "2026"
STUDY_YEAR_VET = "2025"

GEN_FOUNDERS = [
    ("3", "APL II - Consiliul raional", "sime_gen_2026_f3.json"),
    ("4", "APL II - Consiliul municipal", "sime_gen_2026_f4.json"),
    ("5", "Ministerul Educației", "sime_gen_2026_f5.json"),
    ("10", "APL I - Primaria", "sime_gen_2026_f10.json"),
    ("11", "Privat", "sime_gen_2026_f11.json"),
    ("13", "Consiliul Executiv", "sime_gen_2026_f13.json"),
]

META = {
    "source": "md_sime",
    "kind": "point",
    "country_iso3": "MDA",
    "name": "SIME — Sistemul Informațional de Management în Educație (Portal de date deschise)",
    "publisher": "Ministerul Educației și Cercetării al Republicii Moldova (MEC)",
    "url": "https://sime.md/",
    "download_urls": [PORTAL_URL, AJAX_URL],
    "licence": "Not stated (official ministry public open-data portal: 'Portal public de date deschise')",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "Government-controlled Moldova (excludes de facto Transnistria)",
    "notes": ("Undocumented endpoint: POST https://sime.md/ords/wwv_flow.ajax calling Oracle APEX public "
              "application processes GET_INSTITUTIONS_MAP (page 88, WGS84 coordinates), GET_INST_DATA (page 2, "
              "P2_STUDY_YEAR=2026, queried for each of the 6 active P2_FOUNDER_ID values to obtain true founder "
              "rather than the buggy is_public boolean), and GET_P131_TABLE (page 131, x01=2025, VET schools with "
              "prop). No login; 8 JSON requests using a public APEX session cookie. Kindergartens (categoryId=1) "
              "are dropped."),
}


def _norm(s: str) -> str:
    x = unicodedata.normalize("NFKD", (s or "").lower())
    x = "".join(c for c in x if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", x).strip()


def _strip_legal(s: str) -> str:
    x = _norm(s)
    x = re.sub(r"^(?:institutia publica|institutia privata de invatamant|institutia privata|i p|ip)\s+", "", x)
    return x.strip()


def _open_page(sess: requests.Session, page: int, sid: str) -> tuple[str, str]:
    r = sess.get(f"https://sime.md/ords/f?p=201:{page}:{sid}:::NO:::", timeout=30)
    r.raise_for_status()
    m = re.search(r'name="p_instance"\s+value="([^"]+)"', r.text)
    if not m:
        raise RuntimeError(f"Could not find APEX p_instance on SIME page {page}")
    cookie_hdr = "; ".join(f"{c.name}={c.value}" for c in sess.cookies)
    return m.group(1), cookie_hdr


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    paths = [d / FILE_MAP, d / FILE_VET] + [d / fn for _, _, fn in GEN_FOUNDERS]
    if not refresh and all(p.exists() for p in paths):
        for p in paths:
            common.fetch(AJAX_URL, p, refresh=False)
        return

    sess = requests.Session()
    sess.headers["User-Agent"] = common.USER_AGENT
    r0 = sess.get(PORTAL_URL, timeout=30)
    r0.raise_for_status()
    m_sid = re.search(r"f\?p=201:1:(\d+)", r0.text)
    if not m_sid:
        raise RuntimeError("Could not obtain public APEX session id from sime.md")
    sid = m_sid.group(1)

    p88, ck = _open_page(sess, 88, sid)
    common.fetch(AJAX_URL, d / FILE_MAP, refresh=refresh, method="POST",
                 headers={"Cookie": ck},
                 data={"p_flow_id": "201", "p_flow_step_id": "88", "p_instance": p88,
                       "p_request": "APPLICATION_PROCESS=GET_INSTITUTIONS_MAP"},
                 note="Moldova SIME page 88 GET_INSTITUTIONS_MAP (2025/2026)")
    time.sleep(0.3)

    p2, ck = _open_page(sess, 2, sid)
    for fid, flbl, fn in GEN_FOUNDERS:
        common.fetch(AJAX_URL, d / fn, refresh=refresh, method="POST",
                     headers={"Cookie": ck},
                     data={"p_flow_id": "201", "p_flow_step_id": "2", "p_instance": p2,
                           "p_request": "APPLICATION_PROCESS=GET_INST_DATA",
                           "p_arg_names": ["P2_STUDY_YEAR", "P2_FOUNDER_ID"],
                           "p_arg_values": [STUDY_YEAR_GEN, fid]},
                     note=f"Moldova SIME page 2 GET_INST_DATA founder={fid} ({flbl}, 2025/2026)")
        time.sleep(0.25)

    p131, ck = _open_page(sess, 131, sid)
    common.fetch(AJAX_URL, d / FILE_VET, refresh=refresh, method="POST",
                 headers={"Cookie": ck},
                 data={"p_flow_id": "201", "p_flow_step_id": "131", "p_instance": p131,
                       "p_request": "APPLICATION_PROCESS=GET_P131_TABLE", "x01": STUDY_YEAR_VET},
                 note="Moldova SIME page 131 GET_P131_TABLE (2025/2026)")


def _gen_level(rec: dict) -> str:
    p = int(rec.get("pclase") or 0)
    s = int(rec.get("gclase") or 0) + int(rec.get("lclase") or 0)
    if p > 0 and s > 0:
        return "multiple"
    if p > 0:
        return "primary"
    if s > 0:
        return "secondary"
    tn = (rec.get("typeName") or "").lower()
    if "primar" in tn:
        return "primary"
    return "multiple"


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    map_rows = json.loads((d / FILE_MAP).read_text(encoding="utf-8"))
    vet_rows = json.loads((d / FILE_VET).read_text(encoding="utf-8"))["data"]

    gen_founder_by_key: dict[tuple[str, str], str] = {}
    for _, flbl, fn in GEN_FOUNDERS:
        rows = json.loads((d / fn).read_text(encoding="utf-8"))["data"]
        for r in rows:
            gen_founder_by_key[(_norm(r.get("district")), _norm(r.get("inst")))] = flbl

    vet_by_key = {(r.get("district_id"), _norm(r.get("inst"))): r for r in vet_rows}
    vet_by_stripped = {(r.get("district_id"), _strip_legal(r.get("inst"))): r for r in vet_rows}
    vet_by_addr = {(r.get("district_id"), _norm(r.get("address"))): r
                   for r in vet_rows if _norm(r.get("address"))}

    xw = load_crosswalk(src)
    out_rows = []
    seen_ids: set[str] = set()

    for rec in sorted(map_rows, key=lambda x: str(x.get("id") or "")):
        sid = str(rec.get("id") or "").strip()
        cat = rec.get("categoryId")
        name = (rec.get("name") or "").strip()
        if cat == 1:
            log.add(src, sid, "register_out_of_scope", f"kindergarten: {rec.get('typeName')}; {name}")
            continue
        if cat not in (2, 3):
            log.add(src, sid, "register_out_of_scope", f"categoryId={cat}; {name}")
            continue
        if sid in seen_ids:
            log.add(src, sid, "register_collapsed_to_site", name)
            continue

        lat, lon = rec.get("lat"), rec.get("lng")
        if lat is None or lon is None or not (45.0 <= float(lat) <= 49.0 and 26.0 <= float(lon) <= 31.0):
            log.add(src, sid, "register_invalid_or_missing_coordinates", f"lat={lat}, lon={lon}; {name}")
            continue

        if cat == 2:
            mv = gen_founder_by_key.get((_norm(rec.get("dname")), _norm(name)))
            if mv is None:
                log.add(src, sid, "register_missing_management", f"unmatched general school: {rec.get('dname')}; {name}")
                continue
            lvl = _gen_level(rec)
        else:
            did = rec.get("districtId")
            v = (vet_by_key.get((did, _norm(name)))
                 or vet_by_stripped.get((did, _strip_legal(name)))
                 or vet_by_addr.get((did, _norm(rec.get("address")))))
            if v is None:
                toks = {t for t in _strip_legal(name).split() if len(t) >= 5}
                cands = [r for r in vet_rows if r.get("district_id") == did
                         and len(toks & {t for t in _strip_legal(r.get("inst")).split() if len(t) >= 5}) >= 2]
                if len(cands) == 1:
                    v = cands[0]
            if v is None:
                log.add(src, sid, "register_missing_management", f"unmatched VET school: {rec.get('dname')}; {name}")
                continue
            mv = f"{(v.get('prop') or '').strip()} (IPT)"
            lvl = "secondary"

        seen_ids.add(sid)
        out_rows.append((src, sid, META["country_iso3"], name, float(lat), float(lon), lvl,
                         mv, xw[mv]["mgmt_type"], META["reference_year"], xw[mv]["group"]))

    con = duckdb.connect()
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, name VARCHAR,
        lat DOUBLE, lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER,
        "group" VARCHAR)""")
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", out_rows)
    stats = write_points(con, "reg", META, log)
    con.close()
    return stats
