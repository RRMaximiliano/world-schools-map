"""US Virgin Islands: public schools from the NCES EDGE geocode file 2024-25 (see _nces_territory)."""
from __future__ import annotations

from common import DropLog
from registers import _nces_territory as t

META = t.meta("vi_nces", "VIR", "the US Virgin Islands")
BBOX = (-65.2, -64.5, 17.6, 18.5)


def fetch(refresh: bool) -> None:
    t.fetch(META, refresh)


def build(log: DropLog) -> dict:
    return t.build(META, "VI", BBOX, log)
