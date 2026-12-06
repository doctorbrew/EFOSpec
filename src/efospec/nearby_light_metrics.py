"""Conditional continuum and fixed-window line measurements for nearby light."""
import numpy as np

# Vacuum rest wavelengths; window/sideband offsets in observed vacuum Angstrom.
LINES = {
    'Hbeta': (4862.68, 22., [(-70., -35.), (35., 70.)]),
    'OIII5007': (5008.240, 22., [(-130., -90.), (45., 90.)]),
    'Halpha_NII': (6564.614, 80., [(-180., -110.), (110., 180.)]),
}


def line_measurement(s, redshift, definition):
    rest, half, sidebands = definition
    centre = rest*(1+redshift)
    w, f, e = s['wave_vacuum'], s['flux'], s['flux_sigma']
    valid = s['valid_flux'] & np.isfinite(f) & np.isfinite(e) & (e > 0)
    on = abs(w-centre) <= half
    off = np.zeros(len(w), bool)
    side_counts = []
    for lo, hi in sidebands:
        side = (w >= centre+lo) & (w <= centre+hi) & valid
        side_counts.append(int(side.sum()))
        off |= side
    use = on & valid
    window_in_range = bool(w[0] <= centre-half and w[-1] >= centre+half)
    coverage = float(use.sum()/on.sum()) if on.any() else 0.
    result = dict(centre_vacuum_A=centre, half_width_vacuum_A=half, coverage_fraction=coverage,
                  full_window_in_range=window_in_range, sideband_valid_bins=side_counts, status='unavailable')
    if use.sum() < 3 or min(side_counts) < 3:
        return result
    X = np.column_stack([np.ones(len(w)), (w-centre)/100.])
    weight = 1/e[off]**2
    try:
        cov = np.linalg.inv(X[off].T@(weight[:, None]*X[off]))
    except np.linalg.LinAlgError:
        return result
    beta = cov@(X[off].T@(weight*f[off]))
    widths = np.gradient(s['wave_air'])[use]
    q = (X[use]*widths[:, None]).sum(axis=0)
    area = float(np.sum((f[use]-X[use]@beta)*widths))
    variance = float(np.sum((e[use]*widths)**2)+q@cov@q)
    error = np.sqrt(variance)
    continuum = float(beta[0])
    complete = window_in_range and bool(np.all(valid[on]))
    ew = area/continuum if complete and continuum > 0 else None
    # Line area and continuum are correlated through the local linear fit.
    ew_var = (variance/continuum**2 + area**2*cov[0, 0]/continuum**4
              + 2*area*(q@cov[:, 0])/continuum**3) if ew is not None else None
    result.update(status='complete' if complete else 'partial', measured_flux=area,
        random_error=float(error), random_snr=area/float(error), continuum_at_line=continuum,
        observed_equivalent_width_air_A=ew,
        equivalent_width_random_error_A=float(np.sqrt(max(0., ew_var))) if ew_var is not None else None)
    return result


def compare(spectra, config):
    main = spectra['main']
    common = np.logical_and.reduce([s['valid_flux'] & np.isfinite(s['flux'])
        & np.isfinite(s['flux_sigma']) & (s['flux_sigma'] > 0) for s in spectra.values()])
    band = common & (main['wave_air'] > config['continuum'][0]) & (main['wave_air'] < config['continuum'][1])
    for lo, hi in config['exclude']:
        band &= ~((main['wave_air'] > lo) & (main['wave_air'] < hi))
    n = int(band.sum())
    reference = float(np.mean(main['flux'][band])) if n else None
    result = {}
    for name, s in spectra.items():
        mean = float(np.mean(s['flux'][band])) if n else None
        error = float(np.sqrt(np.sum(s['flux_sigma'][band]**2))/n) if n else None
        result[name] = dict(offset_pixels=s['offset_pixels'], median_trace_raw=float(np.median(s['trace_raw'])),
            valid_count_bins=int(s['valid_counts'].sum()), valid_flux_bins=int(s['valid_flux'].sum()),
            continuum_common_bins=n, continuum_mean_flux=mean, continuum_mean_random_error=error,
            continuum_fraction_of_main=mean/reference if n and reference > 0 else None,
            median_pixel_snr=float(np.median(s['flux'][band]/s['flux_sigma'][band])) if n else None,
            lines={name: line_measurement(s, config['redshift'], definition) for name, definition in LINES.items()}
                  if config['redshift'] is not None else {})
    return result
