"""Nepal: Ministry of Education, Science and Technology school register (type-only, by COD-AB palika)."""
from __future__ import annotations

import csv
import json
import re
import unicodedata
from collections import Counter, defaultdict
from functools import lru_cache
from zipfile import ZipFile

import common
from common import DropLog
from registers import raw_dir
from registers._municipal import build_types, codes_at, polygon_index

REGISTER_FILE = "moest-school-list-b-2024.tsv"
REGISTER_URL = ("https://raw.githubusercontent.com/moest-np/incubator/main/"
                "2024-05_school_mapping/solutions/solution2/data/raw/school_list_B.tsv")
BOUNDARIES_FILE = "npl_admin_boundaries.geojson.zip"
BOUNDARIES_URL = ("https://data.humdata.org/dataset/07db728a-4f0f-4e98-8eb0-8fa9df61f01c/resource/"
                  f"dea34e50-37d5-4e36-98ae-2b7b1b4c43de/download/{BOUNDARIES_FILE}")

META = {
    "source": "np_moest",
    "country_iso3": "NPL",
    "kind": "type_only",
    "name": "Nepal School Directory (MoEST School Mapping List B)",
    "publisher": "Nepal Ministry of Education, Science and Technology (moest-np); OCHA Nepal for boundaries",
    "url": "https://github.com/moest-np/incubator/tree/main/2024-05_school_mapping",
    "download_urls": [REGISTER_URL, BOUNDARIES_URL],
    "licence": "Register: CC0 1.0; boundaries: CC BY 3.0 IGO",
    "licence_url": "https://github.com/moest-np/incubator/blob/main/LICENSE",
    "reference_year": 2024,
    "boundaries": {
        "name": "Nepal - Subnational Administrative Boundaries (COD-AB ADM3, v02)",
        "publisher": "Survey Department of Nepal and OCHA Nepal via HDX",
        "url": "https://data.humdata.org/dataset/cod-ab-npl",
        "licence": "CC BY 3.0 IGO",
        "licence_url": "https://creativecommons.org/licenses/by/3.0/igo/legalcode",
    },
    "notes": (
        "Official Ministry of Education, Science and Technology school list (CC0 1.0, May-June 2024) covering all "
        "753 local levels, without coordinates. Type codes are verified against CEHRD Flash I Report 2081 provincial "
        "totals: 2 = Community/Samudayik (public), 1 = Institutional/Sansthagat (private_independent), "
        "3 = Religious/traditional (private_unspecified, group religious), 4 = undocumented/mixed (unknown). "
        "Inactive records (status=0) and unambiguous pre-primary-only centres are dropped; local-level names are "
        "reconciled to OCHA COD-AB v02 ADM3 municipality polygons."
    ),
}

# District spelling differences between MoEST list_B and OCHA COD-AB v02.
DISTRICT_ALIASES = {
    "chitwan": "chitawan",
    "dhanusha": "dhanusa",
    "nawalpur": "nawalparasieast",
    "nawalparasi": "nawalparasiwest",
    "rukumpaschim": "rukumwest",
    "rukumpurba": "rukumeast",
    "tanahun": "tanahu",
    "tehrathum": "terhathum",
}

