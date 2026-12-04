"""Turkey: Denizli Metropolitan Municipality's Kent Rehberi MEB school layers."""
from __future__ import annotations

import json
import time

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points
from registers.tr_konya import _fold

BASE = "https://cbsportal.denizli.bel.tr/server/rest/services/cesitliyayinlar/onemlinokta/MapServer"
QUERY = "query?where=1%3D1&outFields=*&returnGeometry=true&outSR=4326&f=json"
LAYERS = (
    ("resmi", 21, "MEB_Resmi", "denizli-meb-resmi-2026-12.json"),
    ("ozel", 23, "MEB_Ozel", "denizli-meb-ozel-2026-12.json"),
)
BBOX = (28.60, 30.05, 36.85, 38.50)

META = {
    "source": "tr_denizli",
    "country_iso3": "TUR",
    "name": "Kent Rehberi — MEB Resmi ve Özel Kurumlar (Denizli)",
    "publisher": "Denizli Büyükşehir Belediyesi",
    "url": "https://kentrehberi.denizli.bel.tr/",
    "download_urls": [f"{BASE}/{layer_id}/{QUERY}" for _, layer_id, _, _ in LAYERS],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "schools in Denizli province",
    "notes": (
        "Undocumented endpoint: https://cbsportal.denizli.bel.tr/server/rest/services/cesitliyayinlar/"
        "onemlinokta/MapServer/{21,23}/query (public ArcGIS MapServer behind Kent Rehberi, no login or key; "
        "2 requests spaced 2 s apart, cached). Publishes separate official public (MEB_Resmi_Kurumlar) and "
        "private (MEB_Ozel_Kurumlar) layers with MERNİS building codes and WGS84 coordinates (updated July 2026). "
        "Pre-primary units, courses, driving schools, dormitories, rehabilitation centres, BİLSEM, Halk Eğitimi "
        "and ministry offices are dropped; multi-level schools sharing a MERNİS building code are collapsed to one site."
    ),
}

# MEB KURUM_TUR_KODU -> school level for in-scope primary/secondary/special-education schools.
RESMI_LEVEL_BY_CODE = {
    "225": "primary",    # İlkokul
    "229": "primary",    # İlkokul (İşitme Engelliler)
    "230": "primary",    # İlkokul (Görme Engelliler)
    "232": "primary",    # İlkokul (Hafif Düzeyde Zihinsel Engelliler)
    "233": "primary",    # Özel Eğitim Uygulama Okulu (I. Kademe)
    "226": "secondary",  # Ortaokul
    "227": "secondary",  # İmam Hatip Ortaokulu
    "241": "secondary",  # Yatılı Bölge Ortaokulu
    "243": "secondary",  # Ortaokul (İşitme Engelliler)
    "244": "secondary",  # Ortaokul (Görme Engelliler)
    "246": "secondary",  # Ortaokul (Hafif Düzeyde Zihinsel Engelliler)
    "1010": "secondary", # Müzik Ortaokulu
    "234": "secondary",  # Özel Eğitim Uygulama Okulu (II. Kademe)
    "240": "secondary",  # Özel Eğitim Uygulama Okulu (III. Kademe)
    "39": "secondary",   # Anadolu Lisesi
    "40": "secondary",   # Fen Lisesi
    "66": "secondary",   # İmam Hatip Lisesi
    "67": "secondary",   # Anadolu İmam Hatip Lisesi
    "70": "secondary",   # Mesleki Eğitim Merkezi (formal vocational secondary under Law 3308)
    "89": "secondary",   # Spor Lisesi
    "133": "secondary",  # Özel Eğitim Meslek Lisesi (İşitme Engelliler)
    "164": "secondary",  # Sosyal Bilimler Lisesi
    "238": "secondary",  # Özel Eğitim Meslek Okulu (Zihinsel Engelliler)
    "308": "secondary",  # Anadolu Meslek Programı (MTAL)
    "311": "secondary",  # Çok Programlı Anadolu Lisesi
    "702": "secondary",  # Güzel Sanatlar Lisesi
}

OZEL_LEVEL_BY_CODE = {
    "563": "primary",    # Özel Türk İlkokulu
    "564": "secondary",  # Özel Türk Ortaokulu
    "529": "secondary",  # Özel Anadolu Lisesi
    "530": "secondary",  # Özel Fen Lisesi
    "611": "secondary",  # Özel Mesleki ve Teknik Anadolu Lisesi
    "624": "secondary",  # Özel Mesleki Eğitim Merkezi
}

