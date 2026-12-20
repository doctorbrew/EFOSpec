from copy import deepcopy
from types import SimpleNamespace
import numpy as np
import pytest
from efospec.sky_comparison import correlation_quality, quality_passed
from efospec.native_sky import wavelength_accepted


def correlation(a,b,shift=0):
    return dict(sky_spec=SimpleNamespace(flux=a),arx_spec=SimpleNamespace(flux=b),
                shift=shift,polyfit=SimpleNamespace(fitc=[0,0,-1]))


def test_quality_distinguishes_shifted_features_from_noise_and_continuum():
    x=np.arange(600.);b=sum(np.exp(-.5*((x-c)/3)**2) for c in [60,130,245,365,480,530])
    a=np.interp(x-1,x,b)+2+.001*x
    q=correlation_quality(correlation(a,b,-1))
    assert q['peak_correlation']>.9 and abs(q['peak_lag_pixels']+1)<.3
    assert q['separated_peak_margin']>.05
    rng=np.random.default_rng(342)
    assert correlation_quality(correlation(rng.normal(size=600),b))['peak_correlation']<.5
    assert correlation_quality(correlation(np.ones(600),b))['peak_correlation']==0


def record():
    return dict(ranges=[dict(status='measured',coverage_fraction=.99,approximate_shift_angstrom=-5.,
        quality=dict(peak_correlation=.8,separated_peak_margin=.2,pypeit_peak_disagreement_pixels=.2,
                     concave_peak=True,edge_peak=False)) for _ in range(4)])


@pytest.mark.parametrize('defect',['weak','alias','edge','missing','distortion','nan'])
def test_acceptance_rejects_unreliable_correlations(defect):
    r=record();assert quality_passed(r)
    item=r['ranges'][-1]
    if defect=='weak':item['quality']['peak_correlation']=.2
    if defect=='alias':item['quality']['separated_peak_margin']=.01
    if defect=='edge':item['quality']['edge_peak']=True
    if defect=='missing':item['coverage_fraction']=.5
    if defect=='distortion':item['approximate_shift_angstrom']=1
    if defect=='nan':item['quality']['peak_correlation']=np.nan
    assert not quality_passed(r)


def test_wavelength_acceptance_rechecks_evidence_and_corrected_residuals():
    before=record();after=deepcopy(before)
    for item in after['ranges']:item['approximate_shift_angstrom']=.1
    r=dict(validation_passed=True,validation_policy='full-spectrum',quality_policy='full-sky-v1',shift_angstrom=-5.,full_sky=before,corrected_full_sky=after)
    assert wavelength_accepted(r)
    after['ranges'][-1]['approximate_shift_angstrom']=2
    assert not wavelength_accepted(r)


def localized_records():
    before=record();after=record()
    for stage,shifts,lag in ((before,[-4.2,-4.8,-5.8,-.35],-.75),(after,[-.2,-.7,-1.1,4.],-.2)):
        for i,(row,shift) in enumerate(zip(stage['ranges'],shifts)):
            row.update(approximate_shift_angstrom=shift,dispersion_angstrom_per_pixel=5.7,
                       range_vacuum_angstrom=[5200,9000] if i==0 else [5200+900*(i-1),6100+900*(i-1)])
            row['quality']['peak_lag_pixels']=lag
    return before,after


def test_localized_disagreement_warns_only_with_corroborating_corrected_sky():
    from efospec.sky_comparison import validation_warnings
    before,after=localized_records()
    warnings=validation_warnings(before,after)
    assert len(warnings)==1 and warnings[0]['region_index']==3
    saved=dict(validation_passed=True,validation_policy='full-spectrum',quality_policy='full-sky-v2',
               shift_angstrom=-4.2,full_sky=before,corrected_full_sky=after)
    assert wavelength_accepted(saved)
    saved['quality_policy']='full-sky-v1'
    assert not wavelength_accepted(saved)  # Historical policy is not reinterpreted.


@pytest.mark.parametrize('defect',['two_regions','normalized_residual','weak_red','normalized_distortion','no_dispersion','different_region'])
def test_localized_warning_does_not_hide_bad_wavelength_evidence(defect):
    from efospec.sky_comparison import validation_warnings
    before,after=localized_records()
    if defect=='two_regions':after['ranges'][2]['approximate_shift_angstrom']=4.
    if defect=='normalized_residual':after['ranges'][3]['quality']['peak_lag_pixels']=.5
    if defect=='weak_red':before['ranges'][3]['quality']['peak_correlation']=.2
    if defect=='normalized_distortion':before['ranges'][3]['quality']['peak_lag_pixels']=.5
    if defect=='no_dispersion':del before['ranges'][3]['dispersion_angstrom_per_pixel']
    if defect=='different_region':after['ranges'][2]['approximate_shift_angstrom']=4.;after['ranges'][3]['approximate_shift_angstrom']=0.
    assert validation_warnings(before,after) is None


