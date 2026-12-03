"""Italy: MIM Anagrafe scuole statali and Anagrafe scuole paritarie, school year 2026/27 (type-only register).

The registers list every school site (plesso) with its school code, name and comune, but no coordinates, so they add
no points: 03b_registers.py gives their type to OpenStreetMap schools in the same comune whose normalised names match
uniquely. Both files exclude Valle d'Aosta and the autonomous provinces of Trento and Bolzano, which run their own
school systems.

Scope. State file: SCUOLA INFANZIA is pre-primary and dropped. Rows typed ISTITUTO COMPRENSIVO or ISTITUTO SUPERIORE
are the head-office codes of school groupings, and CONVITTO / EDUCANDATO rows are boarding institutions; neither is a
school site. CPIA (type CENTRO TERRITORIALE or characteristic CPIA), evening second-level courses (PERCORSO II
LIVELLO) and prison sections (SPEC. PER CARCERARI) are adult education, and hospital sections (C/O IST. OSPEDALIERO)
are classes inside hospitals; all are dropped. Of what is left, rows with SEDESCOLASTICA = NO are dropped as not a
school site. The field is not in the published record layout; in the data it is NO for every head-office code (e.g. a
circolo didattico code next to its own plesso at the same address) and SI for most plessi, so it is read as "this code
is a teaching site". Paritarie file: SCUOLA INFANZIA NON STATALE is dropped. Level: primaria -> primary; secondaria di
primo grado, licei, istituti tecnici, professionali, magistrali and d'arte -> secondary.

Comune. CODICECOMUNESCUOLA is the cadastral (Belfiore) code, not the ISTAT code. It is mapped to the six-digit ISTAT
code (PRO_COM_T) with ISTAT's Elenco comuni italiani. The boundaries are those of 1 January 2026; two comuni the
register still lists (Nanto F838, Castegnero C056) merged into Castegnero Nanto (024129) after that date, so they keep
their 1 January 2026 codes, which is what the boundary file has.

admin_codes() reads ISTAT's generalised comune boundaries, which come in WGS84 / UTM zone 32N (EPSG:32632) only, and
converts them to longitude and latitude with the Krüger series to fourth order (Karney 2011), sub-millimetre across
Italy, which spans about 10 degrees east of the zone's central meridian.
"""
from __future__ import annotations

import math
import re
import unicodedata

import duckdb
import numpy as np
import openpyxl
import pyogrio
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only

BASE = "https://dati.istruzione.it/opendata/opendata/catalogo/elements1/leaf/"
URL_STAT = BASE + "SCUANAGRAFESTAT20262720260901.csv"
URL_PAR = BASE + "SCUANAGRAFEPAR20262720260901.csv"
URL_COMUNI = "https://www.istat.it/storage/codici-unita-amministrative/Elenco-comuni-italiani.xlsx"
URL_BOUNDS = ("https://www.istat.it/storage/cartografia/confini_amministrativi/generalizzati/2026/"
              "Limiti01012026_g.zip")
BOUNDS_LAYER = "Com01012026_g/Com01012026_g_WGS84.shp"

META = {
    "source": "it_mim",
    "kind": "type_only",
    "country_iso3": "ITA",
    "name": "Anagrafe scuole statali and Anagrafe scuole paritarie 2026/27",
    "publisher": "Ministero dell'Istruzione e del Merito (MIM), Portale Unico dei Dati della Scuola",
    "url": "https://dati.istruzione.it/opendata/opendata/catalogo/elements1/?area=Scuole",
    "download_urls": [URL_STAT, URL_PAR, URL_COMUNI, URL_BOUNDS],
    "licence": "IODL 2.0 (MIM registers); ISTAT comune list and boundaries: CC BY 4.0 (ISTAT legal notes)",
    "licence_url": "https://www.dati.gov.it/iodl/2.0/",
    "reference_year": 2026,
    "notes": ("State and paritarie primary and secondary school sites for 2026/27, without coordinates: they give a "
              "type to OpenStreetMap schools whose comune and name match uniquely. Valle d'Aosta and the provinces "
              "of Trento and Bolzano are not in the registers. Paritarie are coded private_unspecified: most at "
              "these levels are privately run, many by religious bodies, but the register has no managing-body "
              "field. Infant schools, head-office codes, CPIA, adult evening courses, prison and hospital sections "
              "are dropped."),
}

