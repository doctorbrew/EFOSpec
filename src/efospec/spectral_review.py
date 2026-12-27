"""Offline context for unmodified EFOSpec flux products."""

import numpy as np

from .coadd import read_flux
from .lightcurves import snapshot
from .public_photometry import separation
from .synthetic_photometry import synthetic_ab
from .telluric_model import BANDS


def photometry(page, name):
    try:
        saved = snapshot(page, name)
        return saved[0] if saved else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def centroid(page, name):
    data = photometry(page, name)
    center = data.get('median_icrs')
    if not center:
        return ''
    offset = separation(*center, data['ra_deg'], data['dec_deg'])
    return (
        f'<p class="public-centroid">Public ZTF median (Fink, ICRS) '
        f'{center[0]:.7f}°, {center[1]:.7f}° · {offset:.2f}″ from the OB target. '
        'Check the acquisition independently. This offset does not measure slit placement.</p>'
    )


def comparison(page, name, header, wave, flux, valid):
    data = photometry(page, name)
    mjd = float(header['MJD-OBS']) + float(header.get('EXPTIME', 0)) / 172800
    rows = []
    for band in 'gr':
        mag = synthetic_ab(wave, flux, valid, band)
        text = f'{mag:.3f}' if mag is not None else 'Unavailable (coverage, flags or flux)'
        points = [
            p
            for p in data.get('points', [])
            if p['survey'] == 'ztf'
            and p['band'] == band
            and p['flux_ujy'] is not None
            and abs(p['mjd_utc'] - mjd) <= 1
        ]
        cells = []
        for kind in ('forced', 'detection'):
            sample = [p for p in points if p['kind'] == kind]
            if not sample:
                cells.append('—')
                continue
            p = min(sample, key=lambda r: abs(r['mjd_utc'] - mjd))
            f = p['flux_ujy']
            ab = f' ({23.9-2.5*np.log10(f):.2f} AB)' if f > 0 else ''
            cells.append(f"{f:.2f} ± {p['error_ujy']:.2f} µJy{ab} · {p['mjd_utc']-mjd:+.3f} d")
        rows.append(f'<tr><th>{band}</th><td>{text}</td><td>{cells[0]}</td><td>{cells[1]}</td></tr>')
    return (
        '<details class="synthetic-review"><summary>Synthetic ZTF g/r and nearby photometry</summary>'
        '<p>Full SVO Palomar/ZTF photon responses. Spectrum includes slit and host effects. '
        'ZTF measures difference flux within ±1 day of exposure midpoint. No rescaling applied.</p>'
        '<div class="table-wrap"><table><thead><tr><th>Band</th><th>Spectrum AB</th>'
        '<th>Forced</th><th>Alert</th></tr></thead><tbody>'
        + ''.join(rows)
        + '</tbody></table></div></details>'
    )


def diagnostics(page, name, product):
    try:
        h, w, f, _, good = read_flux(product)
        if h.get('OBJECT') != name:
            raise ValueError('Target mismatch')
        table = comparison(page, name, h, w, f, good)
        bands = []
        for band, (lo, hi) in BANDS.items():
            inside = (w >= lo) & (w <= hi)
            count = int((inside & good).sum())
            coverage = (
                f'{count}/{inside.sum()} unflagged' if w[0] <= lo and w[-1] >= hi else 'incomplete coverage'
            )
            bands.append(f'<li>{band.replace("_"," ")} · {lo:.0f}–{hi:.0f} Å · {coverage}</li>')
        return (
            table + '<div class="atmosphere-review"><strong>Atmospheric bands · air wavelengths</strong>'
            '<ul>'
            + ''.join(bands)
            + '</ul>Coverage only. No telluric correction or residual shift applied.</div>'
        )
    except (OSError, TypeError, ValueError, IndexError, KeyError):
        return '<p class="atmosphere-review">Band checks unavailable for this product.</p>'
