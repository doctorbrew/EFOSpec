"""A fixed narrower aperture can recover coincident lines without lowering gates."""
import numpy as np
import pytest
from efospec.host_redshift import extract_2d_line_spectrum, measure_redshift


def source_arrays(*, common_sky=False, missing_core=False):
    w=np.arange(3900.,7800.,4.);x=np.arange(151)
    # Vacuum line locations converted to air using the same physical convention
    # as a native saved reduction; no redshift prior is passed to the search.
    from astropy import units as u
    from pypeit.core.wave import vactoair
    waveair=vactoair(w*u.AA).value
    profile=np.ones(len(x)) if common_sky else np.exp(-.5*((x-75)/2.)**2)
    lines=np.zeros(len(w))
    for rest,amplitude in [(4862.68,15.),(4960.295,7.),(5008.24,21.),(6564.61,20.)]:
        lines+=amplitude*np.exp(-.5*((w-rest*1.024)/8.)**2)
    data=500.+lines[:,None]*profile
    variance=np.ones_like(data)
    # High detector noise outside the fixed central aperture dilutes the wide sum.
    variance[:,(abs(x-75)>10)&(abs(x-75)<=20)]=400.
    mask=np.zeros_like(data,int)
    if missing_core:
        mask[abs(w-5008.24*1.024)<30,75]=1
    return dict(data=data,ivar=1/variance,waveair=np.broadcast_to(waveair[:,None],data.shape),
                mask=mask,trace=np.full(len(w),75.),spatial_origin=349)


def test_fixed_trace_fallback_recovers_three_groups_and_preserves_input():
    from efospec.trace_line_search import search_trace_lines
    arrays=source_arrays();before=arrays['data'].copy()
    wide=extract_2d_line_spectrum(arrays)
    assert measure_redshift(wide['wave_vacuum'],wide['counts'],wide['sigma'],fwhm=35)['z'] is None
    result,selected,trials=search_trace_lines(arrays,35)
    assert result['status']=='candidate' and result['z']==pytest.approx(.024,abs=1e-4)
    assert selected['aperture_radius_pixels']==10
    assert result['solutions'][0]['number_of_groups']>=3
    assert result['spatial_validation']['passed']
    assert [a['aperture_radius_pixels'] for a in trials]==[20,10]
    np.testing.assert_array_equal(arrays['data'],before)


@pytest.mark.parametrize('kwargs',[{'common_sky':True},{'missing_core':True}])
def test_trace_fallback_does_not_accept_sky_or_incomplete_line_core(kwargs):
    from efospec.trace_line_search import search_trace_lines
    result,_,_=search_trace_lines(source_arrays(**kwargs),35)
    assert result['z'] is None


def test_existing_wide_candidate_keeps_priority():
    from efospec.trace_line_search import search_trace_lines
    arrays=source_arrays();arrays['ivar'][:]=1
    result,selected,trials=search_trace_lines(arrays,35)
    assert result['status']=='candidate' and result['z']==pytest.approx(.024,abs=1e-4)
    assert selected['aperture_radius_pixels']==20 and len(trials)==1


def test_narrow_sum_preserves_shared_sky_variance_and_rejects_missing_pixels():
    from efospec.host_redshift import sum_trace_aperture
    wide=extract_2d_line_spectrum(source_arrays())
    narrow=sum_trace_aperture(wide,10)
    assert narrow['rectified_sky_subtracted'] is wide['rectified_sky_subtracted']
    assert narrow['sky'] is wide['sky']
    row=400;cols=abs(np.arange(wide['rectified_variance'].shape[1])-wide['trace'][row])<=10
    expected=wide['rectified_variance'][row,cols].sum()+cols.sum()**2*wide['sky_variance'][row]
    assert narrow['sigma'][row]**2==pytest.approx(expected)
    wide['rectified_sky_subtracted'][row,75]=np.nan
    missing=sum_trace_aperture(wide,10)
    assert not missing['valid'][row] and np.isnan(missing['counts'][row])
