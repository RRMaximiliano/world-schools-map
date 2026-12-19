"""Tokelau: SPC school locations from the Pacific Data Hub (see _pacific_spc.py)."""
from registers import _pacific_spc

META = _pacific_spc.metadata(
    "tk_spc", "TKL", "tkl", "Tokelau",
    notes="Locations only: no operator field.",
)
BOXES = [(-172.7, -171.1, -9.5, -8.4)]


def fetch(refresh):
    _pacific_spc.fetch(META, refresh)


def build(log):
    return _pacific_spc.build(META, BOXES, log)
