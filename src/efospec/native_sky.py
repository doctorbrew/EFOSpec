"""Independent sky-line validation of a native arc wavelength solution."""
import numpy as np
from scipy.optimize import curve_fit
from .sky_quality import line_quality, line_failure_message


class SkyValidationError(ValueError):
    code='wavelength_validation_failed'

    def __init__(self,message,lines):
        super().__init__(message)
        self.diagnostics={'lines':lines,'held_out_6363_pass':False}


def exposure_flexure(data, waveair, *, required, **options):
    """Try the same sky check on standards; only measured success permits a shift.

    Insufficient standard sky retains the arc grid and the actual failed check.
    Unexpected errors propagate. Sky validation does not measure point-source
    miscentring across the slit or a stellar radial velocity.
    """
    try:
        shift, record = measure_flexure(data, waveair, **options)
    except SkyValidationError as exc:
        if required:
            raise
        return 0., dict(exc.diagnostics, status='unvalidated', shift_angstrom=0.,
            applied_shift_angstrom=None, validation_error=str(exc),
            validation_policy=options.get('validation_policy','three-line'),
            warnings=[dict(code='standard_sky_unvalidated',message='Standard retains arc wavelengths: '+str(exc))],
            policy='raw_arc_only; standard sky check attempted and failed')
    return shift, dict(record, status='validated_sky', applied_shift_angstrom=shift)


def wavelength_accepted(record):
    """Recheck the evidence for the explicitly recorded wavelength policy."""
    if (record.get('counts_only') or 'red_holdout' in record) and not _red_agreement(record, record.get('shift_angstrom', np.nan)):
        return False
    if record.get('validation_policy')=='full-spectrum':
        from .sky_comparison import quality_passed,validation_warnings,covered_validation_warnings
        before=record.get('full_sky',{});after=record.get('corrected_full_sky',{})
        if record.get('quality_policy') in {'full-sky-v2','full-sky-v3'}:
            check=covered_validation_warnings if record['quality_policy']=='full-sky-v3' else validation_warnings
            return bool(record.get('validation_passed') is True
                and check(before,after) is not None
                and np.isclose(record.get('shift_angstrom',np.nan),before['ranges'][0]['approximate_shift_angstrom'],atol=1e-8,rtol=0))
        return bool(record.get('validation_passed') is True and record.get('quality_policy')=='full-sky-v1' and quality_passed(before) and quality_passed(after)
            and np.isclose(record.get('shift_angstrom',np.nan),before['ranges'][0]['approximate_shift_angstrom'],atol=1e-8,rtol=0)
            and max(abs(r['approximate_shift_angstrom']) for r in after['ranges'])<=1.5)
    if record.get('validation_policy') not in {None, 'three-line', 'two-anchor'}:
        return False
    if record.get('validation_policy') != 'two-anchor':
        return record.get('held_out_6363_pass') is True
    lines = record.get('lines', [])
    if len(lines) < 2 or not record.get('validation_passed'):
        return False
    for line, rest in zip(lines[:2], (5577.338, 6300.304)):
        if (line.get('rest_air_angstrom') != rest or line_failure_message(line)
                or not np.isfinite([line['peak_snr'], line['measured_air_angstrom']]).all()):
            return False
    offsets = np.array([line['offset_angstrom'] for line in lines[:2]])
    shift = record.get('shift_angstrom', np.nan)
    return bool(np.all(np.isfinite(offsets)) and abs(offsets[0]-offsets[1]) <= 3
                and abs(shift) <= 20 and np.isclose(shift, offsets.mean(), atol=1e-8, rtol=0))


