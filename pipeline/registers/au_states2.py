"""Australian school locations for New South Wales, South Australia, Western Australia, the ACT and the Northern
Territory (the jurisdictions au_states does not cover).

Sources, each the education department's own list:
  NSW  Department of Education master dataset of government schools (CC BY 3.0 AU), extracted October 2026. It lists
       government schools only; NSW publishes no current open list of non-government schools with locations.
  SA   Department for Education 'Government Education Sites' (CC BY 3.0 AU), nightly extract dated June 2026:
       schools, preschools and services; category 'School' is kept. Government schools only.
  WA   Department of Education 'Western Australian Schools List' (CC BY 3.0 AU), regenerated daily: every
       currently active government and non-government school with coordinates and semester 2 census enrolment.
  ACT  ACT Government 'ACTGOV School Location 2026' (ACTmapi, CC BY 4.0), government and non-government schools.
  NT   Department of Education school directory (data.nt.gov.au 'School List', CC BY). Undocumented endpoint: the
       directory's own API, https://directory.ntschools.net/api/School/GetAllSchools for the list and
       /api/School/GetSchool?itSchoolCode=<code> for each school's coordinates (about 210 requests, one second
       apart). Only coordinates, sector, religion, name and level flags are read; the staff contacts it also returns
       are not used.

Scope. NSW: environmental education centres (field-study centres), distance-education schools, hospital schools and
juvenile-justice schools are dropped. SA: category 'School' only (preschools, child care and service units dropped).
WA: community kindergartens and entries whose highest year is kindergarten or pre-primary are dropped as pre-primary;
distance education (SIDE) and the offshore and migratory classes are dropped; education support centres and language
development centres are kept as special schools. ACT: all entries (primary, high, college, early childhood schools
teaching preschool to year 2, and non-government schools). NT: preschools and distance schools are dropped.
Level from year ranges: up to year 6 only -> primary; from year 7 only -> secondary; both -> multiple; special or
unknown ranges -> unknown.

Public or private (pipeline/crosswalks/au_states2.csv): government -> public; non-government -> private
government-dependent, as au_states does for Victoria, Queensland and Tasmania (Australian non-government schools
receive recurrent Commonwealth and state funding); the NT directory's religion field puts Catholic schools in the
religious group; WA and the ACT give no Catholic/independent split.
"""
from __future__ import annotations

import json
import re
import time
import zipfile
from urllib.parse import urlencode

import duckdb
import openpyxl

import common
from common import DropLog
from registers import load_crosswalk, raw_dir, write_points

NSW_URL = ("https://data.nsw.gov.au/data/dataset/78c10ea3-8d04-4c9c-b255-bbf8547e37e7/resource/"
           "3e6d5f6a-055c-440d-a690-fc0537c31095/download/master_dataset.csv")
SA_URL = "https://www.dptiapps.com.au/dataportal/GovernmentEducationSites_geojson.zip"
WA_URL = "https://apps.det.wa.edu.au/publicreports/SchoolsListExcel0880.xlsx"
ACT_URL = ("https://services1.arcgis.com/E5n4f1VY84i0xSjy/arcgis/rest/services/ACTGOV_School_Location_2026/"
           "FeatureServer/0/query?" + urlencode({"where": "1=1", "outFields": "*", "returnGeometry": "true",
                                                 "outSR": 4326, "orderByFields": "id", "f": "json"}))
NT_API = "https://directory.ntschools.net/api/School/"
FILES = {"nsw_master_2026.csv": NSW_URL, "sa_sites_2026.zip": SA_URL, "wa_schools_2026.xlsx": WA_URL,
         "act_2026.json": ACT_URL, "nt_schools_2026.json": NT_API + "GetAllSchools"}

META = {
    "source": "au_states2",
    "country_iso3": "AUS",
    "public_only": True,   # lists public schools only, or mostly (see DECISIONS.md)
    "name": "School locations of New South Wales, South Australia, Western Australia, the ACT and the Northern Territory",
    "publisher": "Education departments of NSW, SA, WA, the ACT and the NT",
    "url": "https://data.gov.au/data/dataset/western-australian-schools-lists",
    "download_urls": [NSW_URL, SA_URL, WA_URL, ACT_URL, NT_API + "GetAllSchools", NT_API + "GetSchool?itSchoolCode=<code>"],
    "licence": "NSW, SA, WA: CC BY 3.0 AU; ACT: CC BY 4.0; NT: CC BY",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": ("New South Wales and South Australia (government schools only), Western Australia, the ACT and the "
                 "Northern Territory"),
    "notes": ("Undocumented endpoint: the NT school directory API (https://directory.ntschools.net/api/School/"
              "GetAllSchools and GetSchool, about 210 requests one second apart) for NT coordinates. NSW and SA lists "
              "hold government schools only; WA, ACT and NT hold all sectors. Non-government schools are "
              "government-dependent private, as in au_states."),
}

