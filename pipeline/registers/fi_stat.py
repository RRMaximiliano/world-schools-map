"""Finland: Statistics Finland Educational Institutions WFS (2025) joined with Vipunen OPH provider data.

Downloads:
  - Statistics Finland open WFS `oppilaitokset:oppilaitokset` (CC BY 4.0, reference year 2025): 2,501 comprehensive
    schools (Peruskoulut, oltyp=11), special schools (12), general upper-secondary schools (Lukiot, 15) and combined
    schools (19) with coordinates in ETRS-TM35FIN (EPSG:3067, UTM zone 35N on GRS80), converted to WGS84 via the
    fourth-order Krüger series.
  - OPH/OKM Vipunen open API `perusopetus_oppilaat_lukuvuosi_oppilaitos` (CC BY 4.0, 3 pages): maps each
    comprehensive/special/combined school code (`kooditOppilaitos` = WFS `tunn`) to its official education provider
    (`opetuksenJarjestaja`), covering 2,135 of 2,167 basic-education schools (98.5%).

Management. Providers are grouped into four explicit categories before the crosswalk: municipal authorities
(`municipality` -> `public`), state and public university training schools (`state_or_university` -> `public`),
Christian/Adventist private providers (`private_religious` -> `private_government_dependent`, group `religious`),
and secular private associations/foundations/companies (`private_association_or_foundation` ->
`private_government_dependent`, group `private`). The 329 upper-secondary Lukiot and 37 unlinked schools absent from
Vipunen's basic-education endpoint stay `(no provider in Vipunen)` (`unknown`).
"""
from __future__ import annotations

import json
import math
import re

import duckdb

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

URL_WFS = ("https://geo.stat.fi/geoserver/oppilaitokset/wfs?service=WFS&version=2.0.0&request=GetFeature"
           "&typeNames=oppilaitokset:oppilaitokset&outputFormat=application/json")
VIPUNEN_BASE = "https://api.vipunen.fi/api/resources/perusopetus_oppilaat_lukuvuosi_oppilaitos/data?limit=5000&offset="
VIPUNEN_OFFSETS = (0, 5000, 10000)

META = {
    "source": "fi_stat",
    "country_iso3": "FIN",
    "name": "Educational Institutions 2025 (Statistics Finland WFS) + Vipunen Basic-Education Providers",
    "publisher": "Statistics Finland (Tilastokeskus); Finnish National Agency for Education (OPH / Vipunen)",
    "url": "https://geo.stat.fi/geoserver/oppilaitokset/wfs",
    "download_urls": [URL_WFS, *(f"{VIPUNEN_BASE}{o}" for o in VIPUNEN_OFFSETS)],
    "licence": "CC BY 4.0 (Statistics Finland and OPH Vipunen)",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "reference_year": 2025,
    "notes": ("Comprehensive, special, upper-secondary (lukio) and combined schools from Statistics Finland's "
              "2025 WFS (ETRS-TM35FIN EPSG:3067 converted to WGS84), joined to Vipunen's basic-education provider "
              "API. Schools without a provider record remain management unknown. Åland has a separate map code "
              "and its WFS points are handled by ax_stat."),
}

BBOX = (19.0, 32.0, 59.4, 70.2)   # Finland (lon_min, lon_max, lat_min, lat_max)
ALAND_BBOX = (19.3, 21.25, 59.7, 60.55)  # Excludes the nearest mainland Finland school at Utö (21.37 E).
LEVEL_BY_OLTYP = {"11": "multiple", "12": "unknown", "15": "secondary", "19": "multiple"}

# Explicit set of state schools and public-university teacher-training schools in Vipunen.
STATE_OR_UNI = {
    "Helsingin Ranskalais-Suomalainen koulu",
    "Helsingin eurooppalainen koulu",
    "Suomalais-Venäläinen koulu",
    "Valteri-koulu",
    "Valtion lastensuojelulaitos",
    "Helsingin Yliopisto",
    "Itä-Suomen yliopisto",
    "Jyväskylän yliopisto",
    "Lapin Yliopisto",
    "Oulun Yliopisto",
    "Turun yliopisto",
    "Åbo Akademi",
    "Tampereen korkeakoulusäätiö sr",
}
MUNI_RE = re.compile(r"kunta|kaupunki|\bstad\b|\bkommun\b|^pietarsaari$", re.I)
RELIG_RE = re.compile(r"kristilli|kristlig|adventtikirkko", re.I)


