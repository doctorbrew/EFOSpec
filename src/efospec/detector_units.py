"""ESO detector conversion cards and the numerical scale of saved products."""
import json
from pathlib import Path
import numpy as np


def gain_e_per_adu(header):
    """CONAD is e-/ADU; ESO GAIN is its inverse (ADU/e-).

    Prefer the directly tabulated conversion. The 2% consistency tolerance
    accommodates two-decimal header rounding (0.91 * 1.10 = 1.001).
    Missing CONAD permits inversion; an invalid present card never does.
    """
    def positive(key):
        value=float(header[key])
        if not np.isfinite(value) or value<=0:raise ValueError(f'invalid {key}')
        return value
    inverse=positive('ESO DET OUT1 GAIN') if header.get('ESO DET OUT1 GAIN') is not None else None
    if header.get('ESO DET OUT1 CONAD') is not None:
        gain=positive('ESO DET OUT1 CONAD')
        if inverse is not None and abs(gain*inverse-1.)>.02:
            raise ValueError('inconsistent ESO GAIN (ADU/e-) and CONAD (e-/ADU)')
        return gain
    if inverse is None:raise ValueError('missing ESO detector conversion')
    return 1./inverse


def response_count_gain(path):
    """Recover the count scale used to build a response, including old revisions."""
    from astropy.io import fits
    path=Path(path);header=fits.getheader(path)
    if 'GAINEPAD' in header:return float(header['GAINEPAD'])
    # Responses predating explicit provenance used the inverse ESO GAIN card
    # directly. Do not silently reinterpret those saved numerical zeropoints.
    record=json.loads(path.with_suffix('.json').read_text())
    return float(fits.getheader(record['standard_raw'])['ESO DET OUT1 GAIN'])


def require_matching_response_gain(path, gain):
    recorded=response_count_gain(path)
    if not np.isfinite(recorded) or recorded<=0 or not np.isclose(recorded,gain,rtol=1e-8,atol=0):
        raise ValueError('response and extraction use different detector gain conventions; rebuild the standard response from raw inputs')
