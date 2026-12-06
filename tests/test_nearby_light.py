import json
from pathlib import Path

import numpy as np
import pytest

from efospec.nearby_light import settings, extract_aperture, _select, execute
from efospec.nearby_light_metrics import compare, line_measurement, LINES


@pytest.fixture
def image():
    n, m = 60, 50
    x = np.arange(m)
    trace = 23.2 + np.linspace(-.5, .5, n)
    data = 10 + 3*x[None, :] + np.arange(n)[:, None]*.3
    return dict(data=data, sky=np.full((n, m), 10.), ivar=np.ones((n, m)),
        mask=np.zeros((n, m), int), processed_bad_pixels=np.zeros((n, m), bool),
        waveair=np.broadcast_to(np.linspace(5000, 6000, n)[:, None], (n, m)).copy(),
        trace=trace, spatial_origin=np.array(349), sky_valid_rows=np.ones(n, bool))


def test_boxcar_matches_independent_fractional_integral_and_rejects_bad_rows(image):
    pytest.importorskip('pypeit')
    image['processed_bad_pixels'][11, 25] = True
    image['data'][12, 25] = np.nan
    image['sky_valid_rows'][13] = False
    s = extract_aperture(image, 2., 3.)
    x = np.arange(image['data'].shape[1])
    t = image['trace']+2.
    weights = np.maximum(0., np.minimum(x[None, :]+.5, t[:, None]+3.)-np.maximum(x[None, :]-.5, t[:, None]-3.))
    expected = ((image['data']-image['sky'])*weights).sum(axis=1)
    k = s['valid_counts']
    np.testing.assert_allclose(s['counts'][k], expected[k], atol=1e-10)
    assert not k[11:14].any()
    assert np.isnan(s['counts'][11:14]).all()
    np.testing.assert_allclose(s['npix'][k], 6.)
    np.testing.assert_allclose(s['trace_raw'], t+448.)


@pytest.mark.parametrize('offset', [-25., 30.])
def test_rejects_window_boundary_aperture(image, offset):
    pytest.importorskip('pypeit')
    with pytest.raises(ValueError, match='leaves'):
        extract_aperture(image, offset, 3.)


@pytest.mark.parametrize('kwargs', [dict(offset=0), dict(offset=float('nan')), dict(offset=3, radius=0),
    dict(offset=3, trial_offsets=[3]), dict(offset=3, trial_offsets=[0]), dict(offset=3, redshift=float('nan')),
    dict(offset=3, continuum=[6200, 5400])])
def test_invalid_settings(kwargs):
    with pytest.raises(ValueError):
        settings(**kwargs)


def synthetic_spectrum():
    w = np.arange(4800., 5200., 1.)
    continuum = 2.+.001*(w-5008.240)
    f = continuum+10*np.exp(-.5*((w-5008.240)/4.)**2)
    return dict(wave_air=w, wave_vacuum=w, flux=f, flux_sigma=np.full(len(w), .1), valid_flux=np.ones(len(w), bool),
                valid_counts=np.ones(len(w), bool), trace_raw=np.full(len(w), 500.), offset_pixels=0.)


def test_line_integral_and_ew_against_known_gaussian_and_partial_mask():
    s = synthetic_spectrum()
    m = line_measurement(s, 0., LINES['OIII5007'])
    assert m['status'] == 'complete'
    assert m['measured_flux'] == pytest.approx(10*4*np.sqrt(2*np.pi), rel=1e-6)
    assert m['observed_equivalent_width_air_A'] == pytest.approx(10*4*np.sqrt(2*np.pi)/2, rel=1e-6)
    assert m['equivalent_width_random_error_A'] > 0
    s['valid_flux'][205] = False
    m = line_measurement(s, 0., LINES['OIII5007'])
    assert m['status'] == 'partial'
    assert m['observed_equivalent_width_air_A'] is None


def test_no_continuum_or_nonpositive_reference_has_no_ratio():
    s = synthetic_spectrum()
    c = settings(10)
    m = compare(dict(main=s, nearby=s), c)
    assert m['main']['continuum_fraction_of_main'] is None
    assert m['main']['lines'] == {}
    c['continuum'] = [4800, 4900]
    s['flux'][:] = -1.
    assert compare(dict(main=s, nearby=s), c)['nearby']['continuum_fraction_of_main'] is None


def test_run_selection_requires_exact_night_target_and_exposure(tmp_path):
    p = tmp_path/'run.json'
    p.write_text(json.dumps(dict(night='2026-12-05', results=[dict(object='SNtest', raw='/a.fits'), dict(object='SNtest', raw='/b.fits')])))
    with pytest.raises(ValueError, match='found 2'):
        _select(p, '2026-12-05', 'SNtest')
    assert _select(p, '2026-12-05', 'SNtest', 'b.fits')['raw'] == '/b.fits'
    with pytest.raises(ValueError, match='night'):
        _select(p, '2026-12-04', 'SNtest', 'a.fits')


def test_cli_requires_explicit_invocation_and_offset(capsys):
    from efospec.__main__ import main
    with pytest.raises(SystemExit) as exc:
        main(['nearby-light', '--help'])
    assert exc.value.code == 0
    assert '--offset' in capsys.readouterr().out
    with pytest.raises(SystemExit) as exc:
        main(['nearby-light', '2026-12-05'])
    assert exc.value.code == 2


