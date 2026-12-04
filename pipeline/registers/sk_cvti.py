"""Slovakia: CVTI SR official school directories (primary, secondary, vocational, special; type-only).

Downloads the six official un-CAPTCHAd CVTI SR school-level Excel (`.xls`) directories published by the Centre of
Scientific and Technical Information of the Slovak Republic (Ministry of Education):
- `zoznam_zakladne-skoly.xls` (primary/basic schools, as of 15.9.2026)
- `GYM_Z.xls` (gymnáziá and sports high schools)
- `SOS_Z.xls` (secondary vocational schools)
- `KON_Z.xls` (conservatories)
- `speczs_z.xls` (special primary schools; deduplicated by `eduid` across disability rows)
- `SPECSS_Z.xls` (special secondary schools)

The directories carry each school's `eduid`, `kodsko`, name (`nazov`), district code (`okres`, 79 districts),
school type (`druh`) and founder code (`zriadz`), but no coordinates, so this module is `kind = "type_only"`.
The binary BIFF8 `.xls` files are parsed with a minimal stdlib `struct` OLE2/BIFF8 reader (no extra dependencies).

District boundaries: geoBoundaries gbOpen SVK ADM2 (79 districts / okresy, ODbL 1.0). All 79 districts are mapped
explicitly to the 3-digit Slovak district codes (`101`–`811`).

Classification (`pipeline/crosswalks/sk_cvti.csv`, `zriadz` from CVTI `Ciselniky.xlsx`):
- `1` (RÚŠS state), `2` (municipality), `3` (region), `8` (other state body) -> `public`
- `5` (súkromník / private) -> `private_government_dependent`, group `private`
- `6` (cirkev / church) -> `private_government_dependent`, group `religious`
- `9` (zahraničný subjekt / foreign entity) -> `private_independent`, group `private`
"""
from __future__ import annotations

import json
import re
import struct
import unicodedata

import duckdb
import numpy as np
import shapely

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_type_only

SNAPSHOT = "2026-12-03"
URLS = {
    "zs": "https://www.cvtisr.sk/wp-content/uploads/2026/11/zoznam_zakladne-skoly.xls",
    "gym": "https://www.cvtisr.sk/wp-content/uploads/buxus/docs/JC/zoznamy/GYM_Z.xls",
    "sos": "https://www.cvtisr.sk/wp-content/uploads/buxus/docs/JC/zoznamy/SOS_Z.xls",
    "kon": "https://www.cvtisr.sk/wp-content/uploads/buxus/docs/JC/zoznamy/KON_Z.xls",
    "speczs": "https://www.cvtisr.sk/wp-content/uploads/buxus/docs/JC/zoznamy/speczs_z.xls",
    "specss": "https://www.cvtisr.sk/wp-content/uploads/buxus/docs/JC/zoznamy/SPECSS_Z.xls",
    "bounds": ("https://www.geoboundaries.org/data/snapshots/"
               "1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc/"
               "gbOpen/SVK/ADM2/geoBoundaries-SVK-ADM2.geojson"),
}
FILES = {
    "zs": f"cvti_zs_{SNAPSHOT}.xls",
    "gym": f"cvti_gym_{SNAPSHOT}.xls",
    "sos": f"cvti_sos_{SNAPSHOT}.xls",
    "kon": f"cvti_kon_{SNAPSHOT}.xls",
    "speczs": f"cvti_speczs_{SNAPSHOT}.xls",
    "specss": f"cvti_specss_{SNAPSHOT}.xls",
    "bounds": "geoBoundaries-SVK-ADM2.geojson",
}

META = {
    "source": "sk_cvti",
    "kind": "type_only",
    "country_iso3": "SVK",
    "name": "CVTI SR Official School Directories (ZŠ, GYM, SOŠ, KON, Special; type-only)",
    "publisher": "Centrum vedecko-technických informácií SR (MŠVVaM SR); boundaries: geoBoundaries (ODbL 1.0)",
    "url": "https://www.cvtisr.sk/informacie-o-skolstve/registre/zoznamy-skol-a-skolskych-zariadeni/",
    "download_urls": list(URLS.values()),
    "licence": "Not stated (official ministry open directories); boundaries: ODbL 1.0",
    "licence_url": None,
    "reference_year": 2026,
    "notes": ("Type-only register of all active primary, secondary, vocational, conservatory and special schools "
              "in Slovakia from CVTI SR (un-CAPTCHAd official Excel directories, bypassing the CAPTCHA on the RIS "
              "search portal), joined to geoBoundaries SVK ADM2 (79 districts / okresy). Private (súkromné) and "
              "church (cirkevné) schools receive per-pupil state normative funding and are coded "
              "private_government_dependent (group private and religious respectively)."),
}