BBOX = {"NSW": (140.9, 159.2, -37.6, -28.1), "SA": (129, 141.1, -38.1, -25.9), "WA": (112.5, 129.1, -35.2, -13.6),
        "ACT": (148.7, 150.8, -35.95, -35.1), "NT": (128.9, 138.1, -26.1, -10.9)}
NSW_OUT_LEVEL = {"Environmental Education Centre": "environmental education centre (field studies, not a school)"}
NSW_OUT_SUBTYPE = {"Hospital School": "hospital school", "Juvenile Justice establishment": "juvenile justice school"}
NSW_LEVEL = {"Primary School": "primary", "Infants School": "primary", "Secondary School": "secondary",
             "Central/Community School": "multiple", "Schools for Specific Purposes": "unknown", "Other School": "unknown"}
WA_OUT = {"Community Kindergartens": "community kindergarten (pre-primary)",
          "Distance Education": "School of Isolated and Distance Education",
          "OFFSHORE & MIGRATORY": "offshore and migratory classes"}
WA_SPECIAL = {"Education Support Centres", "Education Support Schools", "LANGUAGE DEVELOPMENT CENTRES",
              "Other Education Support"}
NT_OUT = {"Preschool": "preschool", "Distance School": "distance-education school"}


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for name, url in FILES.items():
        common.fetch(url, d / name, refresh=refresh, headers={"Accept": "application/json"} if "ntschools" in url else None,
                     note=f"{META['name']}: {name}")
    for s in _nt_list():
        if _nt_out(s):
            continue
        path = d / f"nt_school_{s['itSchoolCode']}.json"
        if path.exists() and not refresh:
            continue
        common.fetch(NT_API + "GetSchool?" + urlencode({"itSchoolCode": s["itSchoolCode"]}), path, refresh=refresh,
                     headers={"Accept": "application/json"}, note=f"NT school directory: {s['schoolName']}")
        time.sleep(1.0)


def _nt_list() -> list[dict]:
    return sorted(json.loads((raw_dir(META) / "nt_schools_2026.json").read_text(encoding="utf-8")),
                  key=lambda s: s["itSchoolCode"])


def _nt_out(s: dict) -> str:
    if s.get("isPreSchool") or s.get("schoolType") in NT_OUT:
        return NT_OUT.get(s.get("schoolType"), "preschool")
    if not s.get("displayExternal"):
        return "not shown in the public directory"
    return ""


def _years_level(lo: int | None, hi: int | None) -> str:
    """Level from the lowest and highest year (reception or kindergarten = 0)."""
    if lo is None or hi is None:
        return "unknown"
    return "multiple" if lo <= 6 < 7 <= hi else "primary" if hi <= 6 else "secondary" if lo >= 7 else "unknown"


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _nsw(log):
    import csv
    with open(raw_dir(META) / "nsw_master_2026.csv", encoding="utf-8-sig", newline="") as f:
        for r in sorted(csv.DictReader(f), key=lambda r: int(r["School_code"])):
            sid = f"NSW:{r['School_code']}"
            if r["Level_of_schooling"] in NSW_OUT_LEVEL:
                log.add(META["source"], sid, "register_out_of_scope", NSW_OUT_LEVEL[r["Level_of_schooling"]])
            elif r["School_subtype"] in NSW_OUT_SUBTYPE:
                log.add(META["source"], sid, "register_out_of_scope", NSW_OUT_SUBTYPE[r["School_subtype"]])
            elif r["School_specialty_type"] == "Distance Education":
                log.add(META["source"], sid, "register_out_of_scope", "distance-education school")
            else:
                yield (sid, r["School_name"].strip(), "NSW|Government", NSW_LEVEL.get(r["Level_of_schooling"], "unknown"),
                       _num(r["Latitude"]), _num(r["Longitude"]))


def _sa(log):
    with zipfile.ZipFile(raw_dir(META) / "sa_sites_2026.zip") as z:
        fc = json.loads(z.read("GovernmentEducationSites_GDA2020.geojson"))
    for f in sorted(fc["features"], key=lambda f: f["properties"]["org_num"]):
        p = f["properties"]
        sid = f"SA:{p['org_num']}"
        if p["category_name"] != "School":
            log.add(META["source"], sid, "register_out_of_scope", f"{p['category_name']}: {p['site_type']}")
            continue
        des = p["designation_type_name"] or ""
        m = re.fullmatch(r"(?:Reception|Years? (\d+)) to Year (\d+)|Years (\d+)-(\d+)", des)
        lo = hi = None
        if m:
            lo = int(m.group(1) or m.group(3) or 0)
            hi = int(m.group(2) or m.group(4))
        level = "unknown" if p["site_type"] == "Special Education" else _years_level(lo, hi)
        x, y = f["geometry"]["coordinates"][:2]   # GDA2020 geographic: within centimetres of WGS84
        yield sid, p["site_name"].strip(), "SA|Government", level, y, x


