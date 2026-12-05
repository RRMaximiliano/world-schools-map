"""Download every raw input into data/raw/ (cached; pass --refresh to re-download).

Sources
- UNESCO Institute for Statistics Data API (CC BY-SA 3.0 IGO): ETOIP.02.PR, ETOIP.1.PR, ETOIP.2T3.PR, percentage of
  enrolment in private institutions in pre-primary, primary and secondary education. Primary source for Layer A.
- World Bank WDI/EdStats API (CC BY 4.0): SE.PRE.PRIV.ZS, SE.PRM.PRIV.ZS, SE.SEC.PRIV.ZS (the same UIS
  series as republished by the World Bank; used only as a cross-check), SP.POP.TOTL
  (population, for mapping density), and the country list (to separate countries from aggregates).
- Natural Earth admin-0 countries, 1:10m (point-in-country assignment) and 1:50m (display), and 1:10m populated
  places (the page's place search). Public domain.
- OpenStreetMap amenity=school via the QLever SPARQL endpoint for the OSM planet (ODbL). One query per OSM element
  type (node, way, relation); centroids are computed server side with geof:centroid.

Not downloaded
- UNICEF/ITU Giga school locations: the API (uni-ooi-giga-maps-service.azurewebsites.net/api/v1/schools_location)
  answers 401 "Access denied. Token is missing." without a registered API key. See README.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil

from common import MANIFEST, RAW, fetch, record, write_json

THIS_YEAR = datetime.date.today().year   # the World Bank and UIS requests run to the current year

WB_INDICATORS = ["SE.PRE.PRIV.ZS", "SE.PRM.PRIV.ZS", "SE.SEC.PRIV.ZS", "SP.POP.TOTL"]
WB_API = "https://api.worldbank.org/v2"

# UNESCO Institute for Statistics (UIS) Data API, national values. CC BY-SA 3.0 IGO.
# ETOIP.<level>.PR = percentage of enrolment in private institutions, both sexes.
UIS_API = "https://api.uis.unesco.org/api/public"
UIS_INDICATORS = ["ETOIP.02.PR", "ETOIP.1.PR", "ETOIP.2T3.PR"]

NE = {
    "ne_10m_admin_0_countries.zip": "https://naciscdn.org/naturalearth/10m/cultural/ne_10m_admin_0_countries.zip",
    "ne_50m_admin_0_countries.zip": "https://naciscdn.org/naturalearth/50m/cultural/ne_50m_admin_0_countries.zip",
    "ne_10m_populated_places_simple.zip": "https://naciscdn.org/naturalearth/10m/cultural/ne_10m_populated_places_simple.zip",
    "ne_10m_admin_1_states_provinces.zip": "https://naciscdn.org/naturalearth/10m/cultural/ne_10m_admin_1_states_provinces.zip",
}

QLEVER = "https://qlever.dev/api/osm-planet"
OSM_QUERY = """PREFIX osmkey: <https://www.openstreetmap.org/wiki/Key:>
PREFIX geo: <http://www.opengis.net/ont/geosparql#>
PREFIX geof: <http://www.opengis.net/def/function/geosparql/>
SELECT ?s ?lat ?lon ?optype ?isced ?school ?name ?operator WHERE {
  ?s osmkey:amenity "school" .
  ?s a <https://www.openstreetmap.org/%(etype)s> .
  ?s geo:hasGeometry/geo:asWKT ?wkt .
  BIND(geof:centroid(?wkt) AS ?c)
  BIND(geof:latitude(?c) AS ?lat)
  BIND(geof:longitude(?c) AS ?lon)
  OPTIONAL { ?s osmkey:operator:type ?optype }
  OPTIONAL { ?s osmkey:isced:level ?isced }
  OPTIONAL { ?s osmkey:school ?school }
  OPTIONAL { ?s osmkey:name ?name }
  OPTIONAL { ?s osmkey:operator ?operator }
}"""

# Every amenity=school ID per element type, with or without geometry. 03_schools.py diffs these against
# schools_*.tsv so that features QLever holds without a geometry are named in the drop log.
IDS_QUERY = """PREFIX osmkey: <https://www.openstreetmap.org/wiki/Key:>
SELECT DISTINCT ?s WHERE { ?s osmkey:amenity "school" . ?s a <https://www.openstreetmap.org/%(etype)s> }"""


def world_bank(refresh: bool) -> None:
    d = RAW / "worldbank"
    # Country metadata: region "Aggregates" marks non-country rows.
    fetch(f"{WB_API}/country?format=json&per_page=1000", d / "countries.json", refresh=refresh,
          note="World Bank country list with region and income group")
    for ind in WB_INDICATORS:
        dest = d / f"{ind}.json"
        if dest.exists() and not refresh:
            print(f"  cached  {dest.relative_to(RAW.parent.parent)}")
            continue
        # per_page large enough for one page (about 17k rows per indicator); verify below.
        url = f"{WB_API}/country/all/indicator/{ind}?format=json&per_page=30000&date=1970:{THIS_YEAR}"
        fetch(url, dest, refresh=True, note=f"World Bank WDI indicator {ind}, all countries, 1970-{THIS_YEAR}")
        meta, rows = json.loads(dest.read_text())
        assert meta["pages"] == 1 and len(rows) == meta["total"], f"{ind}: paging incomplete {meta}"


def uis(refresh: bool) -> None:
    d = RAW / "uis"
    fetch(f"{UIS_API}/versions/default", d / "version.json", refresh=refresh,
          note="UIS data release version and publication date")
    for ind in UIS_INDICATORS:
        url = (f"{UIS_API}/data/indicators?indicator={ind}&geoUnitType=NATIONAL&start=1970&end={THIS_YEAR}"
               "&indicatorMetadata=true&footnotes=true")
        fetch(url, d / f"{ind}.json", refresh=refresh, note=f"UIS indicator {ind}, national, 1970-{THIS_YEAR}")


def natural_earth(refresh: bool) -> None:
    for name, url in NE.items():
        fetch(url, RAW / "naturalearth" / name, refresh=refresh, note="Natural Earth v5.x, public domain")


def osm(refresh: bool) -> None:
    """The seven QLever files must come from one index: a refresh downloads them into a staging folder and moves them
    into place only if all seven arrive. Otherwise it keeps the previous set whole and logs every file as stale."""
    final = RAW / "osm"
    if refresh and all((final / n).exists() for n in OSM_FILES):
        stage = RAW / "osm_refresh"
        shutil.rmtree(stage, ignore_errors=True)
        try:
            _osm_into(stage, refresh=True, strict=True)
        except Exception as e:  # noqa: BLE001
            print(f"  QLever refresh incomplete ({type(e).__name__}: {e}); keeping the previous snapshot")
            from common import _log_refresh_failure
            for n in OSM_FILES:
                _log_refresh_failure(final / n, QLEVER, e)
            shutil.rmtree(stage, ignore_errors=True)
            return
        for n in OSM_FILES:
            os.replace(stage / n, final / n)
        m = json.loads(MANIFEST.read_text())
        for n in OSM_FILES:   # move the manifest entries from the staging folder
            if f"osm_refresh/{n}" in m:
                m[f"osm/{n}"] = m.pop(f"osm_refresh/{n}")
        MANIFEST.write_text(json.dumps(dict(sorted(m.items())), indent=2) + "\n")
        shutil.rmtree(stage, ignore_errors=True)
        write_json({"query_template": OSM_QUERY, "ids_template": IDS_QUERY, "endpoint": QLEVER}, final / "query.json")
        record(final / "query.json", QLEVER, "the SPARQL query used for schools_*.tsv")
        return
    _osm_into(final, refresh=refresh, strict=False)


OSM_FILES = ["qlever_stats.json"] + [f"{k}_{e}.tsv" for k in ("schools", "ids") for e in ("node", "way", "relation")]


def _osm_into(d, refresh: bool, strict: bool) -> None:
    # strict: a download into the empty staging folder, so a failure raises instead of keeping a cached copy
    fetch(f"{QLEVER}?cmd=stats", d / "qlever_stats.json", refresh=refresh,
          note="QLever osm-planet index metadata; name-index gives the planet file date")
    for etype in ("node", "way", "relation"):
        fetch(QLEVER, d / f"schools_{etype}.tsv", refresh=refresh, method="POST",
              data={"query": OSM_QUERY % {"etype": etype}},
              headers={"Accept": "text/tab-separated-values"},
              note=f"OSM amenity=school ({etype}s) via QLever SPARQL; query in pipeline/01_download.py")
    for etype in ("node", "way", "relation"):
        fetch(QLEVER, d / f"ids_{etype}.tsv", refresh=refresh, method="POST",
              data={"query": IDS_QUERY % {"etype": etype}}, headers={"Accept": "text/tab-separated-values"},
              note=f"all OSM amenity=school {etype} IDs, for reconciliation with schools_{etype}.tsv")
    if not strict:
        write_json({"query_template": OSM_QUERY, "ids_template": IDS_QUERY, "endpoint": QLEVER}, d / "query.json")
        record(d / "query.json", QLEVER, "the SPARQL query used for schools_*.tsv")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="re-download even if cached")
    a = ap.parse_args()
    print("UNESCO UIS"); uis(a.refresh)
    print("World Bank"); world_bank(a.refresh)
    print("Natural Earth"); natural_earth(a.refresh)
    print("OpenStreetMap via QLever"); osm(a.refresh)


if __name__ == "__main__":
    main()