def measure_flexure(data, waveair, *, validation_policy='three-line', **options):
    """Explicit two-anchor acceptance keeps the independent line diagnostic."""
    if validation_policy=='full-spectrum':
        from .sky_comparison import measure_validated
        good=options.get('good_pixels')
        shift,record=measure_validated(data,waveair,np.ones_like(data,dtype=bool) if good is None else good)
        corrected=np.asarray(waveair)+shift
        rest=np.array([5577.338,6300.304,6363.776])
        missing=rest[(rest<np.nanmin(corrected)) | (rest>np.nanmax(corrected))]
        if len(missing):
            record['individual_line_check']=dict(status='not_covered',
                missing_rest_air_angstrom=missing.tolist(),held_out_6363_pass=False,
                note='Optical isolated-line diagnostic is outside the recorded wavelength range; full-spectrum and covered regional checks apply.')
            return shift,record
        # The isolated-line test remains visible, but never vetoes a passing
        # full-spectrum and regional check. Evaluate on the corrected grid.
        try:
            _,lines=_measure_three_lines(data,waveair+shift,**options)
            record['individual_line_check']=lines
        except SkyValidationError as exc:
            record['individual_line_check']=dict(exc.diagnostics,error=str(exc))
            record['warnings'].append(dict(code='individual_sky_line_disagreement',
                message='Full-spectrum sky validation passed; individual-line diagnostic: '+str(exc)))
        return shift,record
    if validation_policy not in {'three-line', 'two-anchor'}:
        raise ValueError('unknown sky validation policy')
    try:
        shift, record = _measure_three_lines(data, waveair, **options)
    except SkyValidationError as exc:
        if validation_policy != 'two-anchor':
            raise
        lines = exc.diagnostics['lines']
        shift = float(np.mean([line['offset_angstrom'] for line in lines[:2]])) if len(lines)>=2 else np.nan
        record = dict(exc.diagnostics, validation_policy=validation_policy,
                      validation_passed=True, shift_angstrom=shift)
        if not wavelength_accepted(record):
            raise
        for line in lines:
            line['residual_after_shift_angstrom'] = line['measured_air_angstrom']+shift-line['rest_air_angstrom']
        record.update(diagnostic_6363_error=str(exc),
                      held_out_6363_residual_angstrom=lines[2]['residual_after_shift_angstrom'] if len(lines)>2 else None)
    record.update(validation_policy=validation_policy, validation_passed=True,
                  policy=('5577/6300 quality and agreement required; 6363 diagnostic only'
                          if validation_policy=='two-anchor' else record['policy']))
    return shift, record


