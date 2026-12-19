"""Fiji: SPC school locations from the Pacific Data Hub (see _pacific_spc.py)."""
from registers import _pacific_spc

META = _pacific_spc.metadata(
    "fj_spc", "FJI", "fji", "Fiji",
    notes="Locations only: no operator field.",
)
BOXES = [(176.5, 180.0, -21.5, -12.0), (-180.0, -178.0, -21.5, -15.0)]


def fetch(refresh):
    _pacific_spc.fetch(META, refresh)


def build(log):
    return _pacific_spc.build(META, BOXES, log)
