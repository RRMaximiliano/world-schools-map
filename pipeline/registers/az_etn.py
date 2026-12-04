"""Azerbaijan: Ministry of Science and Education general education school register (type-only).

Downloads the official CC0 CSV `Ümumi təhsil müəssisələrinin regionlar üzrə tabeliyi` from Azerbaijan's
national Open Data Portal (`admin.opendata.az`), listing all 4,199 general education schools with their
governing authority (`Əsas tabeçilik`: 14 regional/city education departments, Nakhchivan Ministry of
Education, other state bodies, or `Özəl müəssisələr` [private]), school name (`Məktəbin adı`), district/city
(`Rayon`), and school type (`Təhsil müəssisəsinin tipi`).

Joined to geoBoundaries gbOpen AZE ADM2 (CC BY-SA 3.0, 79 districts/cities). Baku's 12 urban districts map to
`baku` (`Baku City`), and city/district pairs (`Lankaran`, `Shaki`, `Shusha`, `Yevlakh`) are merged to match
the CSV's single rayon label. Evening/adult schools (`Axşam məktəbi`, n=5) and the single placeholder test row
(`Şərti məktəb` / `Şərti rayon`) are dropped.
"""
from __future__ import annotations

import csv
import io
import json
import re
import unicodedata

import duckdb
import numpy as np
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only

URL_CSV = ("https://admin.opendata.az/dataset/4cbfe803-80d2-4c55-8e37-ef2dc62051c3/"
           "resource/a298ee50-f24b-424f-9870-aa7d44e6ac5f/download/"
           "umumi-thsil-mussislrinin-regionlar-uzr-tabeliyi.csv")
FILE_CSV = "az_etn_schools.csv"
URL_BOUNDS = ("https://www.geoboundaries.org/data/snapshots/"
              "1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc/"
              "gbOpen/AZE/ADM2/geoBoundaries-AZE-ADM2.geojson")
FILE_BOUNDS = "geoBoundaries-AZE-ADM2.geojson"

META = {
    "source": "az_etn",
    "kind": "type_only",
    "country_iso3": "AZE",
    "name": "Ümumi təhsil müəssisələrinin regionlar üzrə tabeliyi (type-only)",
    "publisher": "Azərbaycan Respublikasının Elm və Təhsil Nazirliyi (via opendata.az); boundaries: geoBoundaries (CC BY-SA 3.0)",
    "url": "https://opendata.az/",
    "download_urls": [URL_CSV, URL_BOUNDS],
    "licence": "CC0 1.0; boundaries: CC BY-SA 3.0",
    "licence_url": "https://creativecommons.org/publicdomain/zero/1.0/",
    "reference_year": 2025,
    "notes": ("Type-only register of all general education schools in Azerbaijan from the Ministry of Science and "
              "Education's CC0 open dataset on opendata.az, joined to geoBoundaries AZE ADM2 districts/cities. "
              "Baku's 12 urban districts map to Baku City. Evening schools (Axşam məktəbi) and 1 placeholder row "
              "(Şərti məktəb) are dropped."),
}

BAKU_DISTRICTS = {
    "binəqədi", "nərimanov", "nəsimi", "nizami", "pirallahı", "qaradağ",
    "sabunçu", "səbail", "suraxanı", "xətai", "xəzər", "yasamal",
}