def tm35fin_to_latlon(e: float, n: float) -> tuple[float, float]:
    """ETRS-TM35FIN (EPSG:3067 = GRS80 / UTM zone 35N, central meridian 27 E) -> (lat, lon) degrees."""
    a, f, k0 = 6378137.0, 1 / 298.257222101, 0.9996
    nn = f / (2 - f)
    big_a = a / (1 + nn) * (1 + nn ** 2 / 4 + nn ** 4 / 64)
    beta = [nn / 2 - 2 * nn ** 2 / 3 + 37 * nn ** 3 / 96 - nn ** 4 / 360,
            nn ** 2 / 48 + nn ** 3 / 15 - 437 * nn ** 4 / 1440,
            17 * nn ** 3 / 480 - 37 * nn ** 4 / 840,
            4397 * nn ** 4 / 161280]
    delta = [2 * nn - 2 * nn ** 2 / 3 - 2 * nn ** 3 + 116 * nn ** 4 / 45,
             7 * nn ** 2 / 3 - 8 * nn ** 3 / 5 - 227 * nn ** 4 / 45,
             56 * nn ** 3 / 15 - 136 * nn ** 4 / 35,
             4279 * nn ** 4 / 630]
    xi, eta = n / (k0 * big_a), (e - 500000.0) / (k0 * big_a)
    xi1 = xi - sum(b * math.sin(2 * j * xi) * math.cosh(2 * j * eta) for j, b in enumerate(beta, 1))
    eta1 = eta - sum(b * math.cos(2 * j * xi) * math.sinh(2 * j * eta) for j, b in enumerate(beta, 1))
    chi = math.asin(math.sin(xi1) / math.cosh(eta1))
    lat = chi + sum(dl * math.sin(2 * j * chi) for j, dl in enumerate(delta, 1))
    lon = math.radians(27.0) + math.atan2(math.sinh(eta1), math.cos(xi1))
    return math.degrees(lat), math.degrees(lon)


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    common.fetch(URL_WFS, d / "statfi_oppilaitokset_2025.geojson", refresh=refresh,
                 note="Statistics Finland WFS oppilaitokset 2025 (EPSG:3067)")
    for off in VIPUNEN_OFFSETS:
        common.fetch(f"{VIPUNEN_BASE}{off}", d / f"vipunen_perusopetus_off_{off}.json", refresh=refresh,
                     note=f"OPH Vipunen perusopetus providers offset {off}")


def _classify_provider(org: str | None) -> str:
    if not org:
        return "(no provider in Vipunen)"
    if org in STATE_OR_UNI:
        return "state_or_university"
    if MUNI_RE.search(org):
        return "municipality"
    if RELIG_RE.search(org):
        return "private_religious"
    return "private_association_or_foundation"


def build(log: DropLog) -> dict:
    src = META["source"]
    d = raw_dir(META)

    # Latest Vipunen provider per oppilaitoskoodi (tunn).
    v_rows = []
    for off in VIPUNEN_OFFSETS:
        v_rows.extend(json.loads((d / f"vipunen_perusopetus_off_{off}.json").read_text(encoding="utf-8")))
    provider_by_tunn: dict[str, str] = {}
    for x in sorted(v_rows, key=lambda r: (r.get("lukuvuosi") or "", r.get("kooditOppilaitos") or "")):
        t = (x.get("kooditOppilaitos") or "").strip()
        org = (x.get("opetuksenJarjestaja") or "").strip()
        if t and org:
            provider_by_tunn[t] = org

    feats = json.loads((d / "statfi_oppilaitokset_2025.geojson").read_text(encoding="utf-8")).get("features", [])
    lon0, lon1, lat0, lat1 = BBOX
    ax_west, ax_east, ax_south, ax_north = ALAND_BBOX
    rows = []
    for feat in sorted(feats, key=lambda f: str((f.get("properties") or {}).get("tunn") or "")):
        p = feat.get("properties") or {}
        tunn = str(p.get("tunn") or "").strip()
        oltyp = str(p.get("oltyp") or "").strip()
        olo = str(p.get("olo") or "").strip()
        if olo and olo != "0":
            log.add(src, tunn, "register_inactive", f"olo={olo}")
            continue
        if oltyp not in LEVEL_BY_OLTYP:
            log.add(src, tunn, "register_out_of_scope", f"oltyp={oltyp} {p.get('oltyp_nimi')}")
            continue
        ex, ey = p.get("euref_x"), p.get("euref_y")
        lat = lon = None
        if ex is not None and ey is not None:
            lat, lon = tm35fin_to_latlon(float(ex), float(ey))
            if ax_west <= lon <= ax_east and ax_south <= lat <= ax_north:
                log.add(src, tunn, "register_out_of_scope", "Åland (separate register ax_stat)")
                continue
            if not (lon0 <= lon <= lon1 and lat0 <= lat <= lat1):
                log.add(src, tunn, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
        mgmt_raw = _classify_provider(provider_by_tunn.get(tunn))
        name = (p.get("onimi") or "").strip() or None
        rows.append((tunn, lat, lon, LEVEL_BY_OLTYP[oltyp], mgmt_raw, name))

    con = duckdb.connect()
    xw = load_crosswalk(src)
    con.execute("CREATE TABLE xw (value VARCHAR, mgmt_type VARCHAR, grp VARCHAR)")
    con.executemany("INSERT INTO xw VALUES (?, ?, ?)", [(k, v["mgmt_type"], v["group"]) for k, v in sorted(xw.items())])
    con.execute("CREATE TABLE s (sid VARCHAR, lat DOUBLE, lon DOUBLE, level VARCHAR, raw VARCHAR, name VARCHAR)")
    con.executemany("INSERT INTO s VALUES (?, ?, ?, ?, ?, ?)", rows)
    for val, n in con.execute("""SELECT raw, count(*) FROM s WHERE raw NOT IN (SELECT value FROM xw)
            GROUP BY 1 ORDER BY 1""").fetchall():
        log.add(src, val, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")
    con.execute(f"""CREATE TABLE reg AS SELECT
            '{src}' AS source, s.sid AS source_id, '{META['country_iso3']}' AS country_iso3,
            s.lat, s.lon, s.level, s.raw AS mgmt_type_raw, coalesce(xw.mgmt_type, 'unknown') AS mgmt_type,
            {META['reference_year']}::INTEGER AS year, s.name, coalesce(xw.grp, 'unknown') AS "group"
        FROM s LEFT JOIN xw ON s.raw = xw.value
        ORDER BY source_id""")
    stats = write_points(con, "reg", META, log)
    con.close()
    return stats
