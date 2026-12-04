"""The Northern Mariana Islands: public schools from the NCES EDGE geocode file 2024-25 (see _nces_territory)."""
from __future__ import annotations

from common import DropLog
from registers import _nces_territory as t

META = t.meta("mp_nces", "MNP", "the Northern Mariana Islands")
BBOX = (144.8, 146.2, 14.0, 20.7)   # the Northern Mariana Islands


def fetch(refresh: bool) -> None:
    t.fetch(META, refresh)


def build(log: DropLog) -> dict:
    return t.build(META, "MP", BBOX, log)
