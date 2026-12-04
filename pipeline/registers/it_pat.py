"""Italy: Istituzioni scolastiche del Trentino, the school register of the Provincia autonoma di Trento (type-only).

The national MIM registers (it_mim) leave out Trento, Bolzano and Valle d'Aosta, which run their own school systems.
Trento publishes its register as one XML file (CC0): each school institution with its management type (tipologia
gestione) and legal position (posizione giuridica), and under it each teaching unit (unità didattica) with its school
order, type and site, whose comune is given by name. There are no coordinates, so the register gives a type to
OpenStreetMap schools in the same comune whose names match uniquely (03b_registers.py). Bolzano and Valle d'Aosta
publish no open school list (checked 2026-12-03), so META coverage names Trento only.

Scope. Institutions and units with an end date (dataFine) are closed and dropped. Units of the infant-school order
(scuola dell'infanzia) and adult-education units (EDUCAZIONE LIBERA PER ADULTI, PRIMO CICLO - EDUCAZIONE ADULTI) are
dropped. Kept: primaria -> primary; secondaria di primo and secondo grado and provincial vocational training
(formazione professionale, the three- and four-year IeFP courses for 14-18 year olds) -> secondary.

Public or private (pipeline/crosswalks/it_pat.csv, value '<tipologia gestione>|<posizione giuridica>'): schools 'a
carattere statale' and provincial schools are public; paritarie are private_unspecified, as in it_mim.

Comune. The register's comune names are matched (accents and punctuation folded) to ISTAT's list of comuni of the
province of Trento (code 022). Many Trentino comuni merged between 2015 and 2020 and the register still names the old
ones; those are mapped to their successor with ISTAT's list of suppressed comuni (Elenco comuni soppressi, following
chains of mergers; splits 'per scorporo' are ignored). Ladin and Mòcheno comuni with a second name after ' - ' are matched on the
Italian part. Names found in neither list are logged and dropped. admin_codes() uses ISTAT's
1 January 2026 generalised boundaries, converted from UTM 32N with it_mim's Krüger series, restricted to the province
so that only OpenStreetMap schools in Trentino are typed. Names are normalised as in it_mim.
"""
from __future__ import annotations

import csv
import io
import re
import unicodedata
import zipfile
import xml.etree.ElementTree as ET

import duckdb
import numpy as np
import openpyxl
import pyogrio
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only
from registers.it_mim import BOUNDS_LAYER, URL_BOUNDS, URL_COMUNI, normalize, normalize_loose, utm32_to_lonlat  # noqa: F401

URL = ("https://dati.trentino.it/dataset/18034fef-88e5-4d4d-906d-5fdc381303cc/resource/"
       "1a04a591-14d7-49c9-a011-d54bc427fa0f/download/exportesco10092014.xml")
XML = "istituzioni_scolastiche_trentino_2026.xml"
PROVINCE = "022"
URL_SOPPRESSI = "https://www.istat.it/storage/codici-unita-amministrative/Elenco-comuni-soppressi.zip"
SOPPRESSI_MEMBER = "Elenco comuni soppressi/Elenco comuni soppressi.csv"

META = {
    "source": "it_pat",
    "kind": "type_only",
    "country_iso3": "ITA",
    "name": "Istituzioni scolastiche del Trentino (school register of the Provincia autonoma di Trento)",
    "publisher": "Provincia autonoma di Trento (Sistema Anagrafe Enti, SAE); comuni and boundaries: ISTAT",
    "url": "https://dati.trentino.it/dataset/istituzioni-scolastiche-trentino",
    "download_urls": [URL, URL_COMUNI, URL_SOPPRESSI, URL_BOUNDS],
    "licence": "CC0 1.0 (register); ISTAT comune list and boundaries: CC BY 4.0",
    "licence_url": "https://creativecommons.org/publicdomain/zero/1.0/",
    "reference_year": 2026,
    "coverage": "Provincia autonoma di Trento",
    "notes": ("Open primary, lower- and upper-secondary and provincial vocational school units of Trentino (file "
              "refreshed November 2026 under its 2014 file name), without coordinates: they give a type to "
              "OpenStreetMap schools whose comune and name match uniquely. Bolzano and Valle d'Aosta publish no open "
              "school list. Paritarie are private_unspecified, as in it_mim."),
}

ADULT_TYPES = {"EDUCAZIONE LIBERA PER ADULTI", "PRIMO CICLO - EDUCAZIONE ADULTI"}
LEVEL = {"Primaria": "primary", "Secondaria di primo grado": "secondary", "Secondaria di secondo grado": "secondary",
         "Formazione professionale": "secondary"}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(URL, d / XML, refresh=refresh, note="Provincia autonoma di Trento, Istituzioni scolastiche (XML)")
    common.fetch(URL_COMUNI, d / "Elenco-comuni-italiani.xlsx", refresh=refresh,
                 note="ISTAT Elenco comuni italiani (names -> ISTAT comune codes)")
    common.fetch(URL_SOPPRESSI, d / "Elenco-comuni-soppressi.zip", refresh=refresh,
                 note="ISTAT Elenco comuni soppressi (merged comuni and their successors)")
    common.fetch(URL_BOUNDS, d / "Limiti01012026_g.zip", refresh=refresh,
                 note="ISTAT generalised administrative boundaries at 1 January 2026, WGS84 / UTM 32N")


def _fold(s: str) -> str:
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[\W_]+", " ", s).split())


