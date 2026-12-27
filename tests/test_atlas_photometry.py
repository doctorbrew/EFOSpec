"""ATLAS plain-text import, provenance, image type and binning."""

import csv
import json
from types import SimpleNamespace

import pytest
from matplotlib.colors import to_rgba

from efospec import atlas_photometry as atlas, lightcurve_plots, lightcurves
from efospec.inventory import sha256
from test_photometry_retrieval import night
from test_lightcurves import payload

HEADER = '###MJD m dm uJy duJy F err chi/N RA Dec x y maj min phi apfit mag5sig Sky Obs\n'


def row(obs='01a61378o0001o', mjd=61378.1, flux=-5, error=2, band='o', flag=0, ra=12):
    return f'{mjd} -20 1 {flux} {error} {band} {flag} 1.5 {ra} -30 20 21 2 2 3 0 20 19 {obs}\n'


def parse(body):
    return atlas.parse(body.encode(), (12, -30), 2, 'difference')


def test_export_preserves_sign_counts_rejections_and_suppresses_duplicate():
    points, reasons = parse(
        '# export\n'
        + HEADER
        + row() * 2
        + row('b', error=0)
        + row('c', flux='nan')
        + row('d', flag=1)
        + row('e', band='w')
    )
    assert len(points) == 1
    assert points[0]['flux_ujy'] == -5
    assert points[0]['error_ujy'] == 2
    assert points[0]['chi_per_dof'] == 1.5
    assert points[0]['separation_arcsec'] == 0
    assert reasons == {
        'duplicate': 1,
        'fit error': 1,
        'unsupported filter': 1,
        'invalid time, flux or uncertainty': 2,
    }


@pytest.mark.parametrize(
    'bad',
    [
        '',
        row(),
        HEADER.replace('RA', 'RA2') + row(),
        HEADER + row() + HEADER,
        HEADER + row() + 'bad width',
        HEADER + row() + row(flux=50),
        HEADER + row() + row('other', ra=13, flag=1),
        HEADER + row(ra='nan'),
    ],
)
def test_bad_files_are_withheld_as_a_unit(bad):
    with pytest.raises(ValueError):
        parse(bad)


def test_weighted_bins_separate_nights_filters_and_image_types():
    pts, _ = parse(
        HEADER
        + row('a', 61377.9, -5, 1)
        + row('b', 61378.1, 5, 2)
        + row('c', 61378.49, 100, 1, 'c')
        + row('d', 61378.5)
    )
    bins = atlas.nightly_bins(pts + [dict(pts[0], mode='direct')])
    assert len(bins) == 4
    (pair,) = [b for b in bins if b['count'] == 2]
    assert pair['observation_ids'] == 'a b'
    assert pair['flux_ujy'] == pytest.approx(-3)
    assert pair['error_ujy'] == pytest.approx(1 / 1.25**0.5)
    assert pair['mjd_utc'] == pytest.approx(61377.94)
    assert pair['start_mjd_utc'] == 61377.5


@pytest.fixture
def exports(night):
    directory = night.project / 'data/2026-12-03/photometry'
    directory.mkdir(parents=True)
    return directory


def fetch(night, binned=False):
    return lightcurves.fetch(
        '2026-12-03',
        'AT2026alet',
        12.0,
        -30.0,
        'TNS',
        project_root=night.project,
        atlas_bin_nightly=binned,
    )


def test_local_export_survives_broker_failure_and_rebuild_checks_csv(night, exports, monkeypatch):
    def offline(*args, **kwargs):
        raise OSError('offline')

    monkeypatch.setattr(lightcurves.subprocess, 'run', offline)
    monkeypatch.setattr(lightcurve_plots, 'draw', lambda *_: None)
    file = exports / '2026alet.atlas.txt'
    file.write_text(HEADER + row() + row('b', flux=1))
    first = fetch(night)
    saved = first.read_bytes()
    assert 'bins' not in json.loads(saved)['atlas']
    path = fetch(night, True)
    data = json.loads(path.read_text())
    assert first.read_bytes() == saved and first != path
    assert data['status'] == 'available'
    assert data['atlas']['sources'][0]['sha256'] == sha256(file)
    assert data['atlas']['bins'][0]['flux_ujy'] == -2
    assert len(data['atlas']['points']) == 2
    with path.with_name('atlas.csv').open() as stream:
        assert [r['flux_ujy'] for r in csv.DictReader(stream)] == ['-5.0', '1.0']
    file.unlink()
    page = SimpleNamespace(root=night.root, night='2026-12-03', download=lambda p, label: p.name)
    html = lightcurves.panel(page, 'AT2026alet')
    assert 'lightcurve.json' in html
    assert 'atlas-nightly.csv' in html and 'atlas.csv' in html and '2 difference' in html
    path.with_name('atlas-nightly.csv').write_text('tampered')
    assert 'failed verification' in lightcurves.panel(page, 'AT2026alet')


def test_wrong_position_never_mixes_with_ztf_or_direct(night, exports, monkeypatch):
    monkeypatch.setattr(
        lightcurves.subprocess,
        'run',
        lambda *a, **k: SimpleNamespace(stdout=json.dumps(payload()), returncode=0),
    )
    monkeypatch.setattr(lightcurve_plots, 'draw', lambda *_: None)
    (exports / '2026alet.atlas.txt').write_text(HEADER + row(ra=12.02))
    (exports / '2026alet.atlas.direct.txt').write_text(HEADER + row(flux=340))
    data = json.loads(fetch(night).read_text())
    assert [p['survey'] for p in data['points']] == ['ztf']
    assert [p['mode'] for p in data['atlas']['points']] == ['direct']
    assert any('outside target match radius' in w for w in data['warnings'])


def test_plot_keeps_direct_and_tns_separate_and_shows_all_signed_points(tmp_path, monkeypatch):
    captured = []
    monkeypatch.setattr(
        lightcurve_plots.style, 'savefig_light', lambda fig, *a, **k: captured.append(fig)
    )
    points, _ = parse(HEADER + row(mjd=61000.0) + row('b', band='c', flux=12))
    points.append(dict(points[0], mode='direct', flux_ujy=300))
    tns = [dict(band='cyan-ATLAS', mjd_utc=61378.0, magnitude=18.0, error=0.1)]
    lightcurve_plots.draw(
        dict(points=[], atlas=dict(points=points), tns=tns, spectrum_mjd_utc=[61378.2], target='Test'),
        tmp_path,
    )
    zoom, full, direct, submitted = captured[0].axes
    assert zoom.get_xlim() == pytest.approx((-90, 30))
    assert submitted.yaxis_inverted() and not direct.child_axes

    def markers(ax):
        return [line for line in ax.lines if line.get_marker() == 'D']

    assert sorted(y for line in markers(full) for y in line.get_ydata()) == [-5, 12]
    assert list(markers(direct)[0].get_ydata()) == [300]
    assert to_rgba(markers(zoom)[0].get_markeredgecolor()) == to_rgba(
        markers(submitted)[0].get_markerfacecolor()
    )
    assert {to_rgba(line.get_markeredgecolor()) for line in markers(full)} == {
        to_rgba('xkcd:dodger blue'),
        to_rgba('xkcd:red'),
    }
