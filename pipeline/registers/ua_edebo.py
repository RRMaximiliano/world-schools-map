"""Ukraine: EDEBO Register of educational entities, general secondary education institutions (type-only register).

The open-data API of the Unified State Electronic Database on Education (EDEBO) lists every general secondary school
by region with its ownership form, status and KATOTTG code (the settlement), but no coordinates, so it adds no
points: 03b_registers.py gives its type to OpenStreetMap schools in the same hromada whose normalised names match
uniquely. One documented open-data call per region (ut=3 is general secondary education); the Autonomous Republic of
Crimea (01) and Sevastopol (85) return no file.

Scope. Status працює (operating) only; ліквідовано, реорганізовано, призупинено (suspended, mostly since 2022) and
blank status are dropped as inactive. Evening (shift) schools are adult education, and inter-school training
workshops (міжшкільний навчально-виробничий комбінат) and out-of-school complexes are not schools; all are dropped.
Branches (філії) have their own record and building and are kept as schools.

Hromada. The first nine characters of a KATOTTG code (UA, oblast, raion, hromada) are the hromada code, which is the
ADM3 p-code of the OCHA common operational dataset (COD-AB) for Ukraine, version 05 (valid from 1 September 2025,
CC BY-IGO); every operating school's code is in it. Kyiv is one unit (UA8000000).

Classification (pipeline/crosswalks/ua_edebo.csv): комунальна (owned by a local council) and державна (state) are
public; приватна (private) and корпоративна (corporate) are private_unspecified, since the register has no funding
or operator-kind field.
"""
from __future__ import annotations

import json
import re
import time
import unicodedata

import duckdb
import numpy as np
import pyogrio
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only

API = "https://registry.edbo.gov.ua/api/opendata/institutions?ut=3&rg={rg}&exp=json"
# KOATUU oblast codes; 01 (Crimea) and 85 (Sevastopol) are not served.
REGIONS = ["05", "07", "12", "14", "18", "21", "23", "26", "32", "35", "44", "46", "48", "51", "53", "56", "59", "61",
           "63", "65", "68", "71", "73", "74", "80"]
URL_BOUNDS = ("https://data.humdata.org/dataset/d23f529f-31e4-4021-a65b-13987e5cfb42/resource/"
              "51ca7001-908b-4f57-be58-e85e10c6d3c4/download/ukr_admin_boundaries.gdb.zip")
BOUNDS_FILE = "ukr_admin_boundaries_v05.gdb.zip"
BOUNDS_LAYER = "ukr_admin3"

META = {
    "source": "ua_edebo",
    "kind": "type_only",
    "country_iso3": "UKR",
    "name": "Register of educational entities: general secondary education institutions (EDEBO open data)",
    "publisher": "Ministry of Education and Science of Ukraine; State Enterprise Inforesurs (EDEBO)",
    "url": "https://registry.edbo.gov.ua/opendata/",
    "download_urls": [API.format(rg="<region>"), URL_BOUNDS],
    "licence": "Not stated (EDEBO open data); boundaries: CC BY-IGO (OCHA COD-AB Ukraine)",
    "licence_url": None,
    "reference_year": 2026,
    "notes": ("Operating general secondary schools, without coordinates: they give a type to OpenStreetMap schools "
              "whose hromada and name match uniquely. Crimea and Sevastopol are not served. Suspended, liquidated and "
              "reorganised schools, evening schools and inter-school training workshops are dropped. Private and "
              "corporate schools are private_unspecified (no funding or operator field)."),
}

LEVEL = {"початкова школа": "primary", "гімназія": "multiple", "гімназія-інтернат": "multiple"}
SECONDARY = ("ліцей", "науковий ліцей", "мистецький ліцей", "спортивний ліцей", "ліцей-інтернат", "науковий ліцей-інтернат",
             "ліцей-інтернат спортивного профілю", "ліцей з посиленою військово-фізичною підготовкою", "коллегіум",
             "військовий (військово-морський, військово-спортивний) ліцей")
OUT_TYPES = {"вечірня (змінна) школа": "evening (shift) school, adult education",
             "міжшкільний навчально-виробничий комбінат": "inter-school training workshop, not a school",
             "позашкільний навчально-виховний комплекс": "out-of-school education complex"}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for rg in REGIONS:
        path = d / f"edebo_ut3_rg{rg}.json"
        if refresh or not path.exists():
            time.sleep(1.0)
        common.fetch(API.format(rg=rg), path, refresh=refresh,
                     note=f"EDEBO open data, general secondary education institutions (ut=3), region {rg}")
    common.fetch(URL_BOUNDS, d / BOUNDS_FILE, refresh=refresh,
                 note="OCHA COD-AB Ukraine administrative boundaries v05 (valid on 2025-09-01), file geodatabase")


