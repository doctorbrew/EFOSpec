"""Full-spectrum PypeIt sky diagnostics and explicit quality-gated acceptance."""
from pathlib import Path
import numpy as np


def compare(data, waveair, good, *, ranges=((5200.,9000.),(5200.,6800.),(6800.,7900.),(7900.,9000.)),
            coverage_aware=False, regional_boundaries=None):
    from astropy import units as u
    from astropy.stats import sigma_clip
    from pypeit.core.wave import airtovac
    from pypeit.core.flexure import spec_flex_shift
    from pypeit.onespec import OneSpec
    from pypeit import dataPaths, PypeItError
    from .inventory import sha256
    if data.shape!=waveair.shape or good.shape!=data.shape or data.ndim!=2:
        raise ValueError('Sky comparison arrays must share a two-dimensional grid')
    if not np.all(np.diff(waveair,axis=0)>0):raise ValueError('Wavelength grid must increase')
    wave=waveair[:,data.shape[1]//2]
    samples=[]
    for col in range(data.shape[1]):
        valid=good[:,col]&np.isfinite(data[:,col])
        # Invalid pixels remain NaN; do not interpolate across masked gaps.
        samples.append(np.interp(wave,waveair[:,col],np.where(valid,data[:,col],np.nan),left=np.nan,right=np.nan))
    clipped=sigma_clip(np.array(samples),sigma=3,maxiters=5,axis=0,cenfunc='median',stdfunc='mad_std')
    sky=np.ma.mean(clipped,axis=0).filled(np.nan);support=np.ma.count(clipped,axis=0)
    valid=np.isfinite(sky)&(support>=10)
    vacuum=airtovac(wave*u.AA).value
    # Gr11 does not reach 9000 A. Keep three disjoint, physically covered
    # regions, with the 5577 and 6300 complexes in different regions.
    offset=0.
    if coverage_aware:
        lo=max(5200.,float(vacuum[0]));hi=min(9000.,float(vacuum[-1]))
        if hi <= lo:
            raise ValueError('No native wavelength coverage overlaps the sky template validation interval')
        if regional_boundaries is None:
            # Keep the optical line complexes separated where they are covered.
            # Red-only exposures need three regions of their own, not empty
            # 5577/6300 intervals. This changes geometry, never quality gates.
            regional_boundaries=([6000.,6800.] if lo < 6000. < 6800. < hi else
                                 np.linspace(lo,hi,4)[1:3].tolist())
        if (len(regional_boundaries)!=2 or not
                lo < regional_boundaries[0] < regional_boundaries[1] < hi):
            raise ValueError('Sky validation regions must be disjoint and inside native coverage')
        a,b=regional_boundaries
        ranges=((lo,hi),(lo,a),(a,b),(b,hi))
        if valid.any():offset=max(0.,1.-float(np.percentile(sky[valid],1)))
    template=dataPaths.sky_spec.get_file_path('paranal_sky.fits')
    records=[];arrays=dict(wave_vacuum=vacuum,sky_electron=sky,valid=valid)
    for index,(lo,hi) in enumerate(ranges):
        use=valid&(vacuum>=lo)&(vacuum<=hi)
        record=dict(range_vacuum_angstrom=[lo,hi],samples=int(use.sum()),coverage_fraction=float(use.sum()/max(1,np.sum((vacuum>=lo)&(vacuum<=hi)))))
        if use.sum()<60:
            record.update(status='insufficient_coverage');records.append(record);continue
        try:
            sampling=(valid&(vacuum>=ranges[0][0])&(vacuum<=ranges[0][1])) if coverage_aware else use
            spectrum=OneSpec(vacuum[sampling],vacuum[sampling],sky[sampling]+offset,PYP_SPEC='ntt_efosc2',ext_mode='BOX',fluxed=False)
            # Estimate resolution from the whole sky, then correlate the
            # requested region. A lone 5577 line cannot establish a regional
            # resolution independently. The pedestal is removed by PypeIt's
            # continuum fit; it prevents clipping negative calibrated skies.
            bounds=dict(minwave=lo,maxwave=hi) if coverage_aware else {}
            result=spec_flex_shift(spectrum,sky_file='paranal_sky.fits',mxshft=10,excess_shft='crash',**bounds)
            if result is None:raise ValueError('No measurable sky correlation')
            shift=float(result['shift'])
            record.update(status='measured',shift_pixels=shift,quality=correlation_quality(result),
                dispersion_angstrom_per_pixel=float(np.median(np.diff(vacuum[use]))),
                approximate_shift_angstrom=shift*float(np.median(np.diff(vacuum[use]))))
            arrays[f'correlation_{index}']=np.asarray(result['corr'])
            arrays[f'lags_{index}']=np.asarray(result['subpix'])
            # Public PypeIt return values, copied before any diagnostic processing.
            for key,value in dict(matched_wave=result['sky_spec'].wave,
                    observed=result['sky_spec'].flux,template=result['arx_spec'].flux,
                    fit_coefficients=result['polyfit'].fitc,
                    correlation_centre=result['corr_cen']).items():
                arrays[f'{key}_{index}']=np.array(value,copy=True)
        except (ValueError,RuntimeError,PypeItError) as exc:record.update(status='failed',reason=str(exc))
        records.append(record)
    return dict(method='pypeit.core.flexure.spec_flex_shift',template=str(template),template_sha256=sha256(template),
        wavelength_medium='vacuum',ranges=records,status='diagnostic_only',applied=False,
        coverage_policy='native-covered-three-regions' if coverage_aware else 'fixed-regions',
        regional_boundaries_vacuum_angstrom=regional_boundaries,
        correlation_pedestal_electron=offset,
        limitations=['Full-spectrum correlation is not a line-by-line acceptance test.',
            'Regional shifts test consistency; discrepancies can indicate blends, sky variability, contamination or wavelength distortion.',
            'No new wavelength correction or flux acceptance is applied by this diagnostic.']),arrays


def run_comparison(run, raw, recipe, output):
    """Hash-bound full-sky diagnostic from the reviewed local background bands."""
    from .revisions import FailedExposure
    from .recipes import validate_recipe, sky_mask
    from .native_calibration import save_json
    from .inventory import sha256
    from .run_record import snapshot_sources
    e=FailedExposure(run,raw);recipe=validate_recipe(recipe,e.window,e.hashes)
    if e.context.processed is None:raise ValueError('Native calibrated pixels required')
    if len(recipe['sky']['include'])!=2:raise ValueError('Select two reviewed sky bands')
    good=sky_mask(recipe,e.window)&~e.context.processed['bad_pixels'].astype(bool)
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=False)
    record,arrays=compare(e.context.data,e.context.waveair,good)
    record.update(parent_run=str(e.run),parent_sha256=sha256(e.run/'run.json'),
        raw_sha256=e.frame['sha256'],target=e.result['object'],input_sha256=e.hashes,
        source_sha256=snapshot_sources(output))
    save_json(output/'recipe.json',recipe)
    np.savez_compressed(output/'comparison.npz',**arrays)
    if FailedExposure(run,raw).hashes!=e.hashes:raise ValueError('Sky comparison inputs changed')
    save_json(output/'comparison.json',record)
    return record