RAYON_TO_CODE = {
    "abşeron": "absheron",
    "astara": "astara",
    "ağcabədi": "aghjabadi",
    "ağdam": "agdam",
    "ağdaş": "agdash",
    "ağdərə": "tartar",       # Re-established Dec 2023 largely from Tartar/Kalbajar; ADM2 uses pre-2023 boundaries
    "ağstafa": "agstafa",
    "ağsu": "agsu",
    "babək": "babek",
    "balakən": "balakan",
    "beyləqan": "beylagan",
    "biləsuvar": "bilasuvar",
    "bərdə": "barda",
    "culfa": "julfa",
    "cəbrayıl": "jabrayil",
    "cəlilabad": "jalilabad",
    "daşkəsən": "dashkasan",
    "füzuli": "fuzuli",
    "goranboy": "goranboy",
    "göygöl": "goygol",
    "göyçay": "goychay",
    "gədəbəy": "gadabay",
    "gəncə": "ganja",
    "hacıqabul": "hajigabul",
    "kürdəmir": "kurdamir",
    "kəlbəcər": "kalbajar",
    "kəngərli": "kangarli",
    "laçın": "lachin",
    "lerik": "lerik",
    "lənkəran": "lankaran",
    "masallı": "masally",
    "mingəçevir": "mingachevir",
    "naftalan": "naftalan",
    "naxçıvan": "nakhchivan",
    "neftçala": "neftchala",
    "ordubad": "ordubad",
    "oğuz": "oghuz",
    "qax": "qakh",
    "qazax": "qazakh",
    "qobustan": "gobustan",
    "quba": "quba",
    "qubadlı": "qubadli",
    "qusar": "qusar",
    "qəbələ": "qabala",
    "saatlı": "saatly",
    "sabirabad": "sabirabad",
    "salyan": "salyan",
    "samux": "samukh",
    "siyəzən": "siazan",
    "sumqayıt": "sumqayit",
    "sədərək": "sadarak",
    "tovuz": "tovuz",
    "tərtər": "tartar",
    "ucar": "ujar",
    "xankəndi": "khankendi",
    "xaçmaz": "khachmaz",
    "xocalı": "khojaly",
    "xocavənd": "khojavend",
    "xızı": "khizi",
    "yardımlı": "yardymli",
    "yevlax": "yevlakh",
    "zaqatala": "zaqatala",
    "zəngilan": "zangilan",
    "zərdab": "zardab",
    "imişli": "imishli",
    "ismayıllı": "ismailli",
    "şabran": "shabran",
    "şahbuz": "shahbuz",
    "şamaxı": "shamakhi",
    "şirvan": "shirvan",
    "şuşa": "shusha",
    "şəki": "shaki",
    "şəmkir": "shamkir",
    "şərur": "sharur",
}


def _bound_code(shape_name: str) -> str:
    s = re.sub(r"\s+(District|City)$", "", (shape_name or "").strip(), flags=re.I)
    return s.lower().strip()


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(URL_CSV, d / FILE_CSV, refresh=refresh, note="Azerbaijan ETN general education schools CSV (CC0)")
    common.fetch(URL_BOUNDS, d / FILE_BOUNDS, refresh=refresh, note="geoBoundaries gbOpen AZE ADM2 (CC BY-SA 3.0)")


def _load_bounds():
    d = raw_dir(META)
    gj = json.loads((d / FILE_BOUNDS).read_text(encoding="utf-8"))
    codes, geoms = [], []
    for f in gj["features"]:
        codes.append(_bound_code(f["properties"]["shapeName"]))
        geoms.append(shapely.geometry.shape(f["geometry"]))
    return codes, geoms


def _level(stype: str, name: str) -> str:
    n = (name or "").lower()
    if "ibtidai" in n:
        return "primary"
    return "multiple"


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    bound_codes = set(_load_bounds()[0])
    xw = load_crosswalk(src)

    raw_rows = list(csv.reader(io.StringIO((d / FILE_CSV).read_bytes().decode("utf-8-sig"))))
    rows = []
    for i, r in enumerate(raw_rows[1:], start=1):
        if len(r) < 4:
            continue
        auth, name, rayon, stype = (c.strip() for c in r[:4])
        sid = str(i)
        if not name or rayon.lower() == "şərti rayon" or name.lower() == "şərti məktəb":
            log.add(src, sid, "register_out_of_scope", f"placeholder: {rayon}; {name}")
            continue
        if stype == "Axşam məktəbi":
            log.add(src, sid, "register_out_of_scope", f"evening school: {name}")
            continue

        rk = rayon.lower().replace("i̇", "i")
        if rk in BAKU_DISTRICTS:
            ac = "baku"
        else:
            ac = RAYON_TO_CODE.get(rk)
        if ac is None or ac not in bound_codes:
            log.add(src, sid, "register_unknown_municipality", f"{rayon} -> {ac}; {name}")
            continue

        rows.append((src, sid, META["country_iso3"], ac, name, _level(stype, name),
                     auth, xw[auth]["mgmt_type"], META["reference_year"], xw[auth]["group"]))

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


GENERIC = frozenset("""tam orta umumi umumi-tehsil mekteb mektebi lisey liseyi gimnaziya gimnaziyasi
    ibtidai internat xususi nomreli sayli adina rayon rayonu seher seheri kend kendi qesebe qesebesi
    no n nr""".split())


def normalize(name) -> str:
    s = (name or "").lower().replace("ə", "e").replace("ı", "i").replace("ğ", "g").replace("ş", "s").replace("ç", "c").replace("ö", "o").replace("ü", "u")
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