def _measure_three_lines(data,waveair, *, slit_width_pixels=None, good_pixels=None):
    """Two offset anchors, then a genuinely isolated 6363-A validation window."""
    data,waveair=np.asarray(data,float),np.asarray(waveair,float)
    if data.ndim!=2 or data.shape!=waveair.shape or data.shape[1]<40:
        raise ValueError('sky validation requires a two-dimensional long-slit window')
    if good_pixels is not None:
        if np.shape(good_pixels)!=data.shape:raise ValueError('sky mask must match the calibrated pixels')
        data=np.where(good_pixels,data,np.nan)
    wave=waveair[:,waveair.shape[1]//2]
    if not np.all(np.diff(waveair,axis=0)>0):raise ValueError('sky wavelength map must increase')
    columns=np.arange(10,data.shape[1]-10)
    samples=np.array([np.interp(wave,waveair[:,col],data[:,col]) for col in columns])
    # Use every spatial sample and reject source/CR contamination before
    # averaging. Subsampling one column in three discarded measurable sky S/N.
    from astropy.stats import sigma_clip
    clipped=sigma_clip(np.asarray(samples),sigma=3.,maxiters=5,axis=0,cenfunc='median',stdfunc='mad_std')
    sky=np.asarray(np.ma.mean(clipped,axis=0).filled(np.nan))
    sky[np.ma.count(clipped,axis=0)<20]=np.nan
    def gaussian(w,a,center,sigma,b,slope):
        return a*np.exp(-.5*((w-center)/sigma)**2)+b+slope*(w-center)
    if slit_width_pixels is not None and (not np.isfinite(slit_width_pixels) or slit_width_pixels<=0):
        raise ValueError('projected slit width must be positive detector pixels')
    lines=[];shift=0.
    for rest in (5577.338,6300.304,6363.776):
        expected=rest-shift
        dispersion=float(np.median(np.diff(wave)))
        projected_width = float(slit_width_pixels*dispersion) if slit_width_pixels is not None else None
        # A resolved, slit-filled 6363 line needs continuum on both sides of
        # its projected profile. The old 28-A window left five free parameters
        # constrained by only nine samples for a 35-A projected slit.
        half_window=(min(48.,max(28.,projected_width/2+4*dispersion))
                     if projected_width is not None and rest==6363.776 else
                     (45. if slit_width_pixels is not None else 28.))
        neighbour_guard=((6300.304+6363.776)/2-shift
                         if rest==6363.776 else -np.inf)
        keep=(abs(wave-expected)<half_window)&(wave>neighbour_guard)&np.isfinite(sky)
        w,f=wave[keep],sky[keep]
        if len(w)<9:raise SkyValidationError(f'insufficient spectral coverage for sky line {rest:g}',lines)
        base=float(np.median(np.r_[f[:2],f[-2:]]))
        if projected_width is not None:
            from scipy.special import erf
            def profile(w,a,center,sigma,b,slope):
                return a*.5*(erf((w-center+projected_width/2)/(np.sqrt(2)*sigma))
                             -erf((w-center-projected_width/2)/(np.sqrt(2)*sigma)))+b+slope*(w-center)
            sigma_min,sigma_guess=.5,3.
        else:
            profile=gaussian; sigma_min,sigma_guess=3.,7.5
        guess=[max(float(f.max()-base),1.),float(np.clip(w[f.argmax()],expected-19,expected+19)),sigma_guess,base,0.]
        try:
            p,cov=curve_fit(profile,w,f,p0=guess,bounds=([0,expected-20,sigma_min,-np.inf,-np.inf],
                    [np.inf,expected+20,14,np.inf,np.inf]),maxfev=10000)
        except (RuntimeError,ValueError) as exc:
            raise SkyValidationError(f'cannot fit isolated sky line {rest:g}',lines) from exc
        residual=f-profile(w,*p)
        noise=max(1.4826*np.median(abs(residual-np.median(residual))),1e-6)
        snr=float(p[0]/noise);error=float(np.sqrt(max(cov[1,1],0)))
        formal=np.sqrt(np.maximum(np.diag(cov),0.))
        centroid_slope_correlation=(float(cov[1,4]/(formal[1]*formal[4]))
                                    if formal[1]>0 and formal[4]>0 else None)
        lines.append(dict(rest_air_angstrom=rest,measured_air_angstrom=float(p[1]),
            offset_angstrom=float(rest-p[1]),peak_snr=snr,sigma_angstrom=float(p[2]),
            centroid_error_angstrom=error if np.isfinite(error) else None,
            amplitude_formal_error_electron=float(formal[0]) if np.isfinite(formal[0]) else None,
            centroid_slope_correlation=centroid_slope_correlation,
            profile='uniform_slit_convolved_gaussian' if projected_width is not None else 'gaussian',
            projected_slit_width_angstrom=projected_width, fit_half_window_angstrom=half_window,
            neighbour_guard_air_angstrom=neighbour_guard if np.isfinite(neighbour_guard) else None,
            fit_samples={'wave_air':w.tolist(),'sky_electron':f.tolist(),'model_electron':profile(w,*p).tolist()}))
        lines[-1]['quality'] = line_quality(lines[-1])
        failure = line_failure_message(lines[-1])
        if failure:
            raise SkyValidationError(failure,lines)
        if rest==6300.304:
            if abs(lines[0]['offset_angstrom']-lines[1]['offset_angstrom'])>3:
                raise SkyValidationError('native sky anchors disagree by more than 3 A',lines)
            shift=float(np.mean([line['offset_angstrom'] for line in lines]))
            if abs(shift)>20:raise SkyValidationError('native sky shift exceeds 20 A',lines)
    for line in lines:line['residual_after_shift_angstrom']=line['measured_air_angstrom']+shift-line['rest_air_angstrom']
    residual=lines[2]['residual_after_shift_angstrom']
    if abs(residual)>3:raise SkyValidationError(f'independent 6363-A residual is {residual:.2f} A',lines)
    return shift,dict(shift_angstrom=shift,lines=lines,held_out_6363_residual_angstrom=residual,
                      held_out_6363_pass=True,policy='isolated 5577/6300 fits and held-out 6363 validation',
                      spatial_estimator='3-sigma clipped mean of all interior columns',
                      spatial_samples=int(len(columns)))


def _red_agreement(record, shift):
    consistency = record.get('band_consistency', {})
    bands = consistency.get('bands', [])
    return (consistency.get('status') == 'consistent' and len(bands) == 2
            and all(row.get('status') == 'measured'
                    and abs(row.get('shift_angstrom', np.nan) - shift) <= 3.
                    for row in [record.get('correlation', {}), *bands])
            and abs(bands[0]['shift_angstrom'] - bands[1]['shift_angstrom']) <= 3.)


RED_HOLDOUT = (9100., 9750.)  # Air Angstroms, beyond the 9000 A vacuum fit limit.


def _red_holdout(data, corrected, good, width):
    """Measure residuals on withheld wavelengths on each side of the source."""
    from astropy.stats import sigma_clip
    from pypeit import PypeItError
    from .reduction_checks import correlate_sky
    mid = data.shape[1]//2
    wave = corrected[:, mid]
    lo, hi = RED_HOLDOUT
    if (not np.isfinite(wave).all() or not np.all(np.diff(wave) > 0)
            or wave[0] > lo or wave[-1] < hi):
        return dict(error='Incomplete red holdout coverage')
    rows = (wave >= lo) & (wave <= hi)
    sides = []
    for side, columns in [('left', range(mid)), ('right', range(mid+1, data.shape[1]))]:
        samples = [np.interp(wave[rows], corrected[:, i],
                             np.where(good[:, i], data[:, i], np.nan), left=np.nan, right=np.nan)
                   for i in columns if good[:, i].any()]
        if len(samples) < 20:
            return dict(error='Insufficient independent sky columns', side=side)
        clipped = sigma_clip(np.asarray(samples), axis=0, cenfunc='median', stdfunc='mad_std')
        sky = clipped.mean(axis=0).filled(np.nan)
        sky[clipped.count(axis=0) < 20] = np.nan
        try:
            check, _ = correlate_sky(wave[rows], sky, wavelength_range=RED_HOLDOUT,
                                     fwhm_angstrom=width)
        except (ValueError, RuntimeError, OSError, PypeItError) as exc:
            return dict(error=str(exc), side=side)
        check.update(side=side, coverage_fraction=float(np.isfinite(sky).mean()),
                     approximate_shift_angstrom=check['shift_angstrom'])
        sides.append(check)
    return dict(range_air_angstrom=list(RED_HOLDOUT), sides=sides)


def red_flux_eligible(sky):
    """Recheck the original shift and both withheld residuals before flux export."""
    from .sky_comparison import range_quality_passed
    holdout = sky.get('red_holdout', {})
    sides = holdout.get('sides', [])
    if (sky.get('validation_policy') != 'full-spectrum' or sky.get('quality_policy') != 'full-sky-v3'
            or sky.get('status') != 'validated_sky' or not wavelength_accepted(sky)
            or sky.get('applied_shift_angstrom') != sky.get('shift_angstrom')
            or holdout.get('range_air_angstrom') != list(RED_HOLDOUT)
            or [s.get('side') for s in sides] != ['left', 'right']):
        return False
    for stage in ('full_sky', 'corrected_full_sky'):
        bounds = sky[stage]['ranges'][0].get('range_vacuum_angstrom', [])
        if len(bounds) != 2 or not bounds[0] < bounds[1] <= 9000.:
            return False
    for side in sides:
        limits = side.get('range_air_angstrom', [])
        if (len(limits) != 2 or not RED_HOLDOUT[0] <= limits[0] < limits[1] <= RED_HOLDOUT[1]
                or limits[1]-limits[0] < .9 * (RED_HOLDOUT[1]-RED_HOLDOUT[0])
                or not range_quality_passed(side)
                or side.get('shift_angstrom') != side['approximate_shift_angstrom']
                or abs(side['shift_angstrom']) > 1.5):
            return False
    return True


def red_counts_flexure(data, waveair, good, diagnostic, *, arc_fwhm_angstrom=None):
    """Apply a corroborated Gr16 shift once, then test unused sky for provisional flux."""
    try:
        shift, fit = exposure_flexure(data, waveair, required=True, good_pixels=good,
                                       validation_policy='full-spectrum')
    except SkyValidationError as exc:
        return 0., dict(diagnostic, validation_error=str(exc), attempted_sky=exc.diagnostics)
    if not wavelength_accepted(fit) or not _red_agreement(diagnostic, shift):
        return 0., dict(diagnostic, validation_error='Red sky estimates do not corroborate the full fit',
                        attempted_sky=fit)
    record = dict(fit, review_file=diagnostic['review_file'], correlation=diagnostic['correlation'],
                  band_consistency=diagnostic['band_consistency'], counts_only=True)
    if arc_fwhm_angstrom is not None and np.isfinite(arc_fwhm_angstrom) and arc_fwhm_angstrom > 0:
        record['red_holdout'] = _red_holdout(data, waveair+shift, good, arc_fwhm_angstrom)
        record['counts_only'] = not red_flux_eligible(record)
    return shift, record
