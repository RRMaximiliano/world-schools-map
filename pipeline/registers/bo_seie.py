"""Bolivia's SEIE regular education units, collapsed to registered school buildings."""
from __future__ import annotations

from collections import Counter
import json

import duckdb

from common import DropLog, fetch as fetch_file
from registers import load_crosswalk, raw_dir, write_points

URL = ("https://seie.minedu.gob.bo/geoserver/minedu/wfs?service=WFS&version=1.0.0&request=GetFeature"
       "&typeName=minedu%3Avw_unidad_geo2&outputFormat=application%2Fjson&srsName=EPSG%3A4326")
FILE = "unidades-vw-geo2.json"
META = {
    "source": "bo_seie",
    "country_iso3": "BOL",
    "name": "SEIE Mapa de Unidades Educativas de Bolivia",
    "publisher": "Ministerio de Educación, Bolivia",
    "url": "https://seie.minedu.gob.bo/reportes/mapas_unidades_educativas/",
    "download_urls": [URL],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2025,
    "notes": "The SEIE regular-education map labels depend 1 Fiscal and 0 Privada. Its WFS does not distinguish "
             "convenio or comunitaria from the displayed binary categories. The map reports gestión 2025 "
             "and the WFS does not expose a vintage or closure field. Use COD_LE for school buildings.",
}

PRIMARY = {2, 3, 6, 7}
SECONDARY = {4, 5, 6, 7}


def fetch(refresh: bool) -> None:
    fetch_file(URL, raw_dir(META) / FILE, refresh=refresh)


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    data = json.loads((raw_dir(META) / FILE).read_text())
    features = data["features"]
    assert features and len(features) == data["totalFeatures"], f"{source}: incomplete WFS response"
    assert data["crs"]["properties"]["name"].endswith("::4326")

    rows = []
    seen = set()
    for feature in features:
        p = feature["properties"]
        unit = p["cod_ue"].strip()
        if not unit or unit in seen:
            raise ValueError(f"{source}: blank or repeated COD_UE {unit!r}")
        seen.add(unit)
        if p["nivel"] not in PRIMARY | SECONDARY:
            log.add(source, unit, "register_out_of_scope", f"nivel={p['nivel']}")
            continue
        building = (p["cod_le"] or "").strip()
        site = f"le:{building}" if building else f"ue:{unit}"
        rows.append((site, unit, p["des_ue"].strip(), p["latitud"], p["longitud"],
                     p["nivel"] in PRIMARY, p["nivel"] in SECONDARY, p["depend"]))

    unknown = Counter()
    with duckdb.connect() as con:
        con.execute("""CREATE TABLE units (site VARCHAR, unit VARCHAR, name VARCHAR, lat DOUBLE, lon DOUBLE,
                       primary_offer BOOLEAN, secondary_offer BOOLEAN, sector VARCHAR)""")
        con.executemany("INSERT INTO units VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
        # Rank coordinate pairs so an in-country pair from any unit at the building can represent it.
        con.execute("""CREATE TABLE ranked AS
            SELECT *,
                CASE WHEN lat IS NULL OR lon IS NULL OR NOT isfinite(lat) OR NOT isfinite(lon)
                    OR (lat = 0 AND lon = 0) THEN 2
                WHEN lat BETWEEN -23 AND -9 AND lon BETWEEN -70 AND -57 THEN 0 ELSE 1 END AS coord_rank,
                row_number() OVER (PARTITION BY site ORDER BY coord_rank, unit) AS position
            FROM units""")
        for unit, site in con.execute("SELECT unit, site FROM ranked WHERE position > 1").fetchall():
            log.add(source, unit, "register_collapsed_to_site", site)
        for site, lat, lon in con.execute("SELECT site, lat, lon FROM ranked WHERE position = 1 AND coord_rank = 1").fetchall():
            log.add(source, site, "register_coordinates_outside_country", f"{lat},{lon}")
        sites = con.execute("""WITH grouped AS (
                SELECT site, bool_or(primary_offer) AS has_primary, bool_or(secondary_offer) AS has_secondary,
                       string_agg(DISTINCT coalesce(sector, ''), '|' ORDER BY coalesce(sector, '')) AS management
                FROM units GROUP BY site
            )
            SELECT site, lat, lon, has_primary, has_secondary, management, name
            FROM grouped JOIN ranked USING (site) WHERE position = 1 AND coord_rank <> 1""").fetchall()
        points = []
        for site, lat, lon, primary, secondary, raw, name in sites:
            level = "multiple" if primary and secondary else "primary" if primary else "secondary"
            mapping = crosswalk.get(raw)
            if "|" in raw:
                log.add(source, site, "register_site_mixed_management_flag", raw)
            if mapping is None:
                unknown[raw] += 1
                mapping = {"mgmt_type": "unknown", "group": "unknown"}
            points.append((source, site, "BOL", lat, lon, level, raw, mapping["mgmt_type"], 2025,
                           name, mapping["group"]))
        for raw, count in sorted(unknown.items()):
            log.add(source, raw, "register_unmapped_management_value_flag", f"{count} buildings")
        con.execute('CREATE TABLE points (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, '
                    'lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, '
                    'name VARCHAR, "group" VARCHAR)')
        con.executemany("INSERT INTO points VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", points)
        stats = write_points(con, "points", META, log)
    return {**stats, "n_register_units": len(features)}
