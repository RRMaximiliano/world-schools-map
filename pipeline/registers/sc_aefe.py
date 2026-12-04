"""AEFE school locations in Seychelles."""
from registers import _aefe

COUNTRY = 'Seychelles'
META = _aefe.metadata(
    'sc_aefe', 'SYC', COUNTRY,
    'One accredited French school in Victoria. Agreement status does not establish management.',
)
BBOX = (45.8, 57, -10.5, -3.5)
SCHOOLS = {
    'École française des Seychelles': ('3980001N', 'multiple', 'Not recorded'),
}


def fetch(refresh):
    _aefe.fetch(META, refresh)


def build(log):
    return _aefe.build(META, COUNTRY, BBOX, SCHOOLS, log)
