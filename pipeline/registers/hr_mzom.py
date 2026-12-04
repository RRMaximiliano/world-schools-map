"""Croatia: Ministry of Science, Education and Youth (MZOM) primary and secondary school directories (type-only).

Downloads the official open JSON directories for primary schools (`osnovne-skole`, 926 rows) and secondary schools
(`srednje-skole`, 443 rows) from data.gov.hr (Croatian Open License, sourced from e-Matica). Each record carries its
official school code (`Šifra`), name (`Naziv`), county (`Županija` / `Župnija`), institution type (`TipUstanove`)
and founder (`Osnivač`), but no coordinates, so this module is `kind = "type_only"`.

Admin boundaries: geoBoundaries gbOpen HRV ADM1 (21 Croatian counties / županije, ODbL 1.0). All 21 counties match
100% of schools (`Mjesto` in the register is often a village rather than a municipality, whereas `Županija` is
complete on every record). Note the primary JSON uses the header `Župnija` (typo) while secondary uses `Županija`.

Classification: counties, cities (`Grad ...`), municipalities (`Općina ...`), and the Republic/Ministry are `public`.
Private schools founded by dioceses/religious orders/faith communities -> `private_unspecified` (group `religious`),
parent/civic associations (`Udruga`/`Društvo`) -> `private_unspecified` (group `community`), and individuals or
companies -> `private_unspecified` (group `private`): recognised Croatian private schools (`s pravom javnosti`) can
receive partial state funding, but the directory carries no funding-share field.
"""
from __future__ import annotations

import json
import re
import unicodedata

import duckdb
import numpy as np
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only

SNAPSHOT = "2026-12-03"
URL_OS = ("https://data.gov.hr/ckan/dataset/2841fb78-c828-4ab2-8cdc-f22abeed3a8c/"
          "resource/osnovne-skole/download/data.json")
URL_SS = ("https://data.gov.hr/ckan/dataset/05eeb14f-5a94-4f63-b518-29a00a2b850d/"
          "resource/srednje-skole/download/data.json")
URL_BOUNDS = ("https://www.geoboundaries.org/data/snapshots/"
              "1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc/"
              "gbOpen/HRV/ADM1/geoBoundaries-HRV-ADM1.geojson")
FILE_OS = f"mzom_osnovne_skole_{SNAPSHOT}.json"
FILE_SS = f"mzom_srednje_skole_{SNAPSHOT}.json"
FILE_BOUNDS = "geoBoundaries-HRV-ADM1.geojson"

META = {
    "source": "hr_mzom",
    "kind": "type_only",
    "country_iso3": "HRV",
    "name": "e-Matica Directories of Primary and Secondary Schools (type-only)",
    "publisher": "Ministarstvo znanosti, obrazovanja i mladih (data.gov.hr); boundaries: geoBoundaries (ODbL 1.0)",
    "url": "https://data.gov.hr/ckan/dataset/osnovne-skole",
    "download_urls": [URL_OS, URL_SS, URL_BOUNDS],
    "licence": "Croatian Open License (data.gov.hr); boundaries: ODbL 1.0",
    "licence_url": "https://data.gov.hr/otvorena-dozvola",
    "reference_year": 2026,
    "notes": ("Type-only register of all primary (osnovne škole) and secondary (srednje škole) schools in Croatia "
              "from MZOM e-Matica on data.gov.hr, joined to geoBoundaries HRV ADM1 (21 counties / županije). "
              "Private schools are coded private_unspecified (religious for dioceses/orders/faith communities, "
              "community for parent associations, private for companies/individuals) because the directory has "
              "no public-funding-share field."),
}

