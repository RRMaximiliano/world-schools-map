"""AEFE school locations in Comores."""
from registers import _aefe

COUNTRY = 'Comores'
META = _aefe.metadata(
    'km_aefe', 'COM', COUNTRY,
    'One accredited French school in Moroni. Agreement status does not establish management.',
)
BBOX = (43.0, 44.7, -12.6, -11.2)
SCHOOLS = {
    'Lycée français international Henri-Matisse': ('3970001U', 'multiple', 'Not recorded'),
}


def fetch(refresh):
    _aefe.fetch(META, refresh)


def build(log):
    return _aefe.build(META, COUNTRY, BBOX, SCHOOLS, log)
