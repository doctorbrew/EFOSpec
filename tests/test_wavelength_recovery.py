import json
from types import SimpleNamespace
import numpy as np
import pytest


def test_invalid_fit_is_rejected_before_delivery_and_evidence_survives(tmp_path):
    from efospec.wavelength_recovery import identify_with_recovery
    bad = SimpleNamespace(wave_soln=np.linspace(-624105.,542000.,1024),
                          pypeitfit=object(), rms=.01)
    with pytest.raises(ValueError):
        identify_with_recovery(np.ones(1024), 'Gr11', tmp_path/'wave',
                               primary=lambda *a, **k: (bad, {}), filter_name='Free')
    record = json.loads((tmp_path/'wave/identification.json').read_text())
    assert record['status'] == 'failed'
    assert len(record['attempts']) == 2
    assert 'instrument' in record['attempts'][0]['error']
    assert (tmp_path/'wave/spectrum.npz').exists()
    assert not record['independent_science_validation']


def test_ambiguous_identifications_never_trigger_fallback(tmp_path):
    from efospec.wavelength_recovery import identify_with_recovery, WavelengthAmbiguityError
    def ambiguous(*a, **k):
        raise WavelengthAmbiguityError('competing line identifications')
    with pytest.raises(WavelengthAmbiguityError):
        identify_with_recovery(np.ones(1024), 'Gr11', tmp_path/'wave', primary=ambiguous)
    record = json.loads((tmp_path/'wave/identification.json').read_text())
    assert len(record['attempts']) == 1
    assert (tmp_path/'wave/arc-identification.pdf').exists()
    assert (tmp_path/'wave/arc-identification.jpg').exists()


def test_iraf_insufficient_line_support_and_absurd_grid_fail_early():
    from efospec.legacy_wavelength import check_support, check_grid, parse_identifications
    text = '''begin identify arc[10,*]
 features 2
 300 4158.6 4158.6 7 1 1
 380 4471.5 4471.5 7 1 1
 order 5
'''
    records = parse_identifications(text)
    with pytest.raises(ValueError, match='support'):
        check_support(records, 1011)
    with pytest.raises(ValueError, match='grid'):
        check_grid({'CRVAL2': -624104.9375, 'CD2_2':670.916870117188,
                    'NAXIS2':1011}, 'Gr11')
    check_grid({'CRVAL2':3354.958, 'CD2_2':4.08349, 'NAXIS2':1011}, 'Gr11')
    check_grid({'CRVAL2':6031.096, 'CD2_2':4.18542, 'NAXIS2':950}, 'Gr16')
    check_grid({'CRVAL2':4935.548, 'CD2_2':5.65295, 'NAXIS2':766}, 'Gr13',filter_name='GG495')


def test_iraf_deleted_lines_do_not_count_towards_support():
    from efospec.legacy_wavelength import check_support, parse_identifications
    rows = '\n'.join(f'{p} {3500+p*4} {3500+p*4} 7 1 0' for p in range(10,1000,100))
    records = parse_identifications('begin identify arc[10,*]\n features 10\n'+rows+'\n order 5\n')
    with pytest.raises(ValueError, match='support'):
        check_support(records,1011)


def test_iraf_reference_alignment_is_not_reapplied_to_spatial_pass():
    from efospec.legacy_wavelength import reidentify_parameters
    setup = ('Gr11','Free','slit1.5')
    initial = reidentify_parameters(dict(referenc='ref.fits',images='arc.fits',step=0),setup)
    assert initial['shift'] == initial['search'] == 'INDEF'
    spatial = reidentify_parameters(dict(referenc='arc.fits',images='arc.fits',step=10),setup)
    assert spatial['shift'] == spatial['search'] == 0.
    assert spatial['trace'] == 'no'