def test_recipe_replay_keeps_settings_and_hashes(tmp_path, monkeypatch):
    from types import SimpleNamespace
    recipe = dict(kind='nearby-light', schema_version=1, night='2026-12-05', run='/run.json',
        target='SNtest', raw='a.fits', settings=settings(-10, trial_offsets=[-8, -12]), input_sha256={'/run.json': 'digest'})
    p = tmp_path/'recipe.json'; p.write_text(json.dumps(recipe))
    args = SimpleNamespace(recipe=str(p), night='2026-12-05', project_root=str(tmp_path), output=None,
        **{k: None for k in ('run', 'target', 'raw', 'offset', 'radius', 'trial_offset', 'continuum', 'exclude', 'redshift')})
    calls = []
    def run(*a, **k):
        calls.append((a, k)); return tmp_path/'new'
    monkeypatch.setattr('efospec.nearby_light.investigate', run)
    assert execute(args) == 0
    assert calls[0][0][3] == recipe['settings']
    assert calls[0][1]['expected_hashes'] == recipe['input_sha256']
    args.offset = -9
    with pytest.raises(ValueError, match='overrides'):
        execute(args)


@pytest.fixture
def saved_run(tmp_path, image, monkeypatch):
    pypeit = pytest.importorskip('pypeit')
    from astropy.io import fits
    from efospec.inventory import sha256
    from pypeit import dataPaths
    root = tmp_path
    epoch = root/'runs/2026-12-05/efospec'
    run = epoch/'nightly/test/reduction'; run.mkdir(parents=True)
    raw = root/'raw.fits'
    fits.PrimaryHDU(header=fits.Header({'DATE-OBS': '2026-12-06T03:00:00', 'OBJECT': 'SNtest',
        'EXPTIME': 100., 'ESO TEL AIRM START': 1.2})).writeto(raw)
    image['sky_spatial_degree'] = np.array(2)
    images = run/'images.npz'; np.savez(images, **image)
    product = run/'product.fits'; product.write_bytes(b'accepted product')
    native = run/'native.fits'; native.write_bytes(b'saved native spectrum')
    extinction = root/'extinction.dat'; extinction.write_text('saved extinction')
    response = run/'response.fits'
    fits.PrimaryHDU(header=fits.Header({'EXTFILE': extinction.name})).writeto(response)
    parent = dict(object='SNtest', raw=str(raw), raw_sha256=sha256(raw), images=str(images), images_sha256=sha256(images),
        product=str(product), native_spec1d=str(native), exptime_s=100.,
        sensitivity=dict(path=str(response), sha256=sha256(response)), extinction=dict(path=str(extinction), sha256=sha256(extinction)))
    manifest = run/'run.json'; manifest.write_text(json.dumps(dict(night='2026-12-05', results=[parent])))
    (root/'plot_style.py').write_text('# test provenance')
    (epoch/'index.html').write_text('accepted nightly report')
    monkeypatch.setattr(pypeit, '__version__', '3.0.0')
    monkeypatch.setattr(dataPaths.extinction, 'get_file_path', lambda name: extinction)
    def calibration(s, *a):
        s.update(wave_vacuum=s['wave_air'], flux=s['counts'], flux_sigma=s['counts_sigma'],
                 valid_flux=s['valid_counts'], calibration_flags=np.zeros(len(s['counts']), dtype=np.uint16))
        return s
    monkeypatch.setattr('efospec.nearby_light.calibrate', calibration)
    monkeypatch.setattr('efospec.nearby_light_plots.plot_comparison', lambda *a: None)
    return root, epoch, manifest, parent


def test_fresh_revision_exports_preserves_and_replays(saved_run):
    from efospec.nearby_light import investigate
    from efospec.inventory import sha256
    from astropy.io import fits
    root, epoch, run, parent = saved_run
    out = investigate('2026-12-05', run, 'SNtest', settings(10, trial_offsets=[8, 12]), project_root=root)
    verification = json.loads((out/'verification.json').read_text())
    for path, digest in verification['protected_sha256'].items():
        assert sha256(Path(path)) == digest
    for path, digest in verification['output_sha256'].items():
        assert sha256(out/path) == digest
    with fits.open(out/'nearby.fits', checksum=True) as hdus, np.load(out/'nearby.npz') as s:
        np.testing.assert_array_equal(hdus['SPECTRUM'].data['FLUX'], s['flux'])
        assert hdus[0].header['EXPERIM']
        assert hdus[0].header['NIGHT'] == '2026-12-05'
    recipe = json.loads((out/'recipe.json').read_text())
    second = investigate('2026-12-05', run, 'SNtest', recipe['settings'], project_root=root,
                         expected_hashes=recipe['input_sha256'])
    assert second != out
    with pytest.raises(FileExistsError):
        investigate('2026-12-05', run, 'SNtest', settings(10), project_root=root, output=out)
    Path(parent['images']).write_bytes(b'changed')
    with pytest.raises(ValueError, match='hash mismatch'):
        investigate('2026-12-05', run, 'SNtest', recipe['settings'], project_root=root,
                    expected_hashes=recipe['input_sha256'])


def test_rejects_output_outside_diagnostics_and_changed_input(saved_run):
    from efospec.nearby_light import investigate
    root, epoch, run, parent = saved_run
    with pytest.raises(ValueError, match='Output must'):
        investigate('2026-12-05', run, 'SNtest', settings(10), project_root=root, output=epoch/'bad')
    assert not (epoch/'bad').exists()
    Path(parent['images']).write_bytes(b'changed')
    with pytest.raises(ValueError, match='hash mismatch'):
        investigate('2026-12-05', run, 'SNtest', settings(10), project_root=root)
    assert not (epoch/'diagnostics').exists()
