"""Dominican Republic MINERD roster joined to the official map's plant codes."""
from __future__ import annotations

import csv
from collections import Counter, defaultdict
import json
import math
from time import sleep

import duckdb

from common import DropLog, fetch as fetch_file
from registers import load_crosswalk, raw_dir, write_points

ROSTER = ("https://www.ministeriodeeducacion.gob.do/transparencia/file/descarga?"
          "fileNombre=RELACI%C3%93N+DE+CENTROS+EDUCATIVOS+2024-2025.csv&fileExt=csv&"
          "fileName=8xl-relacion-de-centros-educativos-2024-2025csv.csv&"
          "category=conjunto-de-datos-abiertos&subcategory=1-centros-educativos")
MAP = "https://apps.minerd.gob.do/Maps/MapsWebServices/PlantaFisicaWS.asmx/getPlantasFisicasByFilter"
FILE = "centros-2024-2025.csv"
LEVELS = {"2-Primario": "primary", "3-Secundario": "secondary"}

REGIONS = [f"{i:02}" for i in range(1, 19) if i not in (10, 15)]
DISTRICTS = [f"10{i:02}" for i in range(1, 8)] + [f"15{i:02}" for i in range(1, 7)]
PAGES = [(f"plantas-region-{code}.json", "#selectRegionals", code) for code in REGIONS] + [
    (f"plantas-district-{code}.json", "#selectDistritos", code) for code in DISTRICTS
]
META = {
    "source": "do_minerd",
    "country_iso3": "DOM",
    "name": "Relación de Centros Educativos 2024–2025",
    "publisher": "Ministerio de Educación de la República Dominicana (MINERD)",
    "url": "https://www.ministeriodeeducacion.gob.do/transparencia/conjunto-de-datos-abiertos/1-centros-educativos/listados",
    "download_urls": [ROSTER, MAP],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2025,
    "notes": "Undocumented endpoint: " + MAP + " (POST by regional code, or district code in regions 10 and 15). "
             "Join to the active 2024–2025 roster on Planta Física. Keep regular primary and secondary "
             "services and collapse to the plant. Plant codes with conflicting point coordinates are omitted.",
}


def fetch(refresh: bool) -> None:
    directory = raw_dir(META)
    fetch_file(ROSTER, directory / FILE, refresh=refresh)
    for filename, field, code in PAGES:
        target = directory / filename
        cached = target.exists() and not refresh
        params = json.dumps([{"ParameterName": field, "ParameterValue": code}])
        fetch_file(MAP, target, refresh=refresh, method="POST", timeout=40,
                   data=json.dumps({"parametros": params}),
                   headers={"Content-Type": "application/json; charset=utf-8"},
                   note=f"MINERD public map, {field}={code}")
        if not cached:
            sleep(0.45)


def build(log: DropLog) -> dict:
    source = META["source"]
    crosswalk = load_crosswalk(source)
    directory = raw_dir(META)
    locations = defaultdict(set)
    for filename, _, _ in PAGES:
        payload = json.loads((directory / filename).read_text())["d"]
        assert isinstance(payload, list) and payload, f"{source}: empty or invalid map response in {filename}"
        for point in payload:
            code = (point["Codigo"] or "").strip()
            if code:
                locations[code].add((point["Latitud"], point["Longitud"]))

    schools = defaultdict(list)
    n_rows = 0
    with (directory / FILE).open(encoding="cp1252", newline="") as file:
        next(file)  # title above the headers
        for row_number, row in enumerate(csv.DictReader(file, delimiter=";"), start=3):
            n_rows += 1
            school = row["Centro Educativo"].partition(" - ")[0]
            plant, _, name = row["Planta Fisica"].partition(" - ")
            record = f"{school}:{row_number}"
            level = LEVELS.get(row["Nivel"])
            if level is None:
                log.add(source, record, "register_out_of_scope", row["Nivel"])
                continue
            if not plant or not plant.isdigit() or int(plant) == 0:
                log.add(source, record, "register_missing_site_id")
                continue
            schools[plant].append((record, name, level, row["Sector"]))

    rows = []
    unmapped = Counter()
    for plant, services in sorted(schools.items()):
        retained, name, _, _ = services[0]
        for record, *_ in services[1:]:
            log.add(source, record, "register_collapsed_to_site", f"{plant} ({retained})")
        levels = {r[2] for r in services}
        level = "multiple" if len(levels) > 1 else next(iter(levels))
        raw = "|".join(sorted({r[3] for r in services}))
        if "|" in raw:
            log.add(source, plant, "register_site_mixed_management_flag", raw)
        matching = locations.get(plant, set())
        valid = {(lat, lon) for lat, lon in matching if lat is not None and lon is not None
                 and math.isfinite(lat) and math.isfinite(lon)
                 and 17.4 <= lat <= 20.2 and -72.1 <= lon <= -68}
        if len(valid) > 1:
            log.add(source, plant, "register_conflicting_coordinates", f"{len(valid)} distinct pairs")
            continue
        if matching and not valid and any(lat and lon for lat, lon in matching):
            log.add(source, plant, "register_coordinates_outside_country", "no in-country map match")
            continue
        lat, lon = next(iter(valid), (None, None))
        mapping = crosswalk.get(raw)
        if mapping is None:
            unmapped[raw] += 1
            mapping = {"mgmt_type": "unknown", "group": "unknown"}
        rows.append((source, plant, "DOM", lat, lon, level, raw, mapping["mgmt_type"], 2025,
                     name, mapping["group"]))

    for raw, count in sorted(unmapped.items()):
        log.add(source, raw, "register_unmapped_management_value_flag", f"{count} plants")
    with duckdb.connect() as con:
        con.execute('CREATE TABLE points (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, '
                    'lon DOUBLE, level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, '
                    'name VARCHAR, "group" VARCHAR)')
        con.executemany("INSERT INTO points VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        stats = write_points(con, "points", META, log)
    return {**stats, "n_roster_services": n_rows}
