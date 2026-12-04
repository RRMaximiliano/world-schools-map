"""AEFE school locations in Laos."""
from registers import _aefe

COUNTRY = 'Laos'
META = _aefe.metadata(
    'la_aefe', 'LAO', COUNTRY,
    'Two accredited French schools. Partnership and agreement labels are not management fields.',
)
BBOX = (100.0, 108.0, 13.8, 22.6)
SCHOOLS = {
    'École francophone de Luang Prabang': ('2410005W', 'primary', 'Not recorded'),
    'Lycée français international de Vientiane Josué-Hoffet': ('2410003U', 'multiple', 'Not recorded'),
}


def fetch(refresh):
    _aefe.fetch(META, refresh)


def build(log):
    return _aefe.build(META, COUNTRY, BBOX, SCHOOLS, log)