def _level(typ: str) -> str:
    return LEVEL.get(typ) or ("secondary" if typ in SECONDARY else "multiple")


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    bounds = set(_read_bounds(geometry=False)[0])
    recs = []
    for rg in REGIONS:
        recs += json.loads((d / f"edebo_ut3_rg{rg}.json").read_text(encoding="utf-8"))
    recs.sort(key=lambda x: int(x["Код в ЄДЕБО"]))
    rows = []
    for x in recs:
        sid, status, typ = str(x["Код в ЄДЕБО"]), (x["Статус"] or "").strip(), (x["Тип закладу"] or "").strip()
        if status != "працює":
            log.add(src, sid, "register_inactive", f"Статус={status or '(blank)'}")
            continue
        if typ in OUT_TYPES:
            log.add(src, sid, "register_out_of_scope", OUT_TYPES[typ])
            continue
        kat = (x["Код КАТОТТГ"] or "").strip()
        code = kat[:9] if re.fullmatch(r"UA\d{17}", kat) else None
        if code is None:
            log.add(src, sid, "register_bad_katottg_code", kat)
        elif code not in bounds:
            log.add(src, sid, "register_municipality_not_in_boundaries_flag", f"{kat} -> {code}; kept")
        own = (x["Форма власності"] or "").strip()
        rows.append((src, sid, META["country_iso3"], code, (x["Назва закладу освіти"] or "").strip(), _level(typ), own,
                     META["reference_year"]))

    xw = load_crosswalk(src)
    for raw in sorted({r[6] for r in rows} - set(xw)):
        log.add(src, raw, "register_unmapped_management_value_flag",
                f"{sum(r[6] == raw for r in rows)} schools; mapped to unknown")
    con = duckdb.connect()
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR,
        name VARCHAR, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR)""")
    unk = {"mgmt_type": "unknown", "group": "unknown"}
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(*r[:7], xw.get(r[6], unk)["mgmt_type"], r[7], xw.get(r[6], unk)["group"]) for r in rows])
    stats = write_type_only(con, "reg", META, log)
    stats["n_register_records"] = len(recs)
    return stats


# --------------------------------------------------------------------------- hromada of a point

def _read_bounds(geometry: bool = True):
    """(ADM3 p-codes, geometries in WGS84 or None) of the COD-AB Ukraine hromada layer."""
    path = f"/vsizip/{raw_dir(META) / BOUNDS_FILE}/ukr_admin_boundaries.gdb"
    meta, _, geom, fields = pyogrio.raw.read(path, layer=BOUNDS_LAYER, columns=["adm3_pcode"], read_geometry=geometry)
    codes = fields[list(meta["fields"]).index("adm3_pcode")].tolist()
    assert meta["crs"] == "EPSG:4326" and len(codes) > 1700 and all(re.fullmatch(r"UA\d{7}", c) for c in codes), \
        f"ua_edebo: unexpected boundaries {meta['crs']} {len(codes)}"
    return codes, (shapely.from_wkb(geom) if geometry else None)


_TREE: tuple | None = None


def _tree():
    global _TREE
    if _TREE is None:
        codes, geoms = _read_bounds()
        _TREE = (np.array(codes, dtype=object), geoms, shapely.STRtree(geoms))
    return _TREE


def admin_codes(lat, lon) -> list:
    """COD-AB ADM3 p-code (= first nine characters of KATOTTG) of the hromada containing each point, else None.

    A point on a shared border takes the lowest code."""
    codes, _, tree = _tree()
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    out: list = [None] * len(lat)
    pi, gi = tree.query(shapely.points(lon, lat), predicate="intersects")
    for p, g in sorted(zip(pi.tolist(), codes[gi].tolist())):
        if out[p] is None:
            out[p] = g
    return out


# --------------------------------------------------------------------------- name normaliser

GENERIC = frozenset("""ліцей ліцею ліцеєм ліцеї гімназія гімназії гімназією школа школи школою шк заклад закладу
    закладом загальної середньої освіти освіта ступенів ступеня ступені ст загальноосвітня загальноосвітньої
    загальноосвітній загальноосвітнього середня середньої спеціалізована спеціалізованої спеціальна спеціальної
    спеціалізований початкова початкової початковою навчально навчальний навчального виховний виховного комплекс
    комплексу інтернат інтернатом санаторна опорний опорного опорна філія філії відокремлений структурний підрозділ
    комунальний комунальна комунального комунальної кз кзо приватний приватна приватного пз пзо установа установи
    організація заклад імені ім з та і й зош сзш сш зсш ззсо оззсо ззо нвк дошкільний дошкільного дошкільним
    садок дитячий""".split())
FOUNDER = re.compile(r"[\w-]+\s+(міської|селищної|сільської|районної|обласної)\s+(військової\s+|державної\s+)?"
                     r"(ради|адміністрації)\b.*$")
TRAILER = re.compile(r"[\w-]+\s+(району|області)\b")
PLACE = re.compile(r"(?<!\w)(м|міста|смт|селища|села|с|сел)(?!\w)\s*\.?\s*[\w-]+")


def normalize(name) -> str:
    """Core of a school name: lower-case, no punctuation, founder clause, place qualifiers and generic words removed.

    'Ощівська гімназія Горохівської міської ради Луцького району Волинської області' -> 'ощівська';
    'Ліцей №253 Святошинського району міста Києва' -> '253'; 'Харківський ліцей №97' -> 'харківський 97'.
    Numbers stay; Roman numerals (I-III) and single letters are dropped."""
    s = unicodedata.normalize("NFC", name or "").lower()
    s = re.sub(r"[ʼ’‘'`]", "", s)            # apostrophes inside words: Задвір'янський
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"[«»\"“”„]", " ", s)
    s = FOUNDER.sub(" ", s)
    s = TRAILER.sub(" ", s)
    s = PLACE.sub(" ", s)
    toks = re.sub(r"[\W_]+", " ", s).split()
    return " ".join(t for t in toks if t not in GENERIC and not re.fullmatch(r"[іiїvх]+", t)
                    and not (len(t) == 1 and t.isalpha()))
