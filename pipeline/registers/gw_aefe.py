"""AEFE school locations in Guinée-Bissau."""
from registers import _aefe

COUNTRY = 'Guinée-Bissau'
META = _aefe.metadata(
    'gw_aefe', 'GNB', COUNTRY,
    'One accredited French school in Bissau. The June 2026 decree lists accredited primary grades.',
)
BBOX = (-16.9, -13.5, 10.75, 12.8)
SCHOOLS = {
    'Lycée français international de Bissau': ('3920002X', 'primary', 'Not recorded'),
}


def fetch(refresh):
    _aefe.fetch(META, refresh)


def build(log):
    return _aefe.build(META, COUNTRY, BBOX, SCHOOLS, log)