def test_fresh_consensus_recovers_when_primary_has_no_match(tmp_path):
    from efospec.native_wavelength import physical_lines
    from efospec.wavelength_recovery import identify_with_recovery
    pixel=np.arange(1024,dtype=float)
    truth=3650.+5.25*pixel+.00027*pixel**2
    spectrum=np.full(1024,40.)
    previous=0.
    for rest in physical_lines()['wave']:
        if not truth[0]+20<rest<truth[-1]-20 or rest-previous<35: continue
        previous=rest
        spectrum+=2000.*np.exp(-.5*((pixel-np.interp(rest,truth,pixel))/1.6)**2)
    spectrum+=np.random.default_rng(92).normal(0,2.,1024)
    def no_match(*a, **k):
        raise ValueError('primary pattern has no consensus')
    fit,qa=identify_with_recovery(spectrum,'Gr13',tmp_path/'wave',primary=no_match)
    bracket=qa['shared_acceptance']['valid_wave_vacuum_angstrom']
    inside=(truth>bracket[0])&(truth<bracket[1])
    assert np.max(abs(fit.wave_soln[inside]-truth[inside]))<1.
    assert qa['recovery']['recovered']
    assert qa['shared_acceptance']['held_out_rms_pixel']<.25
    assert (tmp_path/'wave/arc-identification.pdf').exists()
    record=json.loads((tmp_path/'wave/identification.json').read_text())
    assert record['status']=='accepted' and len(record['attempts'])==2

    # This shift is comparable to the measured 8.5-pixel IRAF reference offset.
    shifted=np.interp(pixel-8.5,pixel,spectrum)
    shifted_fit, shifted_qa=identify_with_recovery(shifted,'Gr13',tmp_path/'shifted',
                                                template=(fit,spectrum))
    shifted_truth=3650.+5.25*(pixel-8.5)+.00027*(pixel-8.5)**2
    bracket=shifted_qa['shared_acceptance']['valid_wave_vacuum_angstrom']
    inside=(shifted_truth>bracket[0])&(shifted_truth<bracket[1])
    assert np.max(abs(shifted_fit.wave_soln[inside]-shifted_truth[inside]))<1.
    assert shifted_qa['method']=='native_template_reidentify'


def test_iraf_appended_reidentification_replaces_same_section():
    from efospec.legacy_wavelength import parse_identifications, check_support
    old='begin identify arc[10,*]\n features 1\n 300 4158.6 4158.6 7 1 1\n order 5\n'
    rows='\n'.join(f'{p} {3500+p*4} {3500+p*4} 7 1 1' for p in range(10,1000,100))
    new='begin identify arc[10,*]\n features 10\n'+rows+'\n order 5\n'
    active=parse_identifications(old+new)
    assert len(active)==1
    assert check_support(active,1011)[0]['lines']==10


def test_gr11_unresolved_neighbours_use_full_eso_atlas():
    from efospec.native_wavelength import isolated_references
    # The 3964.729 A neighbour of 3948.979 A (air) is absent from the matched
    # NIST subset. The broad slit still blends it into the detected peak.
    refs = np.array([3889.75, 3950.097, 4159.762, 7505.935, 7516.721])
    assert isolated_references(refs, 23.).tolist() == [True, False, True, False, False]
    assert isolated_references(refs, 14.).tolist() == [True, True, True, False, False]


def test_gr11_retry_still_rejects_nonphysical_fit(tmp_path, monkeypatch):
    from efospec import native_wavelength
    from efospec.wavelength_recovery import identify_with_recovery
    calls = []
    def fit(spectrum, grism, **settings):
        calls.append(settings.get('isolated_only', False))
        if not calls[-1]:
            raise ValueError('no consensus')
        return SimpleNamespace(wave_soln=np.linspace(3500., 8000., 1024),
                               pypeitfit=object(), rms=.01), {}
    monkeypatch.setattr(native_wavelength, 'fit_raw_arc_spectrum', fit)
    with pytest.raises(ValueError, match='instrument range'):
        identify_with_recovery(np.ones(1024), 'Gr11', tmp_path/'wave', fwhm=5.7)
    assert calls == [False, True]
    record = json.loads((tmp_path/'wave/identification.json').read_text())
    assert [a['status'] for a in record['attempts']] == ['failed', 'failed']


def test_isolated_gr11_fit_recovers_known_dispersion_with_a_blend():
    from efospec.native_wavelength import fit_raw_arc_spectrum, physical_lines
    pixel = np.arange(1024.)
    truth = 3360 + 3.01*pixel + .00216*pixel**2 - 1.57e-6*pixel**3 + 4.6e-10*pixel**4
    spectrum = 40. + np.random.default_rng(92).normal(0, 2., len(pixel))
    # Add a second component near 3950 A at a separation below the slit FWHM.
    for rest in [*physical_lines('Gr11')['wave'], 3965.85]:
        if truth[0]+30 < rest < truth[-1]-30:
            strength = 1400 if rest == 3965.85 else 2000
            center = np.interp(rest, truth, pixel)
            spectrum += strength*np.exp(-.5*((pixel-center)/2.4)**2)
    fit, qa = fit_raw_arc_spectrum(spectrum, 'Gr11', fwhm=5.7, isolated_only=True)
    assert np.isclose(qa['unresolved_references_vacuum_angstrom'], 3950.097).any()
    assert not np.isclose(qa['reference_vacuum_angstrom'], 3950.097).any()
    low, high = qa['valid_wave_vacuum_angstrom']
    inside = (truth > low) & (truth < high)
    assert np.max(abs(fit.wave_soln[inside]-truth[inside])) < 1.