def _wa_year(v) -> int | None:
    v = (v or "").strip()
    return 0 if v in ("KIN", "PPR") else int(v[1:]) if re.fullmatch(r"Y\d\d", v) else None


def _wa(log):
    ws = openpyxl.load_workbook(raw_dir(META) / "wa_schools_2026.xlsx", read_only=True).worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    h = next(i for i, r in enumerate(rows) if r and "Broad Classification" in r)
    col = {c: j for j, c in enumerate(rows[h]) if c}
    for r in sorted((r for r in rows[h + 1:] if r and r[col["Code"]]), key=lambda r: str(r[col["Code"]])):
        sid = f"WA:{r[col['Code']]}"
        broad, lo_s, hi_s = r[col["Broad Classification"]], r[col["Low Year"]], r[col["High Year"]]
        if broad in WA_OUT:
            log.add(META["source"], sid, "register_out_of_scope", WA_OUT[broad])
            continue
        if hi_s in ("KIN", "PPR"):
            log.add(META["source"], sid, "register_out_of_scope", f"highest year {hi_s} (pre-primary only); {broad}")
            continue
        level = "unknown" if broad in WA_SPECIAL else _years_level(_wa_year(lo_s), _wa_year(hi_s))
        sector = "Non-government" if broad == "NON-GOVT SCHOOLS" else "Government"
        yield (sid, str(r[col["School Name"]]).strip(), f"WA|{sector}", level, _num(r[col["Latitude"]]),
               _num(r[col["Longitude"]]))


def _act(log):
    d = json.loads((raw_dir(META) / "act_2026.json").read_text(encoding="utf-8"))
    assert not d.get("exceededTransferLimit"), "au_states2: ACT layer truncated"
    levels = {"Primary": "primary", "Early": "primary", "High": "secondary", "College": "secondary"}
    for f in sorted(d["features"], key=lambda f: f["attributes"]["id"]):
        a = f["attributes"]
        sector = {"Yes": "Government", "No": "Non-government"}.get(a["GOVERNMENT"], str(a["GOVERNMENT"]))
        g = f.get("geometry") or {}
        yield (f"ACT:{a['id']}", a["SCHOOL_NAME"].strip(), f"ACT|{sector}", levels.get(a["TYPE"], "unknown"),
               g.get("y"), g.get("x"))


def _nt(log):
    for s in _nt_list():
        sid = f"NT:{s['itSchoolCode']}"
        out = _nt_out(s)
        if out:
            log.add(META["source"], sid, "register_out_of_scope", out)
            continue
        d = json.loads((raw_dir(META) / f"nt_school_{s['itSchoolCode']}.json").read_text(encoding="utf-8"))
        p, m, sr = d.get("primarySchool"), d.get("middleSchool"), d.get("seniorSchool")
        level = "multiple" if p and (m or sr) else "primary" if p else "secondary" if (m or sr) else "unknown"
        sector = "Government" if s["isGovernment"] else f"Non-government|{d.get('religion') or '(none)'}"
        yield sid, d["name"].strip(), f"NT|{sector}", level, _num(d.get("lat")), _num(d.get("long"))


def build(log: DropLog) -> dict:
    src = META["source"]
    xw = load_crosswalk(src)
    unk = {"mgmt_type": "unknown", "group": "unknown"}
    recs, unmapped = [], {}
    for region, read in (("NSW", _nsw), ("SA", _sa), ("WA", _wa), ("ACT", _act), ("NT", _nt)):
        lon0, lon1, lat0, lat1 = BBOX[region]
        for sid, name, raw, level, lat, lon in read(log):
            if lat is not None and lon is not None and not (lat0 <= lat <= lat1 and lon0 <= lon <= lon1):
                log.add(src, sid, "register_coordinates_outside_country", f"{lat},{lon}")
                continue
            if raw not in xw:
                unmapped[raw] = unmapped.get(raw, 0) + 1
            m = xw.get(raw, unk)
            recs.append((src, sid, META["country_iso3"], lat, lon, level, raw, m["mgmt_type"],
                         META["reference_year"], name, m["group"]))
    for raw, n in sorted(unmapped.items()):
        log.add(src, raw, "register_unmapped_management_value_flag", f"{n} schools; mapped to unknown")
    con = duckdb.connect()
    con.execute("""CREATE TABLE reg (source VARCHAR, source_id VARCHAR, country_iso3 VARCHAR, lat DOUBLE, lon DOUBLE,
        level VARCHAR, mgmt_type_raw VARCHAR, mgmt_type VARCHAR, year INTEGER, name VARCHAR, "group" VARCHAR)""")
    con.executemany("INSERT INTO reg VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", recs)
    stats = write_points(con, "reg", META, log)
    stats["by_state"] = dict(con.execute("SELECT split_part(source_id, ':', 1), count(*) FROM _ok GROUP BY 1 ORDER BY 1").fetchall())
    con.close()
    return stats
