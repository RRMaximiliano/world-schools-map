"""Niue: SPC school locations from the Pacific Data Hub (see _pacific_spc.py)."""
from registers import _pacific_spc

META = _pacific_spc.metadata(
    "nu_spc", "NIU", "niu", "Niue",
    notes="Public or private from the typ field.",
)
BOXES = [(-170.1, -169.7, -19.2, -18.9)]


def fetch(refresh):
    _pacific_spc.fetch(META, refresh)


def build(log):
    return _pacific_spc.build(META, BOXES, log)
