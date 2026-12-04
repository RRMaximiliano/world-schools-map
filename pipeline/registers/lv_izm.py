"""Latvia: Ministry of Education and Science (IZM / VIIS) general and vocational schools, Jan 2026 (type-only).

Downloads the two official CC0-1.0 VIIS school-level enrolment CSVs (as of 1 January 2026) from data.gov.lv:
1. General education institutions and special schools (`izglitojamoskvispizglprogrpaiestadem_01012026.csv`).
2. Vocational basic and secondary education programmes (`izglitojamoskprofesionalasizglprogrpaprogr_01012026.csv`).

The files carry each institution's VIIS registration number (`Iestades_registracijas_Nr`), name, type
(`Iestades_veids`), subordination (`Paklautiba`), municipality (`Pasvaldiba` / `Adreses_ATVK_kods`) and grade-by-grade
enrolment, but no coordinates (the separate `geolatvija.lv` spatial export on `geo-dpps.viss.gov.lv` times out from
abroad), so this module is `kind = "type_only"`.

Municipal boundaries: geoBoundaries gbOpen LVA ADM1 (43 municipalities & state cities, CC BY 4.0).

Scope. Kept `Iestades_veids`: `Vispārējās izglītības iestāde`, `Speciālās izglītības iestāde`,
`Profesionālās pamata un vidējās izglītības iestāde`. Dropped (`register_out_of_scope`):
`Pirmsskolas izglītības iestāde` (pre-primary), `Bērnu un jauniešu interešu izglītības iestāde` (non-formal
hobby centres), `Profesionālās ievirzes izglītības iestāde` (part-time music/art/sports hobby schools),
`Augstākās izglītības iestāde` (higher education), and general-education rows with zero pupils in grades 1–12
(pre-primary-only enrolment).
"""
from __future__ import annotations

import csv
import json
import re
import unicodedata

import duckdb
import numpy as np
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only

URL_VISP = ("https://data.gov.lv/dati/dataset/9c8954d6-d8b7-4ebd-97cb-219b3bbc75d9/"
            "resource/3172b3fd-b69d-49b8-b1e6-296032c91edf/download/"
            "izglitojamoskvispizglprogrpaiestadem_01012026.csv")
URL_PROF = ("https://data.gov.lv/dati/dataset/765a09de-2d4f-4777-8f12-186765176de1/"
            "resource/066ffcd3-6e28-4ce9-83a7-c99553537f01/download/"
            "izglitojamoskprofesionalasizglprogrpaprogr_01012026.csv")
URL_BOUNDS = ("https://www.geoboundaries.org/data/snapshots/"
              "1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc/"
              "gbOpen/LVA/ADM1/geoBoundaries-LVA-ADM1.geojson")
FILE_VISP = "izglitojamoskvispizglprogrpaiestadem_01012026.csv"
FILE_PROF = "izglitojamoskprofesionalasizglprogrpaprogr_01012026.csv"
FILE_BOUNDS = "geoBoundaries-LVA-ADM1.geojson"

META = {
    "source": "lv_izm",
    "kind": "type_only",
    "country_iso3": "LVA",
    "name": "VIIS General, Special and Vocational Education Institutions (01.01.2026, type-only)",
    "publisher": "Izglītības un zinātnes ministrija (data.gov.lv); boundaries: geoBoundaries (CC BY 4.0)",
    "url": "https://data.gov.lv/dati/lv/dataset/izglitojamo-sk-visparejas-izgl-programmas-un-prof-pamatizgl-programmas-pie-spec-iestadem",
    "download_urls": [URL_VISP, URL_PROF, URL_BOUNDS],
    "licence": "CC0 1.0 (data.gov.lv); boundaries: CC BY 4.0",
    "licence_url": "https://creativecommons.org/publicdomain/zero/1.0/",
    "reference_year": 2026,
    "notes": ("Type-only register of active general, special and vocational primary/secondary schools in Latvia "
              "as of 1 January 2026 from VIIS on data.gov.lv, joined to geoBoundaries LVA ADM1 (43 municipalities "
              "and state cities). Pre-primary, hobby/interest, part-time music/art and higher-education institutions "
              "are dropped. Private schools (Juridiska vai fiziska persona) are coded private_unspecified."),
}

KEEP_VEIDS = {
    "Vispārējās izglītības iestāde",
    "Speciālās izglītības iestāde",
    "Profesionālās pamata un vidējās izglītības iestāde",
}
PRIM_GRADES = [f"{i}_klase" for i in range(1, 7)]
SEC_GRADES = [f"{i}_klase" for i in range(7, 13)]


def _norm_muni(s: str) -> str:
    x = unicodedata.normalize("NFKD", (s or "").lower())
    x = "".join(c for c in x if not unicodedata.combining(c))
    x = re.sub(r"[^a-z0-9]+", " ", x).strip()
    # Normalise genitive state-city names in geoBoundaries ('jurmalas' -> 'jurmala', 'liepajas' -> 'liepaja').
    fixes = {
        "jurmalas": "jurmala",
        "liepajas": "liepaja",
        "jelgavas": "jelgava",
        "rezeknes": "rezekne",
        "ventspils pilseta": "ventspils",
        "daugavpils pilseta": "daugavpils",
        "rigas": "riga",
    }
    return fixes.get(x, x)


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(URL_VISP, d / FILE_VISP, refresh=refresh, note="IZM VIIS general & special schools 2026-01-01 (CC0)")
    common.fetch(URL_PROF, d / FILE_PROF, refresh=refresh, note="IZM VIIS vocational schools 2026-01-01 (CC0)")
    common.fetch(URL_BOUNDS, d / FILE_BOUNDS, refresh=refresh, note="geoBoundaries gbOpen LVA ADM1 (CC BY 4.0)")