# Cadastral codes of comuni merged after 1 January 2026 -> their ISTAT code in the 1 January 2026 boundaries.
PRE_MERGER = {"F838": "024071", "C056": "024027"}   # Nanto, Castegnero -> Castegnero Nanto (024129)

PRIMARY_TYPES = {"SCUOLA PRIMARIA", "SCUOLA PRIMARIA NON STATALE"}
SECONDARY_PREFIXES = ("SCUOLA PRIMO GRADO", "SCUOLA SEC. PRIMO GRADO", "SCUOLA SEC. SECONDO GRADO", "LICEO",
                      "ISTITUTO TECNICO", "IST TEC", "IST PROF", "ISTITUTO MAGISTRALE", "SCUOLA MAGISTRALE",
                      "ISTITUTO D'ARTE")
HEAD_OFFICE_TYPES = {"ISTITUTO COMPRENSIVO", "ISTITUTO SUPERIORE"}
BOARDING_TYPES = {"CONVITTO ANNESSO", "CONVITTO NAZIONALE", "EDUCANDATO"}
OUT_CHARACTERISTICS = {"CPIA": "CPIA adult education", "PERCORSO II LIVELLO": "adult second-level evening course",
                       "SPEC. PER CARCERARI": "prison section (adult education)",
                       "C/O IST. OSPEDALIERO": "hospital section"}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(URL_STAT, d / URL_STAT.rsplit("/", 1)[1], refresh=refresh,
                 note="MIM Anagrafe scuole statali, school year 2026/27 (DS0400SCUANAGRAFESTAT)")
    common.fetch(URL_PAR, d / URL_PAR.rsplit("/", 1)[1], refresh=refresh,
                 note="MIM Anagrafe scuole paritarie, school year 2026/27")
    common.fetch(URL_COMUNI, d / "Elenco-comuni-italiani.xlsx", refresh=refresh,
                 note="ISTAT Elenco comuni italiani (cadastral -> ISTAT comune codes)")
    common.fetch(URL_BOUNDS, d / "Limiti01012026_g.zip", refresh=refresh,
                 note="ISTAT generalised administrative boundaries at 1 January 2026, WGS84 / UTM 32N")


def _cadastral_to_istat() -> dict[str, str]:
    """Cadastral code -> six-digit ISTAT comune code, from the first sheet of the ISTAT list."""
    ws = openpyxl.load_workbook(raw_dir(META) / "Elenco-comuni-italiani.xlsx", read_only=True).worksheets[0]
    rows = ws.iter_rows(values_only=True)
    head = [str(h or "").strip().lower() for h in next(rows)]
    ic, cc = head.index("codice comune formato alfanumerico"), head.index("codice catastale del comune")
    out = {str(r[cc]).strip(): str(r[ic]).strip() for r in rows if r[ic] and r[cc]}
    assert len(out) > 7800 and all(len(v) == 6 for v in out.values()), "it_mim: unexpected ISTAT comune list"
    return {**out, **PRE_MERGER}


def _classify_state(typ: str, char: str, site: str) -> tuple[str | None, str, str]:
    """(level or None, drop reason, detail) for a row of the state file."""
    if typ == "SCUOLA INFANZIA":
        return None, "register_out_of_scope", "scuola dell'infanzia"
    if typ in HEAD_OFFICE_TYPES:
        return None, "register_not_a_school_site", f"{typ} head office"
    if typ in BOARDING_TYPES:
        return None, "register_not_a_school_site", f"{typ} (boarding institution)"
    if typ == "CENTRO TERRITORIALE":
        return None, "register_out_of_scope", "CPIA adult education"
    if char in OUT_CHARACTERISTICS:
        return None, "register_out_of_scope", f"{OUT_CHARACTERISTICS[char]}; {typ}"
    level = _level(typ)
    if level is None:
        return None, "register_out_of_scope", f"type not in scope: {typ}"
    if site != "SI":
        return None, "register_not_a_school_site", f"SEDESCOLASTICA={site}; {typ}"
    return level, "", ""


