"""Conditional Halpha comparisons, triggered by localized off-trace 2D emission.

This diagnostic never promotes a redshift, changes extraction recipes or writes
accepted products. A single-line Halpha hypothesis remains explicitly conditional.
"""
from datetime import datetime, timezone
from pathlib import Path
import json
import traceback

import numpy as np
from scipy.ndimage import gaussian_filter1d, median_filter
from scipy.signal import find_peaks

from .host_redshift import GROUPS, TERRESTRIAL_WINDOWS, fit_group, spatial_line_check
from .inventory import sha256
from .progress import progress


def line_hypotheses(extracted, fwhm):
    """Find Halpha hypotheses from the spectrum alone, without a catalogue prior.

    Masked bands cannot seed a hypothesis. Supplemental fits in those bands are
    labelled contaminated and NEVER enter the primary three-group redshift gate.
    """
    w, f, e = [np.asarray(extracted[k], float) for k in ('wave_vacuum', 'counts', 'sigma')]
    blocked = np.zeros(len(w), bool)
    for lo, hi in TERRESTRIAL_WINDOWS:
        blocked |= (w > lo) & (w < hi)
    good = np.isfinite(f) & np.isfinite(e) & (e > 0) & ~blocked
    if good.sum() < 100:
        return []
    filled = np.interp(w, w[good], f[good])
    error = np.interp(w, w[good], e[good])
    kernel = max(1., fwhm / 2.355 / np.median(np.diff(w)))
    significance = gaussian_filter1d((filled-median_filter(filled, size=61))/error, kernel)
    significance *= np.sqrt(2*np.sqrt(np.pi)*kernel)
    significance[~good] = 0
    peaks, _ = find_peaks(significance, height=5, prominence=3,
                         distance=max(2, int(fwhm/np.median(np.diff(w)))))
    masked_f, masked_e = f.copy(), e.copy()
    masked_f[blocked] = np.nan; masked_e[blocked] = np.nan
    candidates = []
    for peak in sorted(peaks, key=lambda p: significance[p], reverse=True)[:12]:
        z = w[peak]/6564.61-1
        if not -.003 <= z <= 1:
            continue
        ha = fit_group(w, masked_f, masked_e, z, 'Halpha_NII', fwhm)
        if ha is None or not ha['detected']:
            continue
        if any(abs(ha['z']-c['z_halpha_hypothesis']) < .0015 for c in candidates):
            continue
        z = ha['z']; groups = []; spatial_groups = []
        for name, (rests, _, _) in GROUPS.items():
            centres = np.asarray(rests)*(1+z)
            contaminated = any(np.any((centres+fwhm/2 > lo) & (centres-fwhm/2 < hi))
                               for lo, hi in TERRESTRIAL_WINDOWS)
            primary = fit_group(w, masked_f, masked_e, z, name, fwhm)
            supplemental = fit_group(w, f, e, z, name, fwhm) if contaminated else primary
            r = supplemental
            consistent = bool(r and abs(r['z']-z)*np.mean(rests) <= .35*fwhm)
            groups.append(dict(group=name, terrestrial_overlap=contaminated,
                primary_detected=bool(primary and primary['detected']),
                supplemental_only=contaminated, consistent_with_halpha=consistent,
                fit=None if r is None else {k: r[k] for k in (
                    'z','snr','delta_chi2','core_coverage','width_bound','fwhm_angstrom')},
                reason=('Sky/telluric exclusion overlaps the line core' if contaminated else
                        'Outside usable coverage' if r is None else
                        'Passes individual line gate' if primary and primary['detected'] else
                        'Below line significance gate or constrained by fit bounds')))
            # Weaker groups can support a provisional display, never acceptance.
            if consistent and r['snr'] >= 3 and r['delta_chi2'] >= 9 and not r['width_bound']:
                spatial_groups.append(r)
        spatial = spatial_line_check(extracted, dict(groups=spatial_groups,
            consistent_groups=[g['group'] for g in spatial_groups]), fwhm)
        candidates.append(dict(z_halpha_hypothesis=z, reference_frame='topocentric',
            line_identity='Conditional Halpha + [N II]; not a confirmed redshift',
            catalogue_prior_used=False, groups=groups, spatial=spatial,
            score=ha['snr'], accepted_redshift=None))
    return sorted(candidates, key=lambda c: c['score'], reverse=True)