def _load_bounds():
    d = raw_dir(META)
    gj = json.loads((d / FILE_BOUNDS).read_text(encoding="utf-8"))
    codes, geoms = [], []
    for f in gj["features"]:
        codes.append(_norm_muni(f["properties"]["shapeName"]))
        geoms.append(shapely.geometry.shape(f["geometry"]))
    return codes, geoms


def _has_enrol(row: dict, cols: list[str]) -> bool:
    return any((row.get(c) or "").strip() not in ("", "0") for c in cols)


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    bound_codes = set(_load_bounds()[0])

    by_id: dict[str, dict] = {}
    # 1. General & special education file (one row per institution)
    with open(d / FILE_VISP, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            sid = (r.get("Iestades_registracijas_Nr") or "").strip()
            name = (r.get("Iestades_nosaukums") or "").strip()
            veids = (r.get("Iestades_veids") or "").strip()
            pak = (r.get("Paklautiba") or "").strip()
            pasv = (r.get("Pasvaldiba") or "").strip()
            if not sid:
                continue
            if veids not in KEEP_VEIDS:
                log.add(src, sid, "register_out_of_scope", f"{veids}; {name}")
                continue
            has_p = _has_enrol(r, PRIM_GRADES)
            has_s = _has_enrol(r, SEC_GRADES) or (r.get("Prof_pamatizgl_programmas_pie_specialas_izgl_iestadem") or "").strip() not in ("", "0")
            if not has_p and not has_s:
                log.add(src, sid, "register_out_of_scope", f"no grade 1-12 enrolment (pre-primary only); {name}")
                continue
            lvl = "multiple" if (has_p and has_s) else ("primary" if has_p else "secondary")
            ac = _norm_muni(pasv)
            if ac not in bound_codes:
                log.add(src, sid, "register_unknown_municipality", f"{pasv} -> {ac}")
                continue
            by_id[sid] = {"sid": sid, "admin_code": ac, "name": name, "level": lvl, "mgmt_raw": pak}

    # 2. Vocational education file (one row per programme -> collapse by institution id)
    seen_prof_drop = set()
    with open(d / FILE_PROF, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            sid = (r.get("Iestades_registracijas_Nr") or "").strip()
            name = (r.get("Iestades_nosaukums") or "").strip()
            veids = (r.get("Iestades_veids") or "").strip()
            pak = (r.get("Paklautiba") or "").strip()
            pasv = (r.get("Pasvaldiba") or "").strip()
            if not sid:
                continue
            if veids not in KEEP_VEIDS:
                if sid not in seen_prof_drop:
                    seen_prof_drop.add(sid)
                    log.add(src, sid, "register_out_of_scope", f"{veids}; {name}")
                continue
            ac = _norm_muni(pasv)
            if ac not in bound_codes:
                if sid not in seen_prof_drop:
                    seen_prof_drop.add(sid)
                    log.add(src, sid, "register_unknown_municipality", f"{pasv} -> {ac}")
                continue
            if sid in by_id:
                if by_id[sid]["level"] == "primary":
                    by_id[sid]["level"] = "multiple"
            else:
                by_id[sid] = {"sid": sid, "admin_code": ac, "name": name, "level": "secondary", "mgmt_raw": pak}

    xw = load_crosswalk(src)
    unmapped: dict[str, int] = {}
    rows = []
    for sid in sorted(by_id):
        rec = by_id[sid]
        mv = rec["mgmt_raw"]
        if mv not in xw:
            unmapped[mv or "(missing)"] = unmapped.get(mv or "(missing)", 0) + 1
            mt, grp = "unknown", "unknown"
        else:
            mt, grp = xw[mv]["mgmt_type"], xw[mv]["group"]
        rows.append((src, sid, META["country_iso3"], rec["admin_code"], rec["name"], rec["level"],
                     mv, mt, META["reference_year"], grp))
    for val, n in sorted(unmapped.items()):
        log.add(src, val, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")

    con = duckdb.connect()
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR,
        name VARCHAR, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR)""")
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    stats = write_type_only(con, "reg", META, log)
    con.close()
    return stats


_TREE: tuple | None = None


def _tree():
    global _TREE
    if _TREE is None:
        codes, geoms = _load_bounds()
        _TREE = (np.array(codes, dtype=object), geoms, shapely.STRtree(geoms))
    return _TREE


def admin_codes(lat, lon) -> list:
    codes, _, tree = _tree()
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    out: list = [None] * len(lat)
    pts = shapely.points(lon, lat)
    pi, gi = tree.query(pts, predicate="intersects")
    for p, g in sorted(zip(pi.tolist(), codes[gi].tolist())):
        if out[p] is None:
            out[p] = g
    return out


GENERIC = frozenset("""skola pamatskola sakumskola vidusskola gimnazija valsts speciala internatpamatskola
    profesionala tehnikums koledza privata izglitibas iestade centrs novada pilsetas pasvaldibas un""".split())


def normalize(name) -> str:
    s = unicodedata.normalize("NFKD", (name or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    toks = re.sub(r"[^a-z0-9]+", " ", s).split()
    return " ".join(t for t in toks if t not in GENERIC and not (len(t) == 1 and t.isalpha()))


def normalize_loose(name: str) -> str:
    toks = normalize(name).split()
    nums = [t for t in toks if t.isdigit()]
    words = [t for t in toks if not t.isdigit()]
    if not words or len(words[-1]) < 4:
        return ""
    return words[-1] + ("|" + nums[-1] if nums else "")
