"""Serbia: Ministry of Education (MPN) primary and secondary school contact registers (type-only).

Downloads the official open JSON directories for primary education (Osnovno obrazovanje, 1,277 institutions) and
secondary education (Srednje obrazovanje, 593 institutions) from opendata.mpn.gov.rs (Serbian Open Data License,
via data.gov.rs). The files carry each school's unique `maticniBroj`, name (`nazivUstanove`), municipality
(`opstina`), district (`okrug`) and founder type (`vrstaOsnivacaPoUstanovi`: Јавна установа / Приватна установа),
but no coordinates, so this module is `kind = "type_only"`.

Municipal boundaries come from geoBoundaries gbOpen SRB ADM2 (145 municipalities, ODbL 1.0). The 17 urban
municipalities of Belgrade map to `Belgrade`; the 5 urban municipalities of Niš map to `Nis City`; and the city
municipalities Sevojno, Kostolac and Vranjska Banja map to Užice, Požarevac and Vranje respectively. Schools in
Kosovo districts (Косовски, Косовско-митровачки, Косовско-поморавски, Пећки, Призренски) lie outside the SRB
ADM2 boundary file and belong to ISO3 `XKX`, so they are dropped (`register_out_of_scope`).

Name normalisation transliterates Serbian Cyrillic to Latin, folds diacritics (`đ -> d`, `č/ć -> c`, `š -> s`,
`ž -> z`), and strips generic school words so Cyrillic register names match both Cyrillic and Latin OpenStreetMap
school names.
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
URL_OO = "https://opendata.mpn.gov.rs/srv/Oo/kontaktPodaciJSON"
URL_SO = "https://opendata.mpn.gov.rs/srv/So/kontaktPodaciJSON"
URL_BOUNDS = ("https://www.geoboundaries.org/data/snapshots/"
              "1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc/"
              "gbOpen/SRB/ADM2/geoBoundaries-SRB-ADM2.geojson")
FILE_OO = f"mpn_oo_kontakt_{SNAPSHOT}.json"
FILE_SO = f"mpn_so_kontakt_{SNAPSHOT}.json"
FILE_BOUNDS = "geoBoundaries-SRB-ADM2.geojson"

META = {
    "source": "rs_mpn",
    "kind": "type_only",
    "country_iso3": "SRB",
    "name": "MPN Open Data — Primary and Secondary Education Institutions (type-only)",
    "publisher": "Ministarstvo prosvete Republike Srbije (data.gov.rs); boundaries: geoBoundaries (ODbL 1.0)",
    "url": "https://data.gov.rs/sr/datasets/osnovno-obrazovanje-kontakt-podatsi-osnovni-podatsi/",
    "download_urls": [URL_OO, URL_SO, URL_BOUNDS],
    "licence": "Serbian Open Data License (SODL); boundaries: ODbL 1.0",
    "licence_url": "https://data.gov.rs/sr/terms/",
    "reference_year": 2026,
    "notes": ("Type-only register of active primary (Osnovno obrazovanje) and secondary (Srednje obrazovanje) "
              "institutions from Serbia's Ministry of Education open-data API, joined to geoBoundaries SRB ADM2 "
              "municipalities (145 units). Urban municipalities of Belgrade, Niš, Užice, Požarevac and Vranje are "
              "rolled up to their parent city polygons; Kosovo districts are outside SRB boundaries and dropped."),
}

CYR_TO_LAT = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ђ": "d", "е": "e", "ж": "z", "з": "z", "и": "i",
    "ј": "j", "к": "k", "л": "l", "љ": "lj", "м": "m", "н": "n", "њ": "nj", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "ћ": "c", "у": "u", "ф": "f", "х": "h", "ц": "c", "ч": "c", "џ": "dz", "ш": "s",
})

KOSOVO_OKRUG_SUBSTR = ("КОСОВ", "ПЕЋКИ", "ПРИЗРЕН")

# Sub-city urban municipalities (gradske opštine) rolled up to parent city in SRB-ADM2, plus spelling fix.
OPSTINA_OVERRIDE = {
    "barajevo": "belgrade",
    "vozdovac": "belgrade",
    "vracar": "belgrade",
    "grocka": "belgrade",
    "zvezdara": "belgrade",
    "zemun": "belgrade",
    "lazarevac": "belgrade",
    "mladenovac": "belgrade",
    "novi beograd": "belgrade",
    "obrenovac": "belgrade",
    "palilula beograd": "belgrade",
    "rakovica": "belgrade",
    "savski venac": "belgrade",
    "sopot": "belgrade",
    "stari": "belgrade",
    "surcin": "belgrade",
    "cukarica": "belgrade",
    "medijana": "nis",
    "niska banja": "nis",
    "palilula nis": "nis",
    "pantelej": "nis",
    "crveni krst": "nis",
    "vranjska banja": "vranje",
    "kostolac": "pozarevac",
    "sevojno": "uzice",
    "smederevska palanka": "smederevska palanka municipal",
}


def _norm_admin(s: str) -> str:
    x = (s or "").lower().translate(CYR_TO_LAT).replace("đ", "d")
    x = unicodedata.normalize("NFKD", x)
    x = "".join(c for c in x if not unicodedata.combining(c))
    x = re.sub(r"\b(city|municipality|grad|opstina)\b", " ", x)
    x = x.replace("dj", "d")
    return re.sub(r"[^a-z0-9]+", " ", x).strip()


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(URL_OO, d / FILE_OO, refresh=refresh, note=f"MPN Serbia primary schools JSON ({SNAPSHOT})")
    common.fetch(URL_SO, d / FILE_SO, refresh=refresh, note=f"MPN Serbia secondary schools JSON ({SNAPSHOT})")
    common.fetch(URL_BOUNDS, d / FILE_BOUNDS, refresh=refresh, note="geoBoundaries gbOpen SRB ADM2 (ODbL 1.0)")


def _load_bounds():
    d = raw_dir(META)
    gj = json.loads((d / FILE_BOUNDS).read_text(encoding="utf-8"))
    codes, geoms = [], []
    for f in gj["features"]:
        codes.append(_norm_admin(f["properties"]["shapeName"]))
        geoms.append(shapely.geometry.shape(f["geometry"]))
    return codes, geoms


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    bound_codes = set(_load_bounds()[0])

    # Merge primary and secondary; if the same maticniBroj appears in both, mark level='multiple'.
    by_id: dict[str, dict] = {}
    for lvl, fn in (("primary", FILE_OO), ("secondary", FILE_SO)):
        data = json.loads((d / fn).read_text(encoding="utf-8")).get("KontaktPodaci", [])
        for r in data:
            sid = str(r.get("maticniBroj") or "").strip()
            name = (r.get("nazivUstanove") or "").strip()
            okrug = (r.get("okrug") or "").strip()
            opstina = (r.get("opstina") or "").strip()
            vrsta = (r.get("vrstaOsnivacaPoUstanovi") or "").strip()
            if not sid:
                continue
            if any(sub in okrug.upper() for sub in KOSOVO_OKRUG_SUBSTR):
                log.add(src, sid, "register_out_of_scope", f"Kosovo district ({okrug}/{opstina}); outside SRB")
                continue
            ac = _norm_admin(opstina)
            ac = OPSTINA_OVERRIDE.get(ac, ac)
            if ac not in bound_codes:
                log.add(src, sid, "register_unknown_municipality", f"{opstina} ({okrug}) -> {ac}")
                continue
            if sid in by_id:
                if by_id[sid]["level"] != lvl:
                    by_id[sid]["level"] = "multiple"
                log.add(src, sid, "register_collapsed_to_site", f"appeared in both primary and secondary ({name})")
            else:
                by_id[sid] = {"sid": sid, "admin_code": ac, "name": name, "level": lvl, "mgmt_raw": vrsta}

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
    muzicka umetnicka masinska elektrotehnicka gradjevinska saobracajna trgovinska ugostiteljska hemijska
    privatna drzavna za obrazovanje vaspitanje dece ucenika sa domom i u na od iz po pri smetnjama razvoju
    skolski centar obrazovni sistem""".split())


def normalize(name) -> str:
    s = (name or "").lower().translate(CYR_TO_LAT).replace("đ", "d")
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