def choose_geometry(extracted, candidate, *, width=8):
    """Equal boxcars at the trace and a distinct nearby line-emission peak.

    The line peak must lie at least one aperture width from the trace, have
    spatial SNR >=5, and be within the existing +/-20 pixel host search. Sky
    bands flank both apertures with a 25-pixel guard, preferring 30 pixels/side.
    """
    rows = candidate['spatial']['groups']
    ha = next((r for r in rows if r['group'] == 'Halpha_NII'), None)
    if ha is None or ha['snr'] < 5:
        raise ValueError('No significant localized Halpha-hypothesis emission in 2D')
    w = extracted['wave_vacuum']; centre_wave = 6564.61*(1+candidate['z_halpha_hypothesis'])
    on = abs(w-centre_wave) < 35
    # Legacy diagnostic coordinates are raw minus 99, NOT raw coordinates.
    x = np.asarray(extracted['spatial_pixel'])+99
    trace = float(np.median(extracted['trace'][on])+x[0])
    host = float(ha['peak_spatial_pixel']+99)
    if abs(host-trace) < width or abs(host-trace) > 20:
        raise ValueError('No distinct nearby host feature separated from the trace')
    transient = [int(round(trace))-(width-1)//2, int(round(trace))-(width-1)//2+width]
    nearby = [int(round(host))-(width-1)//2, int(round(host))-(width-1)//2+width]
    ordered = sorted([transient, nearby])
    if ordered[0][1] > ordered[1][0]:
        raise ValueError('Automatic apertures overlap')
    left_end, right_start = ordered[0][0]-25, ordered[1][1]+25
    left_width = min(30, left_end-int(x[0]))
    right_width = min(30, int(x[-1])+1-right_start)
    if min(left_width, right_width) < 15:
        raise ValueError('Insufficient bounded two-sided sky support')
    sky = [[left_end-left_width, left_end], [right_start, right_start+right_width]]
    # Reject extended line emission in the proposed background. A substantial
    # positive residual across either band is not sky even if it is off trace.
    profile = np.asarray(ha['line_profile'])
    baseline = profile[(x < sky[0][1]) | (x >= sky[1][0])]
    noise = 1.4826*np.median(abs(baseline-np.median(baseline)))
    for lo, hi in sky:
        band = profile[(x >= lo) & (x < hi)]
        if np.median(band) > 3*max(noise, 1e-12):
            raise ValueError('Localized line emission contaminates a proposed sky band')
    return dict(apertures_raw_half_open=[transient, nearby], sky_bands_raw_half_open=sky,
                trace_raw=trace, host_peak_raw=host,
                selection='Automatic 2D line peak around saved trace; not user-reviewed')


def _extract(arrays, apertures, sky):
    from .paired_apertures import extract_pair
    ordered = sorted(apertures)
    specs, cross, bg = extract_pair(arrays, ordered, sky)
    if apertures[0] != ordered[0]:
        specs.reverse()
    return specs, cross, bg


def compare_selected(arrays, geometry, redshift, lsf_fwhm, *, trials=150):
    """Propagate approximate shared-sky row covariance and test +/-2px shifts."""
    from .halpha_compare import fit_profile
    apertures = geometry['apertures_raw_half_open']; sky = geometry['sky_bands_raw_half_open']
    specs, cross, bg = _extract(arrays, apertures, sky)
    settings = dict(redshift=redshift, medium='air', lsf_fwhm=lsf_fwhm)
    fitted = [fit_profile(**s, **settings) for s in specs]
    fits, curves = [f[0] for f in fitted], [f[1] for f in fitted]
    if any(f['at_bound'] for f in fits):
        raise ValueError('Regional profile fit is constrained by a parameter bound')
    rng = np.random.default_rng(42); differences = []
    v1, v2 = [s['sigma']**2 for s in specs]
    for _ in range(trials):
        q1, q2 = rng.normal(size=(2, len(cross)))
        noise = (np.sqrt(v1)*q1, cross/np.sqrt(v1)*q1+np.sqrt(np.maximum(0, v2-cross**2/v1))*q2)
        try:
            ff = [fit_profile(**dict(s, flux=s['flux']+n), **settings)[0] for s,n in zip(specs,noise)]
            if not any(f['at_bound'] for f in ff):
                differences.append(ff[0]['observed_fwhm_kms']-ff[1]['observed_fwhm_kms'])
        except ValueError:
            pass
    if len(differences) < .8*trials:
        raise ValueError('Too few unconstrained noise-trial fits for a width interval')
    sensitivity = []
    for shift in (-2, 2):
        ap = [[a+shift, b+shift] for a,b in apertures]
        try:
            sp, _, _ = _extract(arrays, ap, sky)
            ff = [fit_profile(**s, **settings)[0] for s in sp]
            if any(f['at_bound'] for f in ff):
                raise ValueError('Aperture sensitivity fit at bound')
            sensitivity.append(dict(apertures=ap, widths_kms=[f['observed_fwhm_kms'] for f in ff]))
        except ValueError as exc:
            sensitivity.append(dict(apertures=ap, error=str(exc)))
    # Only observed widths are reported: nominal grism resolution is not an
    # exposure-specific LSF measurement and cannot establish intrinsic widths.
    for fit in fits:
        fit['intrinsic_fwhm_kms'] = None
    return dict(settings=settings, fits=fits,
        width_difference_kms=fits[0]['observed_fwhm_kms']-fits[1]['observed_fwhm_kms'],
        correlated_noise_trials=len(differences),
        width_difference_noise_interval_kms=np.percentile(differences,[16,50,84]).tolist(),
        aperture_sensitivity=sensitivity), specs, cross, bg, curves


def run_comparison(root, night, record, arrays, extracted, fwhm):
    """Persist every attempt, including skips/failures; unchanged inputs required."""
    root = Path(root).resolve()
    if root.parent.name != night:
        raise ValueError('Comparison must belong to the requested observing night')
    directory = root/'diagnostics'/('host-comparison-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ'))
    directory.mkdir(parents=True, exist_ok=False)
    result = dict(schema='efospec-host-comparison/1', night=night, object=record['object'],
        created_utc=datetime.now(timezone.utc).isoformat(), status='running',
        primary_redshift_status=record['spectral']['status'], accepted_redshift_changed=False,
        wavelength_validated=record['spectral'].get('wavelength_validated', False),
        minimum_accepted_redshift_groups=3,
        code_sha256={str(Path(__file__).with_name(name)):sha256(Path(__file__).with_name(name))
            for name in ('host_comparison.py','host_comparison_plots.py','host_redshift.py',
                         'paired_apertures.py','halpha_compare.py','local_sky.py')},
        limitations=['Conditional line identity and automatic apertures require review',
            'Common-width Halpha/[N II] model, not broad-component detection or deblending',
            'Row-local shared-sky covariance only; B-spline inter-row covariance and background systematics omitted',
            'Seeing, spatial illumination and instrumental LSF systematics not calibrated'])
    result.update({k: record[k] for key in ('raw','product','images') for k in (key,key+'_sha256')})
    def save():
        (directory/'result.json').write_text(json.dumps(result, indent=2, allow_nan=False)+'\n')
    save()
    progress(record['object']+': checking 2D host emission before Halpha comparison')
    try:
        for key in ('raw','product','images'):
            if sha256(Path(record[key])) != record[key+'_sha256']:
                raise ValueError('Comparison input changed: '+key)
        candidates = line_hypotheses(extracted, fwhm)
        result['line_hypotheses'] = candidates
        if not candidates:
            result.update(status='skipped_no_host_feature', reason='No usable Halpha-hypothesis line system')
        elif len(candidates)>1 and candidates[1]['score'] >= .7*candidates[0]['score']:
            result.update(status='skipped_ambiguous_line_identity', reason='Multiple comparable Halpha hypotheses')
        else:
            result['line_evidence'] = candidates[0]
            try:
                geometry = choose_geometry(extracted, candidates[0])
            except ValueError as exc:
                result.update(status='skipped_no_host_feature', reason=str(exc))
            else:
                result.update(geometry)
                result.update(background_degree=1, background_engine='bounded PypeIt B-spline x Legendre',
                    covariance_scope=result['limitations'][2],
                    redshift_assumption='Spectrum-only conditional Halpha hypothesis; no NED prior',
                    lsf_basis='Nominal grism FWHM; intrinsic widths intentionally withheld')
                work = dict(arrays, raw_spatial_origin=int(arrays['spatial_origin'])+99)
                progress(record['object']+f': nearby 2D feature found; apertures {geometry["apertures_raw_half_open"]}; fitting bounded two-sided sky')
                metrics, specs, cross, bg, curves = compare_selected(work, geometry,
                    candidates[0]['z_halpha_hypothesis'], fwhm)
                result.update(metrics, status='provisional_comparison')
                progress(record['object']+': observed widths '+
                    ' / '.join(f'{f["observed_fwhm_kms"]:.1f} +/- {f["sigma_fwhm_kms"]:.1f} km/s' for f in metrics['fits'])+
                    f'; difference {metrics["width_difference_kms"]:.1f} km/s; approximate noise interval '+
                    str(metrics['width_difference_noise_interval_kms'])+'; provisional, no broad-component claim')
                progress(record['object']+': aperture sensitivity '+json.dumps(metrics['aperture_sensitivity']))
                for label,spec in zip(('transient','nearby_host'),specs):
                    np.savez_compressed(directory/(label+'.npz'), **spec)
                np.savez_compressed(directory/'shared-background.npz', cross_covariance=cross, background=bg)
                from .host_comparison_plots import plot_comparison
                plot_comparison(work, result, bg, curves, directory)
                result['artifact_sha256'] = {p.name: sha256(p) for p in directory.iterdir() if p.suffix in ('.npz','.png','.pdf','.jpg')}
        for key in ('raw','product','images'):
            if sha256(Path(record[key])) != record[key+'_sha256']:
                raise ValueError('Comparison input changed during diagnostic: '+key)
    except Exception as exc:
        result.update(status='failed', reason=str(exc))
        (directory/'error.log').write_text(traceback.format_exc())
    save()
    progress(record['object']+': '+result['status']+'; '+result.get('reason','')+'; saved '+str(directory/'result.json'))
    return dict(path=str(directory/'result.json'), sha256=sha256(directory/'result.json'), status=result['status'])