# Exact mapping of all 79 geoBoundaries SVK-ADM2 shapeName strings (including ASCII encoding quirks) -> CVTI okres code.
GB_TO_OKRES = {
    "District of Bratislava I": "101", "District of Bratislava II": "102", "District of Bratislava III": "103",
    "District of Bratislava IV": "104", "District of Bratislava V": "105", "District of Malacky": "106",
    "District of Pezinok": "107", "District of Senec": "108",
    "District of Dunajskn Streda": "201", "District of Galanta": "202", "District of Hlohovec": "203",
    "District of Piertany": "204", "District of Senica": "205", "District of Skalica": "206",
    "District of Trnava": "207",
    "District of Bonovce nad Bebra*": "301", "District of Ilava": "302", "District of Myjava": "303",
    "District of Nova Mesto nad Va*": "304", "District of Partizonske": "305", "District of Povacskn Bystrica": "306",
    "District of Prievidza": "307", "District of Prchov": "308", "District of Trencon": "309",
    "District of Komprno": "401", "District of Levice": "402", "District of Nitra": "403",
    "District of Nova Zkmky": "404", "District of Gala": "405", "District of Topolcany": "406",
    "District of Zlatc Moravce": "407",
    "District of Bytca": "501", "District of Cadca": "502", "District of Dolne Kub": "503",
    "District of Kysucki Novi Mesto": "504", "District of Liptovsk": "505", "District of Martin": "506",
    "District of Numestovo": "507", "District of Ruromberok": "508", "District of Turcianske Teplice": "509",
    "District of Tvrdo": "510", "District of Pilina": "511",
    "District of Bansks Bystrica": "601", "District of Banskk vtiavnica": "602", "District of Brezno": "603",
    "District of Detva": "604", "District of Krupina": "605", "District of Lucenec": "606",
    "District of Poltcr": "607", "District of Revnca": "608", "District of Rimavsk": "609",
    "District of Velka Krta": "610", "District of Zvolen": "611", "District of Tarnovica": "612",
    "District of Giar nad Hronom": "613",
    "District of Bardejov": "701", "District of Humennn": "702", "District of Kermarok": "703",
    "District of Levoca": "704", "District of Medzilaborce": "705", "District of Poprad": "706",
    "District of Predov": "707", "District of Sabinov": "708", "District of Snina": "709",
    "District of Stark Lubovna": "710", "District of Stropkov": "711", "District of Svidnsk": "712",
    "District of Vranov nad Toplou": "713",
    "District of Gelnica": "801", "District of Kolice I": "802", "District of Kolice II": "803",
    "District of Kolice III": "804", "District of Kolice IV": "805", "District of Kovice - okolie": "806",
    "District of Michalovce": "807", "District of Ronnava": "808", "District of Sobrance": "809",
    "District of Spieskn Novo Ves": "810", "District of Trebi ov": "811",
}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for k, url in URLS.items():
        common.fetch(url, d / FILES[k], refresh=refresh, note=f"CVTI SR Slovakia {k} ({SNAPSHOT})")


