"""Croatia's school locations from Eurostat GISCO, with founders from the ministry's e-Matica lists."""
import json

import common
from common import DropLog
from registers import _gisco, raw_dir
from registers.hr_mzom import FILE_OS, FILE_SS, SNAPSHOT, URL_OS, URL_SS

META = {
    "source": "hr_gisco",
    "country_iso3": "HRV",
    "name": "e-Matica primary and secondary schools (Eurostat GISCO)",
    "publisher": "Croatian Ministry of Science, Education and Youth via Eurostat GISCO",
    "url": _gisco.METADATA,
    "download_urls": [_gisco.country_csv("HR", 2026), URL_OS, URL_SS],
    "licence": "CC BY (GISCO metadata); Croatian Open Licence (current ministry listings)",
    "licence_url": "https://gisco-services.ec.europa.eu/pub/education/metadata.pdf#page=4",
    "reference_year": 2026,
    "coverage": "schools in the national register (branch sites not always listed)",
    "notes": ("The April 2026 release combines the ministry's primary and secondary school lists. GISCO leaves "
              "public_private blank; each point takes its founder (Osnivač) from the ministry's e-Matica lists by "
              "school code (the GISCO id ends in it), through the hr_mzom classes."),
}

BBOX = (13.3, 19.6, 42.3, 46.6)


def fetch(refresh: bool) -> None:
    _gisco.fetch(META, refresh)
    d = raw_dir(META)
    common.fetch(URL_OS, d / FILE_OS, refresh=refresh, note=f"MZOM Croatia primary schools JSON ({SNAPSHOT})")
    common.fetch(URL_SS, d / FILE_SS, refresh=refresh, note=f"MZOM Croatia secondary schools JSON ({SNAPSHOT})")


def _founders() -> dict[str, str]:
    d = raw_dir(META)
    out: dict[str, str] = {}
    for fn in (FILE_OS, FILE_SS):
        for r in json.loads((d / fn).read_text(encoding="utf-8")):
            sid = str(r.get("Šifra") or "").strip()
            if sid:
                out.setdefault(sid, (r.get("Osnivač") or "").strip())
    return out


def build(log: DropLog) -> dict:
    founders = _founders()

    def management(row, raw):
        return founders.get(row["id"].rsplit("_", 1)[-1], raw)

    return _gisco.build(META, BBOX, log, management=management)