LEVEL_RANK = {"primary": 0, "secondary": 1, "unknown": 2}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for i, (tag, layer_id, _, filename) in enumerate(LAYERS):
        dest = d / filename
        need_fetch = refresh or not dest.exists()
        if i > 0 and need_fetch:
            time.sleep(2)
        common.fetch(
            f"{BASE}/{layer_id}/{QUERY}",
            dest,
            refresh=refresh,
            tries=2,
            timeout=60,
            note=f"Denizli Kent Rehberi ArcGIS layer {layer_id} ({tag}), December 2026 snapshot",
        )


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    lon_min, lon_max, lat_min, lat_max = BBOX

    # Group kept service rows by (layer_tag, site_key) to collapse multi-level schools at the same building.
    sites: dict[tuple[str, str], list[dict]] = {}

    for tag, _, raw_mgmt, filename in LAYERS:
        payload = json.loads((raw_dir(META) / filename).read_bytes())
        if payload.get("exceededTransferLimit"):
            raise ValueError(f"{source}: {filename} exceeded ArcGIS transfer limit; pagination required")
        features = payload.get("features", [])
        features.sort(key=lambda f: int(f["attributes"]["OBJECTID"]))
        code_map = RESMI_LEVEL_BY_CODE if tag == "resmi" else OZEL_LEVEL_BY_CODE
        mernis_field = "MERNIS_KODU" if tag == "resmi" else "MERNIS_ADRES_KODU"

        for feat in features:
            attrs = feat["attributes"]
            oid = int(attrs["OBJECTID"])
            sid = f"{tag}:{oid}"
            name = " ".join((attrs.get("KURUM_ADI") or "").split())
            kodu = str(attrs.get("KURUM_TUR_KODU") or "").strip()
            tur_adi = " ".join((attrs.get("KURUM_TUR_ADI") or "").split())

            level = code_map.get(kodu)
            if level is None:
                log.add(source, sid, "register_out_of_scope", f"{kodu} {tur_adi}: {name}")
                continue

            il_adi = _fold((attrs.get("IL_ADI") or "").strip())
            if il_adi and il_adi != "denizli":
                log.add(source, sid, "register_coordinates_outside_country", f"Outside Denizli (IL_ADI={attrs.get('IL_ADI')})")
                continue

            geom = feat.get("geometry") or {}
            lon, lat = geom.get("x"), geom.get("y")
            if lat is None or lon is None or (lat == 0 and lon == 0):
                log.add(source, sid, "register_invalid_or_missing_coordinates", name)
                continue
            if not (lon_min <= lon <= lon_max and lat_min <= lat <= lat_max):
                log.add(source, sid, "register_coordinates_outside_country", f"Outside Denizli: {lat},{lon}")
                continue

            mernis = (attrs.get(mernis_field) or "").strip()
            site_key = f"mernis:{mernis}" if mernis else f"oid:{oid}"
            sites.setdefault((tag, site_key), []).append({
                "oid": oid,
                "sid": sid,
                "site_id": f"{tag}:{site_key}",
                "name": name,
                "level": level,
                "lat": float(lat),
                "lon": float(lon),
                "raw_mgmt": raw_mgmt,
            })

    rows = []
    for key in sorted(sites):
        members = sorted(sites[key], key=lambda r: (LEVEL_RANK.get(r["level"], 9), r["oid"]))
        rep = members[0]
        for extra in members[1:]:
            log.add(source, extra["sid"], "register_collapsed_to_site", rep["site_id"])
        levels = {m["level"] for m in members if m["level"] != "unknown"}
        if len(levels) > 1:
            level = "multiple"
        elif len(levels) == 1:
            level = next(iter(levels))
        else:
            level = "unknown"
        cat = crosswalk[rep["raw_mgmt"]]
        rows.append((
            source,
            rep["site_id"],
            META["country_iso3"],
            rep["lat"],
            rep["lon"],
            level,
            rep["raw_mgmt"],
            cat["mgmt_type"],
            META["reference_year"],
            rep["name"],
            cat["group"],
        ))

    with duckdb.connect() as con:
        con.execute("""
            CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
                level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)
        """)
        con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return write_points(con, "reg", META, log)