def _level(typ: str) -> str | None:
    if typ in PRIMARY_TYPES:
        return "primary"
    if typ.startswith(SECONDARY_PREFIXES):
        return "secondary"
    return None


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    con = duckdb.connect()
    cad = _cadastral_to_istat()
    bounds = set(_read_bounds(geometry=False)[0])
    rows = []
    for kind, url in (("statale", URL_STAT), ("paritaria", URL_PAR)):
        path = d / url.rsplit("/", 1)[1]
        cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_csv('{path}', all_varchar=true)").fetchall()]
        need = ["CODICESCUOLA", "DENOMINAZIONESCUOLA", "CODICECOMUNESCUOLA", "DESCRIZIONECOMUNE",
                "DESCRIZIONETIPOLOGIAGRADOISTRUZIONESCUOLA"] + (["DESCRIZIONECARATTERISTICASCUOLA", "SEDESCOLASTICA"]
                                                                if kind == "statale" else [])
        assert not [c for c in need if c not in cols], f"{src}: {kind} file lacks {[c for c in need if c not in cols]}"
        extra = ("trim(DESCRIZIONECARATTERISTICASCUOLA), trim(SEDESCOLASTICA)" if kind == "statale" else "'', 'SI'")
        for sid, name, cc, cname, typ, char, site in con.execute(f"""SELECT trim(CODICESCUOLA),
                nullif(trim(DENOMINAZIONESCUOLA), 'Non Disponibile'), trim(CODICECOMUNESCUOLA), trim(DESCRIZIONECOMUNE),
                trim(DESCRIZIONETIPOLOGIAGRADOISTRUZIONESCUOLA), {extra}
                FROM read_csv('{path}', all_varchar=true, header=true) ORDER BY 1""").fetchall():
            if kind == "statale":
                level, reason, detail = _classify_state(typ, char, site)
            elif typ == "SCUOLA INFANZIA NON STATALE":
                level, reason, detail = None, "register_out_of_scope", "scuola dell'infanzia (paritaria)"
            else:
                level = _level(typ)
                reason, detail = ("", "") if level else ("register_out_of_scope", f"type not in scope: {typ}")
            if level is None:
                log.add(src, sid, reason, detail)
                continue
            code = cad.get(cc)
            if code is None:
                log.add(src, sid, "register_unknown_cadastral_code", f"{cc} {cname}")
                continue
            if code not in bounds:
                log.add(src, sid, "register_municipality_not_in_boundaries_flag", f"{cc} -> {code} {cname}; kept")
            rows.append((src, sid, META["country_iso3"], code, name, level, kind, META["reference_year"]))

    xw = load_crosswalk(src)
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR,
        name VARCHAR, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR)""")
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(*r[:7], xw[r[6]]["mgmt_type"], r[7], xw[r[6]]["group"]) for r in rows])
    return write_type_only(con, "reg", META, log)


# --------------------------------------------------------------------------- comune of a point

def _read_bounds(geometry: bool = True):
    """(PRO_COM_T codes, geometries in UTM 32N or None) of the 1 January 2026 generalised comune boundaries."""
    path = f"/vsizip/{raw_dir(META) / 'Limiti01012026_g.zip'}/{BOUNDS_LAYER}"
    meta, _, geom, fields = pyogrio.raw.read(path, columns=["PRO_COM_T"], read_geometry=geometry)
    codes = fields[list(meta["fields"]).index("PRO_COM_T")].tolist()
    assert meta["crs"] == "EPSG:32632" and all(len(c) == 6 for c in codes), f"it_mim: unexpected boundaries {meta['crs']}"
    return codes, (shapely.from_wkb(geom) if geometry else None)


def utm32_to_lonlat(xy: np.ndarray) -> np.ndarray:
    """WGS84 / UTM zone 32N (EPSG:32632) eastings, northings (N x 2) -> longitude, latitude in degrees.

    Krüger series to fourth order in n (Karney 2011, J. Geodesy 85:475), sub-millimetre within 10 degrees of the
    central meridian (9 E)."""
    a, f, k0 = 6378137.0, 1 / 298.257223563, 0.9996
    n = f / (2 - f)
    big_a = a / (1 + n) * (1 + n ** 2 / 4 + n ** 4 / 64)
    beta = [n / 2 - 2 * n ** 2 / 3 + 37 * n ** 3 / 96 - n ** 4 / 360,
            n ** 2 / 48 + n ** 3 / 15 - 437 * n ** 4 / 1440,
            17 * n ** 3 / 480 - 37 * n ** 4 / 840,
            4397 * n ** 4 / 161280]
    delta = [2 * n - 2 * n ** 2 / 3 - 2 * n ** 3 + 116 * n ** 4 / 45,
             7 * n ** 2 / 3 - 8 * n ** 3 / 5 - 227 * n ** 4 / 45,
             56 * n ** 3 / 15 - 136 * n ** 4 / 35,
             4279 * n ** 4 / 630]
    xi = xy[:, 1] / (k0 * big_a)
    eta = (xy[:, 0] - 500000.0) / (k0 * big_a)
    xi1, eta1 = xi.copy(), eta.copy()
    for j, b in enumerate(beta, 1):
        xi1 -= b * np.sin(2 * j * xi) * np.cosh(2 * j * eta)
        eta1 -= b * np.cos(2 * j * xi) * np.sinh(2 * j * eta)
    chi = np.arcsin(np.sin(xi1) / np.cosh(eta1))
    lat = chi + sum(dl * np.sin(2 * j * chi) for j, dl in enumerate(delta, 1))
    lon = math.radians(9.0) + np.arctan2(np.sinh(eta1), np.cos(xi1))
    return np.column_stack([np.degrees(lon), np.degrees(lat)])


_TREE: tuple | None = None


def _tree():
    global _TREE
    if _TREE is None:
        codes, geoms = _read_bounds()
        geoms = shapely.transform(geoms, utm32_to_lonlat)
        _TREE = (np.array(codes, dtype=object), geoms, shapely.STRtree(geoms))
    return _TREE


def admin_codes(lat, lon) -> list:
    """ISTAT comune code (six digits, as text) of the comune polygon containing each point, else None.

    A point on a shared border takes the lowest code."""
    codes, _, tree = _tree()
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    out: list = [None] * len(lat)
    pts = shapely.points(lon, lat)
    pi, gi = tree.query(pts, predicate="intersects")
    for p, g in sorted(zip(pi.tolist(), codes[gi].tolist())):
        if out[p] is None:
            out[p] = g
    return out


# --------------------------------------------------------------------------- name normaliser

GENERIC = frozenset("""scuola scuole sc primaria primarie elementare elementari secondaria secondarie media medie
    di primo secondo grado statale statali paritaria paritarie istituto ist comprensivo superiore iis tecnico
    professionale liceo ic plesso il lo la i gli le del dello della dell dei degli delle e""".split())


def normalize(name) -> str:
    """Core of a school name: lower-case, no accents or punctuation, generic words and initials removed.

    Single letters (initials, elided articles) are dropped and the other tokens keep their order, so
    'Scuola Primaria Statale G. Pascoli' -> 'pascoli'. A spelled-out first name stays: 'GIOVANNI PASCOLI' ->
    'giovanni pascoli', which does not match 'pascoli'."""
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    toks = re.sub(r"[\W_]+", " ", s).split()
    return " ".join(t for t in toks if t not in GENERIC and not (len(t) == 1 and t.isalpha()))


def normalize_loose(name: str) -> str:
    """Looser key for a second matching pass: the last word of the normalised name (usually the surname of the
    school's namesake) plus its number if it has one, so 'Scuola Giovanni Pascoli' and 'G. PASCOLI' agree while
    'Roma 3' and 'Roma 4' stay apart. Words under four letters give no key.

    Tested on 2026-12-03: 5,436 unique matches against 1,847 with the full name; where the OpenStreetMap school
    already had a type tag, it agreed with the register for 673 of 675 (99.7%).
    """
    toks = normalize(name).split()
    nums = [t for t in toks if t.isdigit()]
    words = [t for t in toks if not t.isdigit()]
    if not words or len(words[-1]) < 4:
        return ""
    return words[-1] + ("|" + nums[-1] if nums else "")
