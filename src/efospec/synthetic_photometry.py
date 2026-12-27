"""Synthetic AB magnitudes with the packaged SVO ZTF photon responses."""

from functools import lru_cache
import json
from pathlib import Path

from astropy import units as u
from astropy.constants import c
import numpy as np
from scipy.integrate import trapezoid

from .inventory import sha256


@lru_cache(maxsize=1)
def responses():
    path = Path(__file__).parent / 'assets/ztf.json'
    if sha256(path) != 'e1d28b74292bd8b6de2e0137b9617b1ba9b0d7121ea570f85765dd9a286d2f2a':
        raise ValueError('Changed ZTF responses')
    profiles = {}
    for band, profile in json.loads(path.read_text()).items():
        x, y = np.array(profile['response']).T
        if (
            profile['filter_id'] != 'Palomar/ZTF.' + band
            or profile['unit'] != 'Angstrom'
            or profile['detector'] != 'photon'
            or not np.isfinite(x + y).all()
            or np.any(np.diff(x) <= 0)
            or np.any(y < 0)
            or max(y) <= 0
        ):
            raise ValueError('Invalid ZTF response')
        profiles[band] = x, y
    return profiles


def synthetic_ab(wave, flux, valid, band):
    """Photon-weighted mean f_nu, no extrapolated or masked interpolation."""
    x, response = responses()[band]
    if wave[0] > x[0] or wave[-1] < x[-1]:
        return None
    left = np.searchsorted(wave, x[0], side='right') - 1
    right = np.searchsorted(wave, x[-1])
    if not valid[left : right + 1].all():
        return None
    grid = np.union1d(x, wave[(wave > x[0]) & (wave < x[-1])])
    t = np.interp(grid, x, response)
    f = np.interp(grid, wave, flux)
    avg = trapezoid(f * t * grid, grid) / (c.to_value(u.AA / u.s) * trapezoid(t / grid, grid))
    if not np.isfinite(avg) or avg <= 0:
        return None
    return (avg * u.erg / u.s / u.cm**2 / u.Hz).to_value(u.ABmag)
