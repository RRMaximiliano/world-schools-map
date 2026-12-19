"""Kiribati: SPC school locations from the Pacific Data Hub (see _pacific_spc.py)."""
from registers import _pacific_spc

META = _pacific_spc.metadata(
    "ki_spc", "KIR", "kir", "Kiribati",
    notes="Locations only: no operator field.",
)
BOXES = [(168.5, 177.5, -3.5, 4.5), (-175.0, -150.0, -12.0, 5.0)]


def fetch(refresh):
    _pacific_spc.fetch(META, refresh)


def build(log):
    return _pacific_spc.build(META, BOXES, log)