# Municipality romanization/spelling differences between MoEST list_B and OCHA COD-AB v02
# within the same district: (cod_district_norm, list_b_local_level_norm) -> cod_adm3_pcode.
PALIKA_ALIASES = {
    ("achham", "panchadewalbinayak"): "NP0769304",
    ("achham", "turmakhad"): "NP0769406",
    ("baglung", "jaimini"): "NP0443304",
    ("baitadi", "dasharathchanda"): "NP0774301",
    ("baitadi", "pancheshwar"): "NP0774404",
    ("baitadi", "purchaudi"): "NP0774302",
    ("bajhang", "chhabispathivera"): "NP0767407",
    ("banke", "nepalgunj"): "NP0557201",
    ("bara", "nijgadh"): "NP0233301",
    ("bara", "pachrautapiparpati"): "NP0233304",
    ("bara", "parwanipur"): "NP0233401",
    ("bhojpur", "pauwadungma"): "NP0110405",
    ("bhojpur", "temkemaiyung"): "NP0110402",
    ("chitawan", "ratnangar"): "NP0335302",
    ("dadeldhura", "bhageshwar"): "NP0773401",
    ("dadeldhura", "ganayapdhura"): "NP0773405",
    ("dailekh", "aathabis"): "NP0661301",
    ("dang", "banglachuli"): "NP0556405",
    ("darchula", "byans"): "NP0775401",
    ("dhading", "dhunibeshi"): "NP0330302",
    ("dhading", "gangjamuna"): "NP0330402",
    ("dhading", "neelakantha"): "NP0330301",
    ("dhanusa", "kshireshwarnath"): "NP0217303",
    ("dhanusa", "mukhiyapattimusaharniya"): "NP0217405",
    ("dolakha", "kalinchok"): "NP0322403",
    ("doti", "bogtanfudsil"): "NP0770407",
    ("gorkha", "chumanuwari"): "NP0436401",
    ("gulmi", "gulmidarbar"): "NP0551405",
    ("gulmi", "satyawati"): "NP0551409",
    ("ilam", "phakphokthum"): "NP0103401",
    ("jajarkot", "bheri"): "NP0660302",
    ("jajarkot", "nalagad"): "NP0660303",
    ("jhapa", "bahradashi"): "NP0104405",
    ("jhapa", "kachankawal"): "NP0104407",
    ("jhapa", "kanakai"): "NP0104303",
    ("jumla", "patrasi"): "NP0663403",
    ("kanchanpur", "bheemdatt"): "NP0772302",
    ("kanchanpur", "laljhandi"): "NP0772402",
    ("kapilbastu", "maharajgunj"): "NP0549305",
    ("khotang", "ainselukharka"): "NP0112401",
    ("khotang", "kepilasagadhi"): "NP0112402",
    ("lamjung", "besishahar"): "NP0437302",
    ("lamjung", "dudhpokhari"): "NP0437404",
    ("mahottari", "balwa"): "NP0218307",
    ("mahottari", "ekdara"): "NP0218403",
    ("mahottari", "jaleshwar"): "NP0218309",
    ("mahottari", "pipra"): "NP0218405",
    ("manang", "manangngisyang"): "NP0438401",
    ("manang", "narso"): "NP0438404",
    ("morang", "sunawarshi"): "NP0105307",
    ("morang", "sundarharaincha"): "NP0105302",
    ("mugu", "mugumkarmarong"): "NP0665403",
    ("mustang", "baragaunmuktikshetra"): "NP0445403",
    ("mustang", "gharapjhong"): "NP0445404",
    ("nawalparasiwest", "pratappur"): "NP0547403",
    ("nawalparasiwest", "sunwal"): "NP0547301",
    ("nawalparasieast", "gaindakot"): "NP0447304",
    ("palpa", "bagnaskali"): "NP0546405",
    ("panchthar", "hilihang"): "NP0102401",
    ("parbat", "paiyun"): "NP0442405",
    ("parsa", "jaganathpur"): "NP0234405",
    ("pyuthan", "jhimruk"): "NP0555403",
    ("ramechhap", "dorambasailung"): "NP0321402",
    ("rukumwest", "aathbiskot"): "NP0652301",
    ("rukumeast", "puthauttarganga"): "NP0552402",
    ("rupandehi", "butwol"): "NP0548201",
    ("salyan", "bagchaur"): "NP0653302",
    ("salyan", "bangadkupinde"): "NP0653301",
    ("sankhuwasabha", "chainpur"): "NP0109303",
    ("sankhuwasabha", "khandbari"): "NP0109301",
    ("sarlahi", "dhankaul"): "NP0219403",
    ("sarlahi", "harion"): "NP0219302",
    ("sarlahi", "malangwa"): "NP0219309",
    ("sindhuli", "ghanglekh"): "NP0320403",
    ("sindhuli", "hariharpurgadhi"): "NP0320401",
    ("sindhupalchok", "barhabise"): "NP0323303",
    ("sindhupalchok", "chautarasangachokgadhi"): "NP0323302",
    ("sindhupalchok", "indrawati"): "NP0323405",
    ("sunsari", "barahkshetra"): "NP0106301",
    ("sunsari", "dewanganj"): "NP0106405",
    ("surkhet", "lekbesi"): "NP0659304",
    ("surkhet", "panchpuri"): "NP0659301",
    ("tanahu", "rishing"): "NP0440403",
    ("taplejung", "aathraitribeni"): "NP0101406",
    ("taplejung", "phaktanglung"): "NP0101401",
    ("terhathum", "aathrai"): "NP0108403",
    ("udayapur", "limchungbung"): "NP0114402",
}

