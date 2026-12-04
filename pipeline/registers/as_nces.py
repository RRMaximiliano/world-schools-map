"""American Samoa: public schools from the NCES EDGE geocode file 2024-25 (see _nces_territory)."""
from __future__ import annotations

from common import DropLog
from registers import _nces_territory as t

META = t.meta("as_nces", "ASM", "American Samoa")
BBOX = (-171.2, -168.0, -14.7, -10.9)   # American Samoa incl. Swains Island


def fetch(refresh: bool) -> None:
    t.fetch(META, refresh)


def build(log: DropLog) -> dict:
    return t.build(META, "AS", BBOX, log)
