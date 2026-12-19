"""Nauru: SPC school locations from the Pacific Data Hub (see _pacific_spc.py)."""
from registers import _pacific_spc

META = _pacific_spc.metadata(
    "nr_spc", "NRU", "nru", "Nauru",
    notes="Locations only: no operator field.",
)
BOXES = [(166.89, 166.97, -0.56, -0.49)]


def fetch(refresh):
    _pacific_spc.fetch(META, refresh)


def build(log):
    return _pacific_spc.build(META, BOXES, log)