def _comuni() -> dict[str, str]:
    """Folded Italian name -> six-digit ISTAT code, for the comuni of the province of Trento."""
    ws = openpyxl.load_workbook(raw_dir(META) / "Elenco-comuni-italiani.xlsx", read_only=True).worksheets[0]
    rows = ws.iter_rows(values_only=True)
    head = [str(h or "").strip().lower() for h in next(rows)]
    ic = head.index("codice comune formato alfanumerico")
    nc = next(i for i, h in enumerate(head) if h.startswith("denominazione in italiano"))
    out = {}
    for r in rows:
        code = str(r[ic] or "").strip()
        if code.startswith(PROVINCE):
            out[_fold(str(r[nc]))] = code
    assert 150 < len(out) < 220, f"it_pat: unexpected number of Trento comuni ({len(out)})"
    current = set(out.values())
    with zipfile.ZipFile(raw_dir(META) / "Elenco-comuni-soppressi.zip") as z:
        text = z.read(SOPPRESSI_MEMBER).decode("latin-1")
    succ, names = {}, {}
    for r in csv.DictReader(io.StringIO(text), delimiter=";"):
        code, new = r["Codice Comune"].strip(), r["Codice del Comune associato alla variazione"].strip()
        if code.startswith(PROVINCE) and not r["Comune soppresso per scorporo"].strip() and new:
            succ[code] = new
            names[_fold(r["Denominazione Comune"])] = code
    for name, code in sorted(names.items()):
        seen = set()
        while code not in current and code in succ and code not in seen:
            seen.add(code)
            code = succ[code]
        if code in current and name not in out:
            out[name] = code
    return out


def build(log: DropLog) -> dict:
    src = META["source"]
    comuni = _comuni()
    root = ET.parse(raw_dir(META) / XML).getroot()
    rows = []
    for ist in root.findall("istituzione-scolastica"):
        iid = ist.get("codiceOrigine")
        tg, pg = ist.find("tipologia-gestione"), ist.find("posizione-giuridica")
        raw = f"{tg.get('descrizione') if tg is not None else ''}|{pg.get('descrizione') if pg is not None else ''}"
        for u in ist.iter("unita-didattica"):
            sid = f"{iid}:{u.get('codiceOrigine')}"
            order = (u.find("ordine-scuola").get("descrizione") if u.find("ordine-scuola") is not None else "")
            typ = (u.find("tipo-scuola-riferimento").get("descrizione") or "").strip()
            if ist.get("dataFine") or u.get("dataFine"):
                log.add(src, sid, "register_inactive", f"dataFine {u.get('dataFine') or ist.get('dataFine')}")
                continue
            if order not in LEVEL:
                log.add(src, sid, "register_out_of_scope", f"ordine {order}")
                continue
            if typ in ADULT_TYPES:
                log.add(src, sid, "register_out_of_scope", f"adult education: {typ}")
                continue
            sede = u.find("sede")
            cname = sede.find("comune").get("descrizione") if sede is not None and sede.find("comune") is not None else ""
            # Ladin and German comuni carry a second name after ' - ' (CANAZEI - CIANACEI)
            code = comuni.get(_fold(cname)) or comuni.get(_fold(cname.split(' - ')[0]))
            if code is None:
                log.add(src, sid, "register_unknown_comune", f"{cname!r} is neither a 2026 comune of the province nor a merged one")
                continue
            rows.append((src, sid, META["country_iso3"], code, (u.get("denominazione") or "").strip(), LEVEL[order],
                         raw, META["reference_year"]))

    xw = load_crosswalk(src)
    unk = {"mgmt_type": "unknown", "group": "unknown"}
    for value in sorted({r[6] for r in rows} - set(xw)):
        log.add(src, value, "register_unmapped_management_value_flag", f"{sum(r[6] == value for r in rows)} units")
    con = duckdb.connect()
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR,
        name VARCHAR, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR)""")
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [(*r[:7], xw.get(r[6], unk)["mgmt_type"], r[7], xw.get(r[6], unk)["group"]) for r in rows])
    stats = write_type_only(con, "reg", META, log)
    stats["by_level"] = dict(con.execute("SELECT level, count(*) FROM _ok GROUP BY 1 ORDER BY 2 DESC").fetchall())
    con.close()
    return stats


# --------------------------------------------------------------------------- comune of a point

_TREE: tuple | None = None


def _tree():
    global _TREE
    if _TREE is None:
        path = f"/vsizip/{raw_dir(META) / 'Limiti01012026_g.zip'}/{BOUNDS_LAYER}"
        meta, _, geom, fields = pyogrio.raw.read(path, columns=["PRO_COM_T"])
        assert meta["crs"] == "EPSG:32632", f"it_pat: unexpected boundaries {meta['crs']}"
        codes = np.array(fields[list(meta["fields"]).index("PRO_COM_T")].tolist(), dtype=object)
        keep = np.array([c.startswith(PROVINCE) for c in codes])
        geoms = shapely.transform(shapely.from_wkb(geom[keep]), utm32_to_lonlat)
        _TREE = (codes[keep], geoms, shapely.STRtree(geoms))
    return _TREE


def admin_codes(lat, lon) -> list:
    """ISTAT code of the Trentino comune containing each point, else None (lowest code on a border)."""
    codes, _, tree = _tree()
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    out: list = [None] * len(lat)
    pi, gi = tree.query(shapely.points(lon, lat), predicate="intersects")
    for p, g in sorted(zip(pi.tolist(), codes[gi].tolist())):
        if out[p] is None:
            out[p] = g
    return out
