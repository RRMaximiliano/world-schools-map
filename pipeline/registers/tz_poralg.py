"""Mainland Tanzania's 2026 primary and secondary school census workbooks."""
from collections import defaultdict

from openpyxl import load_workbook

import common
from registers import raw_dir
from registers._point_rows import build_points

BASE = "https://tamisemi.go.tz/minio/tamisemi.go.tz/best-documents/"
FILES = {
    "primary": ("1785517243561-Consolidated-Primary-Education-Data-2026.xlsx", "Registration Number"),
    "secondary": ("1785504085719-Consolidated-Secondary-Education-Data-2026.xlsx", "Reg. No"),
}
META = {
    "source": "tz_poralg",
    "country_iso3": "TZA",
    "name": "Basic Education Statistics in Tanzania (BEST), Consolidated Education Data 2026",
    "publisher": "President’s Office – Regional Administration and Local Government (PO-RALG)",
    "url": "https://tamisemi.go.tz/best-documents",
    "download_urls": [BASE + file for file, _ in FILES.values()],
    "licence": "Not stated",
    "licence_url": None,
    "reference_year": 2026,
    "coverage": "Mainland Tanzania (26 regions), primary and secondary schools",
    "notes": ("Uses the 2026 primary and secondary BEST workbooks. Registration number identifies the school. "
              "Ownership is Government or Non-Government. Coordinates shared across different reported wards "
              "are excluded. Within-ward shared coordinates are flagged and the separately registered schools "
              "are retained."),
}
BBOX = (29.2, 40.6, -11.9, -0.9)


def fetch(refresh: bool) -> None:
    d = raw_dir(META)
    for level, (file, _) in FILES.items():
        common.fetch(BASE + file, d / f"{level}-2026.xlsx", refresh=refresh,
                     note=f"PO-RALG's 2026 consolidated {level} education workbook")


def _schools(log):
    for level, (_, registration) in FILES.items():
        wb = load_workbook(raw_dir(META) / f"{level}-2026.xlsx", read_only=True, data_only=True)
        try:
            rows = iter(wb.active.values)
            header = next(rows)
            columns = {name: header.index(name) for name in (
                registration, "School Name", "School Ownership", "Region", "Council", "Ward",
                "Latitude", "Longitude",
            )}
            for number, row in enumerate(rows, 2):
                sid = str(row[columns[registration]] or "").strip()
                name = str(row[columns["School Name"]] or "").strip()
                if not sid or not name:
                    log.add(META["source"], sid or f"{level}:row:{number}", "register_no_id_or_name", name)
                    continue
                loc = tuple(str(row[columns[key]] or "").strip().casefold() for key in ("Region", "Council", "Ward"))
                raw = str(row[columns["School Ownership"]] or "").strip()
                yield (sid, name, level, raw, row[columns["Latitude"]], row[columns["Longitude"]]), loc
        finally:
            wb.close()


def build(log: common.DropLog) -> dict:
    src = META["source"]
    schools = list(_schools(log))
    by_point = defaultdict(list)
    for row, loc in schools:
        sid, _, _, _, lat, lon = row
        if lat is not None and lon is not None:
            by_point[lat, lon].append((sid, loc))

    conflicting = set()
    for point, schools_at_point in by_point.items():
        if len(schools_at_point) < 2:
            continue
        ids = ", ".join(sorted(sid for sid, _ in schools_at_point))
        if len({loc for _, loc in schools_at_point}) > 1:
            conflicting.add(point)
            reason = "register_conflicting_coordinate_wards"
        else:
            reason = "register_shared_coordinates_flag"
        for sid, _ in schools_at_point:
            log.add(src, sid, reason, f"{point}: {ids}")

    return build_points((row for row, _ in schools if row[4:6] not in conflicting), META, BBOX, log)
