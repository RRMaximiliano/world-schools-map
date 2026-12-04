"""French Saint Martin's establishments in the French Annuaire de l'éducation."""
from registers import _dne_overseas

DEPARTMENT = "978"
META = _dne_overseas.metadata(
    "mf_dne", "MAF", "Saint-Martin", DEPARTMENT,
    "French Saint Martin only. The primary school and lycée on Route de Spring have distinct UAIs and both "
    "use street-level geocoding, so both are retained.",
)
BBOX = (-63.20, -62.96, 18.02, 18.16)


def fetch(refresh):
    _dne_overseas.fetch(META, refresh)


def build(log):
    return _dne_overseas.build(META, BBOX, DEPARTMENT, log)