def covered_records():
    before,after=localized_records()
    for stage,shift in ((before,-4.),(after,0.)):
        for row in stage['ranges']:
            row.update(approximate_shift_angstrom=shift,dispersion_angstrom_per_pixel=4.)
            row['quality']['peak_lag_pixels']=shift/4.
    return before,after


def test_covered_sky_uses_regional_correlations_despite_single_line_estimator_alias():
    from efospec.sky_comparison import covered_validation_warnings
    before,after=covered_records()
    before['ranges'][1]['approximate_shift_angstrom']=16.
    before['ranges'][1]['quality']['pypeit_peak_disagreement_pixels']=5.
    warnings=covered_validation_warnings(before,after)
    assert warnings and warnings[0]['code']=='regional_sky_estimator_disagreement'
    saved=dict(validation_policy='full-spectrum',quality_policy='full-sky-v3',
        shift_angstrom=-4.,validation_passed=True,full_sky=before,corrected_full_sky=after)
    assert wavelength_accepted(saved)
    saved['quality_policy']='full-sky-v2'
    assert not wavelength_accepted(saved)


@pytest.mark.parametrize('defect',['two_weak','different_weak','residual','full_alias','full_noise'])
def test_covered_sky_rejects_unsubstantiated_global_correction(defect):
    from efospec.sky_comparison import covered_validation_warnings
    before,after=covered_records()
    before['ranges'][2]['quality']['peak_correlation']=.3
    assert covered_validation_warnings(before,after) is not None
    if defect=='two_weak':before['ranges'][1]['quality']['peak_correlation']=.3
    if defect=='different_weak':after['ranges'][1]['quality']['peak_correlation']=.3
    if defect=='residual':after['ranges'][3]['quality']['peak_lag_pixels']=1.
    if defect=='full_alias':after['ranges'][0]['quality']['edge_peak']=True
    if defect=='full_noise':before['ranges'][0]['quality']['peak_correlation']=.2
    assert covered_validation_warnings(before,after) is None


def gr16_sky():
    before, after = covered_records()
    for stage in (before, after):
        stage['ranges'][0]['range_vacuum_angstrom'] = [6020., 9000.]
    sides = [dict(deepcopy(after['ranges'][0]), side=name, shift_angstrom=0.,
                  range_air_angstrom=[9101., 9748.]) for name in ('left','right')]
    band = dict(status='measured', shift_angstrom=-4.)
    return dict(validation_passed=True, validation_policy='full-spectrum', quality_policy='full-sky-v3',
                status='validated_sky', shift_angstrom=-4., applied_shift_angstrom=-4.,
                full_sky=before, corrected_full_sky=after, correlation=band,
                band_consistency=dict(status='consistent', bands=[band.copy(),band.copy()]),
                red_holdout=dict(range_air_angstrom=[9100.,9750.], sides=sides))


@pytest.mark.parametrize('defect', ['missing','duplicate','weak','residual','overlap','unapplied','bands','short'])
def test_gr16_flux_requires_two_withheld_sides_and_original_shift(defect):
    from efospec.native_sky import red_flux_eligible
    sky = gr16_sky()
    assert red_flux_eligible(sky)
    sides = sky['red_holdout']['sides']
    if defect == 'missing': sides.pop()
    if defect == 'duplicate': sides[1]['side'] = 'left'
    if defect == 'weak': sides[0]['quality']['peak_correlation'] = .49
    if defect == 'residual': sides[1].update(approximate_shift_angstrom=1.51, shift_angstrom=1.51)
    if defect == 'overlap': sky['full_sky']['ranges'][0]['range_vacuum_angstrom'][1] = 9400.
    if defect == 'unapplied': sky['applied_shift_angstrom'] = None
    if defect == 'bands': sky['band_consistency']['bands'][1]['shift_angstrom'] = 1.
    if defect == 'short': sides[0]['range_air_angstrom'] = [9200.,9400.]
    assert not red_flux_eligible(sky)


def test_red_response_selection_skips_closer_unchecked_standard(tmp_path):
    from efospec.daily_reduction import select_response
    from test_daily_reduction import entry, frame
    target, near, far = frame(), entry(tmp_path, 61342.19), entry(tmp_path, 61342.1)
    for f in (target, near['frame'], far['frame']):
        f['setup'].update(grism='Gr16', filter='OG530')
    far['counts'] = dict(sky_flexure=gr16_sky())
    assert select_response(target, [near, far]) is far
    with pytest.raises(ValueError, match='no successful'):
        select_response(target, [near])
    assert select_response(target, [near], allow_pending_red=True) is near
