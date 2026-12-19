"""Tuvalu: SPC school locations from the Pacific Data Hub (see _pacific_spc.py)."""
from registers import _pacific_spc

META = _pacific_spc.metadata(
    "tv_spc", "TUV", "tuv", "Tuvalu",
    notes="Locations only: no operator field. SPC replaced this file in July 2024.",
    reference_year=2024,
)
BOXES = [(175.9, 180.0, -11.0, -5.5)]


def fetch(refresh):
    _pacific_spc.fetch(META, refresh)


def build(log):
    return _pacific_spc.build(META, BOXES, log)