PREPRIMARY_RE = re.compile(
    r"\b(?:pre[\s\-]*primary|kindergarten|nursery|ecd|eced|bal[\s\-]*bikas[h]?\s+kendra|"
    r"balbikas[h]?\s+kendra|child[\s\-]*development[\s\-]*cent(?:er|re))\b",
    re.IGNORECASE,
)
FORMAL_LEVEL_RE = re.compile(
    r"\b(?:primary|secondary|basic|high\s+school|madhyamik|madhyamic|aadharbhut|adharbhut|"
    r"prathamik|pra\.?\s*v|ni\.?\s*ma\.?\s*v|ma\.?\s*v|aa\.?\s*v|ebs|boarding|academy)\b",
    re.IGNORECASE,
)


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(REGISTER_URL, d / REGISTER_FILE, refresh=refresh, note=META["name"])
    common.fetch(BOUNDARIES_URL, d / BOUNDARIES_FILE, refresh=refresh, note=META["boundaries"]["name"])
    _boundaries.cache_clear()


def _norm_place(name: str) -> str:
    s = unicodedata.normalize("NFKD", (name or "").casefold())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(
        r"\b(?:sub[\s\-]*metropolitan|metropolitan|rural|urban|municipality|city|"
        r"gaunpalika|nagarpalika|mahanagarpalika|upamahanagarpalika)\b",
        "",
        s,
    )
    return re.sub(r"[^a-z0-9]+", "", s)


def _phonetic_place(name: str) -> str:
    s = _norm_place(name)
    for src, dst in (
        ("ksh", "c"), ("chh", "c"), ("ch", "c"), ("sh", "s"), ("ph", "f"),
        ("ee", "i"), ("oo", "u"), ("ou", "au"), ("ow", "au"), ("v", "b"), ("w", "b"),
        ("y", "i"), ("dh", "d"), ("th", "t"), ("bh", "b"), ("kh", "k"), ("gh", "g"),
        ("jh", "j"), ("nh", "n"),
    ):
        s = s.replace(src, dst)
    return re.sub(r"(.)\1+", r"\1", s)


@lru_cache(maxsize=1)
def _boundaries():
    with ZipFile(raw_dir(META) / BOUNDARIES_FILE) as zipped:
        features = json.loads(zipped.read("npl_admin3.geojson"))["features"]
    # COD-AB ADM3 code digit 7: 1-4 are Nepal's 753 municipalities; 5 marks protected areas/reserves.
    palikas = [f for f in features if str(f["properties"]["adm3_pcode"])[6:7] != "5"]
    tree, codes = polygon_index(palikas, "adm3_pcode")
    assert len(codes) == 753 and len(set(codes)) == 753, f"Expected 753 Nepal municipalities, got {len(codes)}"
    exact: dict[tuple[str, str], set[str]] = defaultdict(set)
    phonetic: dict[tuple[str, str], set[str]] = defaultdict(set)
    for f in palikas:
        p = f["properties"]
        d = _norm_place(p["adm2_name"])
        code = str(p["adm3_pcode"])
        exact[(d, _norm_place(p["adm3_name"]))].add(code)
        phonetic[(d, _phonetic_place(p["adm3_name"]))].add(code)
    return tree, codes, exact, phonetic


def admin_codes(lat, lon) -> list:
    tree, codes, _, _ = _boundaries()
    return codes_at(tree, codes, lat, lon)