COUNTY_MAP = {
    "Bjelovarsko-bilogorska županija": "Bjelovar-Bilogora",
    "Brodsko-posavska županija": "Brod-Posavina",
    "Dubrovačko-neretvanska županija": "Dubrovnik-Neretva",
    "Grad Zagreb županija": "City of Zagreb",
    "Istarska županija": "Istria",
    "Karlovačka županija": "Karlovac",
    "Koprivničko-križevačka županija": "Koprivnica-Križevci",
    "Krapinsko-zagorska županija": "Krapina-Zagorje",
    "Ličko-senjska županija": "Lika-Senj",
    "Međimurska županija": "Međimurje",
    "Osječko-baranjska županija": "Osijek-Baranja",
    "Požeško-slavonska županija": "Požega-Slavonia",
    "Primorsko-goranska županija": "Primorje-Gorski Kotar",
    "Sisačko-moslavačka županija": "Sisak-Moslavina",
    "Splitsko-dalmatinska županija": "Split-Dalmatia",
    "Varaždinska županija": "Varaždin",
    "Virovitičko-podravska županija": "Virovitica-Podravina",
    "Vukovarsko-srijemska županija": "Vukovar-Syrmia",
    "Zadarska županija": "Zadar County",
    "Zagrebačka županija": "Zagreb County",
    "Šibensko-kninska županija": "Šibenik-Knin",
}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(URL_OS, d / FILE_OS, refresh=refresh, note=f"MZOM Croatia primary schools JSON ({SNAPSHOT})")
    common.fetch(URL_SS, d / FILE_SS, refresh=refresh, note=f"MZOM Croatia secondary schools JSON ({SNAPSHOT})")
    common.fetch(URL_BOUNDS, d / FILE_BOUNDS, refresh=refresh, note="geoBoundaries gbOpen HRV ADM1 (ODbL 1.0)")


def _load_bounds():
    d = raw_dir(META)
    gj = json.loads((d / FILE_BOUNDS).read_text(encoding="utf-8"))
    codes, geoms = [], []
    for f in gj["features"]:
        codes.append(f["properties"]["shapeName"])
        geoms.append(shapely.geometry.shape(f["geometry"]))
    return codes, geoms


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    bound_codes = set(_load_bounds()[0])

    by_id: dict[str, dict] = {}
    for lvl, fn in (("primary", FILE_OS), ("secondary", FILE_SS)):
        data = json.loads((d / fn).read_text(encoding="utf-8"))
        for r in data:
            sid = str(r.get("Šifra") or "").strip()
            name = (r.get("Naziv") or "").strip()
            zup = (r.get("Županija") or r.get("Župnija") or "").strip()
            osn = (r.get("Osnivač") or "").strip()
            tip = (r.get("TipUstanove") or "").strip()
            if not sid:
                continue
            ac = COUNTY_MAP.get(zup)
            if ac is None or ac not in bound_codes:
                log.add(src, sid, "register_unknown_county", f"{zup} ({name})")
                continue
            has_p = "Osnovna škola" in tip or lvl == "primary"
            has_s = "Srednja škola" in tip or lvl == "secondary"
            row_lvl = "multiple" if (has_p and has_s) else ("primary" if has_p else "secondary")
            if sid in by_id:
                if by_id[sid]["level"] != row_lvl:
                    by_id[sid]["level"] = "multiple"
                log.add(src, sid, "register_collapsed_to_site", f"appeared in both primary and secondary ({name})")
            else:
                by_id[sid] = {"sid": sid, "admin_code": ac, "name": name, "level": row_lvl, "mgmt_raw": osn}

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


GENERIC = frozenset("""os o s osnovna skola srednja gimnazija tehnicka ekonomska medicinska poljoprivredna
    glazbena umjetnicka strukovna obrtnicka ugostiteljska trgovacka prometna elektrotehnicka graditeljska
    strojarska industrijska privatna katolicka klasicna opca jezicna prirodoslovna za obrazovanje odgoj
    u i na s pravom javnosti centar""".split())


def normalize(name) -> str:
    s = (name or "").lower().replace("đ", "d")
    s = unicodedata.normalize("NFKD", s)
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
