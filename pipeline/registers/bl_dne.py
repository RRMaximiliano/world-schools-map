"""Saint Barthélemy's establishments in the French Annuaire de l'éducation."""
from registers import _dne_overseas

DEPARTMENT = "977"
META = _dne_overseas.metadata(
    "bl_dne", "BLM", "Saint-Barthélemy", DEPARTMENT,
    "The two Mireille Choisy records use a single UAI. The Caméléon Bleu primary and secondary records share a site.",
)
BBOX = (-62.99, -62.74, 17.84, 17.99)


def fetch(refresh):
    _dne_overseas.fetch(META, refresh)


def build(log):
    return _dne_overseas.build(
        META, BBOX, DEPARTMENT, log,
        campus_duplicates={("9710035L", "Lycée Mireille Choisy"): "9710035L (Collège Mireille Choisy)",
                           "9711340E": "9711332W (Caméléon Bleu)"},
        combined_sites={"9711332W"},
    )