def _locate(district: str, local_level: str) -> str | None:
    _, _, exact, phonetic = _boundaries()
    d = DISTRICT_ALIASES.get(_norm_place(district), _norm_place(district))
    m = _norm_place(local_level)
    if (d, m) in PALIKA_ALIASES:
        return PALIKA_ALIASES[(d, m)]
    cands = exact.get((d, m), set())
    if len(cands) == 1:
        return next(iter(cands))
    cands = phonetic.get((d, _phonetic_place(local_level)), set())
    if len(cands) == 1:
        return next(iter(cands))
    return None


def _clean_tokens(name: str) -> str:
    s = unicodedata.normalize("NFKD", (name or "").casefold())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^\w\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    # Multi-word Nepali/English school level phrases -> canonical tokens.
    for pat, repl in (
        (r"\b(?:ni\.?\s*ma\.?\s*v(?:i)?|nimabi|nimna\s+madhyami[ck]|lower\s+secondary)\b", " lowersecondary "),
        (r"\b(?:uchha\s+madhyami[ck]|higher\s+secondary|h\.?\s*s\.?\s*s)\b", " highersecondary "),
        (r"\b(?:ma\.?\s*v(?:i)?|mabi|madhyami[ck]|s\.?\s*s)\b", " secondary "),
        (r"\b(?:pra\.?\s*v(?:i)?|prabi|prathamik)\b", " primary "),
        (r"\b(?:aa\.?\s*v(?:i)?|aabi|aadharbhut|adharbhut|aadharboot|adharboot|aadharbhoot)\b", " basic "),
        (r"\b(?:e\.?\s*b\.?\s*s)\b", " english boarding "),
        (r"\b(?:vidyalaya|bidyalaya|vidhyalaya|bidhyalaya|vidyalay|bidyalay|school|schools)\b", " "),
        (r"\b(?:shree|shri|sri|pvt|ltd)\b", " "),
    ):
        s = re.sub(pat, repl, s)
    return s


def normalize(name) -> str:
    """Pass 1: strip honorifics and generic 'school'/'vidyalaya', standardise level terms."""
    return re.sub(r"[^a-z0-9]+", "", _clean_tokens(name or ""))


def normalize_loose(name) -> str:
    """Pass 2: drop trailing address after comma and strip level/generic qualifiers."""
    head = (name or "").split(",", 1)[0]
    s = _clean_tokens(head)
    s = re.sub(
        r"\b(?:primary|lowersecondary|highersecondary|secondary|basic|english|boarding|"
        r"academy|public|community|institutional|model|namuna|high|higher|lower)\b",
        " ",
        s,
    )
    return re.sub(r"[^a-z0-9]+", "", s)


def build(log: DropLog) -> dict:
    source = META["source"]
    counts: Counter[str] = Counter()

    def rows():
        with (raw_dir(META) / REGISTER_FILE).open(encoding="utf-8-sig", newline="") as f:
            for line, rec in enumerate(csv.DictReader(f, delimiter="\t"), start=2):
                counts["n_rows_read"] += 1
                sid = (rec.get("school_id") or "").strip()
                if not sid:
                    counts["n_missing_id"] += 1
                    log.add(source, f"row:{line}", "register_missing_source_id", "")
                    continue
                status = (rec.get("status") or "").strip()
                name = " ".join((rec.get("name") or "").split())
                if status != "1":
                    counts["n_inactive"] += 1
                    log.add(source, sid, "register_inactive", f"status={status}: {name}")
                    continue
                if PREPRIMARY_RE.search(name) and not FORMAL_LEVEL_RE.search(name):
                    counts["n_out_of_scope"] += 1
                    log.add(source, sid, "register_out_of_scope", name)
                    continue
                code = _locate(rec.get("district") or "", rec.get("local_level") or "")
                if code is None:
                    counts["n_unmatched_palika"] += 1
                    log.add(
                        source,
                        sid,
                        "register_no_municipality_or_name",
                        f"{rec.get('district')} / {rec.get('local_level')}",
                    )
                    continue
                raw_type = (rec.get("type") or "").strip()
                yield sid, code, name, "unknown", raw_type

    stats = build_types(rows(), META, log)
    return stats | dict(counts)