def correlation_quality(result):
    """Independent normalized correlation checks; thresholds are versioned below."""
    from scipy.ndimage import gaussian_filter1d
    observed=np.asarray(result['sky_spec'].flux,float)
    template=np.asarray(result['arx_spec'].flux,float)
    # Remove broad continuum; retain resolved sky features, not the host pedestal.
    a=observed-gaussian_filter1d(observed,15.)
    b=template-gaussian_filter1d(template,15.)
    x=np.arange(len(a));lags=np.arange(-10.,10.01,.25);scores=[]
    for lag in lags:
        shifted=np.interp(x+lag,x,b,left=np.nan,right=np.nan)
        use=(x>=20)&(x<len(x)-20)&np.isfinite(a)&np.isfinite(shifted)
        aa=a[use]-np.mean(a[use]);bb=shifted[use]-np.mean(shifted[use])
        norm=np.linalg.norm(aa)*np.linalg.norm(bb)
        scores.append(float(aa@bb/norm) if norm>1e-12 else 0.)
    scores=np.array(scores);best=int(np.argmax(scores));shift=float(result['shift'])
    competitors=abs(lags-lags[best])>=4
    margin=float(scores[best]-scores[competitors].max())
    return dict(peak_correlation=float(scores[best]),peak_lag_pixels=float(lags[best]),
        separated_peak_margin=margin,pypeit_peak_disagreement_pixels=float(abs(lags[best]-shift)),
        concave_peak=bool(result['polyfit'].fitc[2]<0),edge_peak=bool(abs(lags[best])>=9.5))


