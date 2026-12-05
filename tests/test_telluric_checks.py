import numpy as np
import pytest
from efospec.telluric_checks import check_offsets

@pytest.mark.parametrize('delta',[-2.25,0.,1.75])
def test_shift_sign_and_subpixel_offsets(delta):
    w=np.arange(6700.,7900.,2.);tw=np.arange(6600.,8000.,.1)
    t=np.ones_like(tw)
    for c in [6860.,6885.,6910.,7600.,7640.,7680.]:t*=1-.3*np.exp(-.5*((tw-c)/4.)**2)
    f=np.interp(w+delta,tw,t)
    r=check_offsets(w,f,np.full_like(w,.003),np.ones_like(w,bool),tw,t,
        medium='air',template_medium='air',frame='topocentric',template_frame='topocentric',
        absorption_corrected=False,resolution_matched=True)
    assert r['status']=='bands_agree_review_required'
    for b in r['bands']:assert b['delta_angstrom']==pytest.approx(delta,abs=.02)
    assert r['applied_shift_angstrom']==0


def test_featureless_and_frame_mismatch_cannot_pass():
    w=np.arange(6700.,7900.,2.);tw=np.arange(6600.,8000.,.1)
    args=dict(medium='air',template_medium='air',frame='topocentric',template_frame='topocentric',
              absorption_corrected=False,resolution_matched=True)
    r=check_offsets(w,np.ones_like(w),np.full_like(w,.01),np.ones_like(w,bool),tw,np.ones_like(tw),**args)
    assert r['status']=='unavailable'
    with pytest.raises(ValueError,match='topocentric'):
        check_offsets(w,w,w,w>0,tw,np.ones_like(tw),**dict(args,frame='barycentric'))


@pytest.fixture
def offset_inputs():
    w = np.arange(6700., 7900., 2.); tw = np.arange(6600., 8000., .1)
    t = np.ones_like(tw)
    for c in [6860., 6885., 6910., 7600., 7640., 7680.]:
        t *= 1-.3*np.exp(-.5*((tw-c)/4.)**2)
    return dict(wave=w, flux=np.interp(w, tw, t), sigma=np.full_like(w, .003),
        valid=np.ones_like(w, bool), template_wave=tw, transmission=t,
        medium='air', template_medium='air', frame='topocentric', template_frame='topocentric',
        absorption_corrected=False, resolution_matched=True)


@pytest.mark.parametrize('change', [
    dict(medium='unknown'), dict(template_medium='vacuum'),
    dict(absorption_corrected=True), dict(resolution_matched=False),
    dict(shift_limit=0.), dict(shift_limit=np.nan), dict(flux=np.ones(4)),
])
def test_ambiguous_conventions_and_invalid_shapes_are_rejected(offset_inputs, change):
    with pytest.raises(ValueError):
        check_offsets(**dict(offset_inputs, **change))


@pytest.mark.parametrize('bad_transmission', [0., 1.1, np.nan])
def test_nonphysical_transmission_is_rejected(offset_inputs, bad_transmission):
    offset_inputs['transmission'][100] = bad_transmission
    with pytest.raises(ValueError, match='transmission'):
        check_offsets(**offset_inputs)


def test_missing_band_or_nonpositive_continuum_is_withheld(offset_inputs):
    args = offset_inputs
    args['valid'][args['wave'] > 7400] = False
    result = check_offsets(**args)
    assert result['status'] == 'single_band_review_required'
    assert result['bands'][1]['reason'] == 'insufficient usable coverage'
    args['flux'] *= -1
    result = check_offsets(**args)
    assert result['status'] == 'unavailable'
    assert result['bands'][0]['reason'] == 'non-positive continuum'


def test_short_template_cannot_fit_full_shift_search(offset_inputs):
    args = offset_inputs
    keep = (args['template_wave'] > 6850) & (args['template_wave'] < 7700)
    args['template_wave'] = args['template_wave'][keep]
    args['transmission'] = args['transmission'][keep]
    result = check_offsets(**args)
    assert result['status'] == 'unavailable'
    assert all(b['reason'] == 'template cannot cover the full shift search' for b in result['bands'])


def test_inconsistent_band_shifts_are_flagged_without_correction(offset_inputs):
    args = offset_inputs
    delta = np.where(args['wave'] < 7300, -4., 4.)
    args['flux'] = np.interp(args['wave']+delta, args['template_wave'], args['transmission'])
    result = check_offsets(**args)
    assert result['status'] == 'inconsistent_bands' and result['applied_shift_angstrom'] == 0


def test_vacuum_convention_fits_vacuum_bands(offset_inputs):
    from astropy import units as u
    from pypeit.core.wave import airtovac
    args = offset_inputs
    for key in ('wave', 'template_wave'):
        args[key] = airtovac(args[key]*u.AA).value
    args.update(medium='vacuum', template_medium='vacuum')
    result = check_offsets(**args)
    assert result['status'] == 'bands_agree_review_required'
    assert all(abs(b['delta_angstrom']) < .02 for b in result['bands'])


def test_incompatible_absorption_shape_is_withheld(offset_inputs):
    args = offset_inputs
    args['flux'] += .15*np.sin(args['wave']/3.)
    result = check_offsets(**args)
    assert result['status'] == 'unavailable'
    assert all(b['reason'] == 'poor fit or weak shift constraint' for b in result['bands'])