def _read_xls_rows(data: bytes) -> list[list[str]]:
    """Minimal stdlib OLE2 + BIFF8 first-worksheet cell reader (no external xlrd dependency)."""
    assert data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "sk_cvti: expected OLE2 BIFF8 .xls"
    sec_size = 1 << struct.unpack_from("<H", data, 30)[0]
    dir_start = struct.unpack_from("<i", data, 48)[0]
    difat_start = struct.unpack_from("<i", data, 68)[0]
    difat = list(struct.unpack_from("<109i", data, 76))
    sec = difat_start
    while sec >= 0:
        off = (sec + 1) * sec_size
        vals = struct.unpack_from(f"<{sec_size // 4}i", data, off)
        difat.extend(vals[:-1])
        sec = vals[-1]
    fat = []
    for s in difat:
        if s >= 0:
            fat.extend(struct.unpack_from(f"<{sec_size // 4}i", data, (s + 1) * sec_size))

    def read_chain(start: int) -> bytes:
        out, s, seen = bytearray(), start, set()
        while s >= 0 and s not in seen:
            seen.add(s)
            out.extend(data[(s + 1) * sec_size : (s + 2) * sec_size])
            s = fat[s] if s < len(fat) else -2
        return bytes(out)

    dir_bytes = read_chain(dir_start)
    wb_bytes = None
    for i in range(0, len(dir_bytes), 128):
        entry = dir_bytes[i : i + 128]
        if len(entry) < 128:
            break
        nlen = struct.unpack_from("<H", entry, 64)[0]
        if nlen >= 2 and entry[: nlen - 2].decode("utf-16-le", errors="ignore").lower() in ("workbook", "book"):
            st = struct.unpack_from("<i", entry, 116)[0]
            sz = struct.unpack_from("<I", entry, 120)[0]
            wb_bytes = read_chain(st)[:sz]
            break
    assert wb_bytes is not None, "sk_cvti: missing Workbook stream"

    pos, recs = 0, []
    while pos + 4 <= len(wb_bytes):
        rt, rl = struct.unpack_from("<HH", wb_bytes, pos)
        pos += 4
        payload = wb_bytes[pos : pos + rl]
        pos += rl
        if rt == 0x003C and recs:
            recs[-1][1].append(payload)
        else:
            recs.append((rt, [payload]))

    sst = []
    for rt, chunks in recs:
        if rt == 0x00FC:
            ci, cp = 0, 8
            cur = chunks[0]
            n_uniq = struct.unpack_from("<I", cur, 4)[0]

            def need(n: int) -> None:
                nonlocal ci, cp, cur
                if cp + n > len(cur):
                    ci += 1
                    cur = chunks[ci]
                    cp = 0

            for _ in range(n_uniq):
                need(3)
                cch = struct.unpack_from("<H", cur, cp)[0]
                cp += 2
                flags = cur[cp]
                cp += 1
                is_uni, has_ext, has_rt = bool(flags & 1), bool(flags & 4), bool(flags & 8)
                rt_cnt = 0
                if has_rt:
                    need(2)
                    rt_cnt = struct.unpack_from("<H", cur, cp)[0]
                    cp += 2
                ext_sz = 0
                if has_ext:
                    need(4)
                    ext_sz = struct.unpack_from("<I", cur, cp)[0]
                    cp += 4
                chars, rem = [], cch
                while rem > 0:
                    if cp >= len(cur):
                        ci += 1
                        cur = chunks[ci]
                        is_uni = bool(cur[0] & 1)
                        cp = 1
                    bpc = 2 if is_uni else 1
                    take = min(rem, (len(cur) - cp) // bpc)
                    chars.append(cur[cp : cp + take * bpc].decode("utf-16-le" if is_uni else "latin1"))
                    cp += take * bpc
                    rem -= take
                skip = rt_cnt * 4 + ext_sz
                while skip > 0:
                    if cp >= len(cur):
                        ci += 1
                        cur = chunks[ci]
                        cp = 0
                    take = min(skip, len(cur) - cp)
                    cp += take
                    skip -= take
                sst.append("".join(chars))
            break

    cells: dict[tuple[int, int], str] = {}
    in_sheet, bof_cnt = False, 0
    for rt, chunks in recs:
        p = b"".join(chunks)
        if rt == 0x0809:
            bof_cnt += 1
            if bof_cnt == 2:
                in_sheet = True
            elif bof_cnt > 2:
                break
        elif rt == 0x000A and in_sheet:
            break
        elif not in_sheet:
            continue
        elif rt == 0x00FD:
            r, c, _, idx = struct.unpack_from("<HHHI", p, 0)
            cells[(r, c)] = sst[idx] if idx < len(sst) else ""
        elif rt == 0x0203:
            r, c, _, val = struct.unpack_from("<HHHd", p, 0)
            cells[(r, c)] = str(int(val)) if val == int(val) else str(val)
        elif rt == 0x027E:
            r, c, _, rk = struct.unpack_from("<HHHI", p, 0)
            val = (rk >> 2) if (rk & 2) else struct.unpack("<d", struct.pack("<II", 0, rk & 0xFFFFFFFC))[0]
            if rk & 1:
                val /= 100.0
            cells[(r, c)] = str(int(val)) if val == int(val) else str(val)
        elif rt == 0x00BD:
            r, c1 = struct.unpack_from("<HH", p, 0)
            c2 = struct.unpack_from("<H", p, len(p) - 2)[0]
            off = 4
            for c in range(c1, c2 + 1):
                _, rk = struct.unpack_from("<HI", p, off)
                off += 6
                val = (rk >> 2) if (rk & 2) else struct.unpack("<d", struct.pack("<II", 0, rk & 0xFFFFFFFC))[0]
                if rk & 1:
                    val /= 100.0
                cells[(r, c)] = str(int(val)) if val == int(val) else str(val)
        elif rt == 0x0204:
            r, c, _, cch = struct.unpack_from("<HHHH", p, 0)
            cells[(r, c)] = p[8 : 8 + cch].decode("cp1250", errors="replace")
    mr = max(r for r, _ in cells) + 1
    mc = max(c for _, c in cells) + 1
    return [[cells.get((r, c), "") for c in range(mc)] for r in range(mr)]


def _load_bounds():
    d = raw_dir(META)
    gj = json.loads((d / FILES["bounds"]).read_text(encoding="utf-8"))
    codes, geoms = [], []
    for f in gj["features"]:
        sn = f["properties"]["shapeName"]
        assert sn in GB_TO_OKRES, f"sk_cvti: unmapped boundary {sn!r}"
        codes.append(GB_TO_OKRES[sn])
        geoms.append(shapely.geometry.shape(f["geometry"]))
    assert len(set(codes)) == 79
    return codes, geoms


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)
    bound_codes = set(_load_bounds()[0])

    by_id: dict[str, dict] = {}
    for key, lvl in (("zs", "primary"), ("gym", "secondary"), ("sos", "secondary"),
                     ("kon", "secondary"), ("speczs", "primary"), ("specss", "secondary")):
        rows = _read_xls_rows((d / FILES[key]).read_bytes())
        hi = next(i for i, rw in enumerate(rows[:5]) if any("okres" in c.lower() for c in rw))
        hdr = [c.strip().lower() for c in rows[hi]]
        i_edu = hdr.index("eduid")
        i_kod = hdr.index("kodsko")
        i_okr = hdr.index("okres")
        i_zr = hdr.index("zriadz")
        i_naz = hdr.index("nazov")
        for rw in rows[hi + 1 :]:
            sid = (rw[i_edu] or rw[i_kod] or "").strip()
            name = (rw[i_naz] or "").strip()
            okres = (rw[i_okr] or "").strip()
            zr = (rw[i_zr] or "").strip()
            if not sid or not name:
                continue
            if okres not in bound_codes:
                log.add(src, sid, "register_unknown_district", f"okres={okres}; {name}")
                continue
            if sid in by_id:
                if by_id[sid]["level"] != lvl:
                    by_id[sid]["level"] = "multiple"
                log.add(src, sid, "register_collapsed_to_site", f"duplicate eduid across rows/files ({key}; {name})")
            else:
                by_id[sid] = {"sid": sid, "admin_code": okres, "name": name, "level": lvl, "mgmt_raw": zr}

    xw = load_crosswalk(src)
    unmapped: dict[str, int] = {}
    out_rows = []
    for sid in sorted(by_id):
        rec = by_id[sid]
        mv = rec["mgmt_raw"]
        if mv not in xw:
            unmapped[mv or "(missing)"] = unmapped.get(mv or "(missing)", 0) + 1
            mt, grp = "unknown", "unknown"
        else:
            mt, grp = xw[mv]["mgmt_type"], xw[mv]["group"]
        out_rows.append((src, sid, META["country_iso3"], rec["admin_code"], rec["name"], rec["level"],
                         mv, mt, META["reference_year"], grp))
    for val, n in sorted(unmapped.items()):
        log.add(src, val, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")

    con = duckdb.connect()
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, admin_code VARCHAR,
        name VARCHAR, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, "group" VARCHAR)""")
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", out_rows)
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


GENERIC = frozenset("""zs z s zakladna skola stredna odborna gymnazium spojena specialna cirkevna sukromna
    statna s materskou skolou vyucovacim jazykom madarskym slovenskym ako organizacna zlozka konzervatorium
    hotelova obchodna akademia priemyselna technicka pedagogicka zdravotnicka sportova prakticka a v u na pre""".split())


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