def range_quality_passed(r):
    """Apply the same peak, coverage and ambiguity checks to a single interval."""
    q = r.get('quality', {})
    values = [r.get('approximate_shift_angstrom', np.nan), q.get('peak_correlation', np.nan),
              q.get('separated_peak_margin', np.nan), q.get('pypeit_peak_disagreement_pixels', np.nan)]
    return bool(r.get('status') == 'measured' and np.isfinite(values).all()
                and r.get('coverage_fraction', 0) >= .9 and abs(values[0]) <= 20
                and values[1] >= .5 and values[2] >= .05 and values[3] <= 1.
                and q.get('concave_peak') and not q.get('edge_peak', True))


def quality_passed(record):
    """Conservative explicit policy v1; evaluated again when accepting products."""
    ranges=record.get('ranges',[])
    if len(ranges)!=4:return False
    if not all(range_quality_passed(r) for r in ranges):return False
    shifts=[r['approximate_shift_angstrom'] for r in ranges]
    return bool(np.ptp(shifts[1:])<=3 and max(abs(np.array(shifts[1:])-shifts[0]))<=3)


def localized_acceptance(before,after):
    """V2: one estimator outlier, corroborated across all normalized sky regions.

    This is cross-estimator consistency on the same sky, not independent data.
    Keep v1 unchanged for replay of historical acceptance records.
    """
    excluded=set()
    for record,corrected in ((before,False),(after,True)):
        rows=record.get('ranges',[])
        if len(rows)!=4:return None
        # Reuse every v1 per-region quality gate, without the inter-region veto.
        if any(not range_quality_passed(r) for r in rows):return None
        shifts=np.array([r['approximate_shift_angstrom'] for r in rows])
        normalized=[]
        for r in rows:
            q=r['quality'];disp=r.get('dispersion_angstrom_per_pixel',np.nan)
            lag=q.get('peak_lag_pixels',np.nan)
            if not np.isfinite([disp,lag]).all() or disp<=0:return None
            normalized.append(disp*lag)
        normalized=np.array(normalized)
        if np.ptp(normalized)>3 or np.max(abs(normalized-shifts[0]))>3:return None
        if corrected:
            if abs(shifts[0])>1.5 or np.max(abs(normalized))>1.5:return None
            bad={i for i in range(1,4) if abs(shifts[i])>1.5 or abs(shifts[i]-shifts[0])>3}
        else:bad={i for i in range(1,4) if abs(shifts[i]-shifts[0])>3}
        excluded.update(bad)
        if len(excluded)>1:return None
        retained=[shifts[i] for i in range(1,4) if i not in excluded]
        if np.ptp(retained)>3:return None
    # Recheck both stages against the same exclusion, never pick different subsets.
    if not excluded:return None
    i=next(iter(excluded))
    for record in (before,after):
        shifts=[r['approximate_shift_angstrom'] for j,r in enumerate(record['ranges']) if j!=i]
        if np.ptp(shifts)>3:return None
    return [dict(code='localized_sky_estimator_disagreement',region_index=i,
        range_vacuum_angstrom=before['ranges'][i]['range_vacuum_angstrom'],
        message='One regional PypeIt estimate disagrees; full-range and two regions pass, with normalized correlations consistent in all regions before and after correction.')]


def validation_warnings(before,after):
    if quality_passed(before) and quality_passed(after) and max(abs(r['approximate_shift_angstrom']) for r in after['ranges'])<=1.5:
        return []
    return localized_acceptance(before,after)


def covered_validation_warnings(before,after):
    """V3: full PypeIt correction corroborated by two of three sky regions.

    Use normalized template correlations for the regional residuals. PypeIt's
    percentile-clipped estimator is unstable in a region dominated by one
    line; retain its result as a warning, not a second veto of the same data.
    The same regions must pass before and after correction. A second weak or
    discrepant region, aliases, or a poor full-spectrum fit still reject.
    """
    if before.get('regional_boundaries_vacuum_angstrom') != after.get('regional_boundaries_vacuum_angstrom'):
        return None
    excluded=set();warnings=[];retained=[]
    for record,corrected in ((before,False),(after,True)):
        rows=record.get('ranges',[])
        if len(rows)!=4 or not range_quality_passed(rows[0]):return None
        full=rows[0]['approximate_shift_angstrom']
        if corrected and abs(full)>1.5:return None
        shifts=[]
        for i,row in enumerate(rows[1:],1):
            q=row.get('quality',{});disp=row.get('dispersion_angstrom_per_pixel',np.nan)
            lag=q.get('peak_lag_pixels',np.nan);shift=disp*lag
            values=[disp,lag,q.get('peak_correlation',np.nan),q.get('separated_peak_margin',np.nan)]
            good=(row.get('status')=='measured' and np.isfinite(values).all() and disp>0
                  and row.get('coverage_fraction',0)>=.9 and values[2]>=.5 and values[3]>=.05
                  and not q.get('edge_peak',True) and abs(shift-full)<=3
                  and (not corrected or abs(shift)<=1.5))
            if not good:excluded.add(i)
            shifts.append(shift)
        retained.append(shifts)
    if len(excluded)>1:return None
    for shifts in retained:
        if np.ptp([s for i,s in enumerate(shifts,1) if i not in excluded])>3:return None
    for i in range(1,4):
        if i in excluded:
            warnings.append(dict(code='localized_sky_region_disagreement',region_index=i,
                range_vacuum_angstrom=before['ranges'][i]['range_vacuum_angstrom'],
                message='One sky region is weak or inconsistent; full-spectrum and the same two other regions pass before and after correction.'))
        elif any(abs(r['ranges'][i]['approximate_shift_angstrom']-
                      r['ranges'][i]['quality']['peak_lag_pixels']*r['ranges'][i]['dispersion_angstrom_per_pixel'])>1.5
                 for r in (before,after)):
            warnings.append(dict(code='regional_sky_estimator_disagreement',region_index=i,
                message='Regional PypeIt estimate disagrees with its normalized template correlation; the normalized regional residual passes.'))
    return warnings


def measure_validated(data,waveair,good):
    from .native_sky import SkyValidationError
    before,before_arrays=compare(data,waveair,good,coverage_aware=True)
    rows=before.get('ranges',[])
    if len(rows)!=4 or not range_quality_passed(rows[0]):
        error=SkyValidationError('Full-sky correlation quality or regional consistency failed',[])
        error.diagnostics['full_sky']=before
        error.sky_diagnostic_arrays={'before':before_arrays}
        raise error
    shift=before['ranges'][0]['approximate_shift_angstrom']
    # Existing native products use a scalar air-Angstrom flexure correction.
    # Remeasure on exactly that map; never substitute a pixel-shift approximation silently.
    after,after_arrays=compare(data,waveair+shift,good,coverage_aware=True,
        regional_boundaries=before.get('regional_boundaries_vacuum_angstrom'))
    warnings=covered_validation_warnings(before,after)
    if warnings is None:
        error=SkyValidationError('Corrected full-sky residual check failed',[])
        error.diagnostics.update(full_sky=before,corrected_full_sky=after)
        error.sky_diagnostic_arrays={'before':before_arrays,'after':after_arrays}
        raise error
    return float(shift),dict(validation_policy='full-spectrum',quality_policy='full-sky-v3',warnings=warnings,
        validation_passed=True,shift_angstrom=float(shift),held_out_6363_pass=False,lines=[],
        full_sky=before,corrected_full_sky=after,
        policy='Full-spectrum correction remeasured over native coverage; normalized residuals checked in three disjoint sky regions, the same two must pass before and after; isolated discrepancies warn; 6363 not independently certified')
