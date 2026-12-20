"""Discovery timing and consistent filter encoding across photometry panels."""
import pytest
from matplotlib.colors import to_rgba

from efospec import lightcurve_plots, lightcurves, tns_discovery


def test_discovery_uses_tns_timestamp_in_utc(monkeypatch, tmp_path):
    monkeypatch.setattr(tns_discovery, 'load_discovery', lambda *args: {
        '2026alet': dict(discovery_date='2026-11-30 11:52:09.120', name='2026alet')})
    record = lightcurves.discovery_context(tmp_path, '2026-12-03', 'AT2026alet')
    assert record['mjd_utc'] == pytest.approx(61374 + (11*3600+52*60+9.12)/86400)
    assert lightcurves.discovery_context(tmp_path, '2026-12-03', 'ATother') is None


@pytest.mark.parametrize('discovery', [None, dict(mjd_utc=61374.5, discovery_date='2026-11-30 12:00:00')])
def test_panels_share_filter_encoding_and_discovery_origin(tmp_path, monkeypatch, discovery):
    captured = []
    monkeypatch.setattr(lightcurve_plots.style, 'savefig_light', lambda fig, *a, **k: captured.append(fig))
    data = dict(target='AT2026alet', spectrum_mjd_utc=[61378.25], tns_discovery=discovery,
                points=[dict(survey='ztf', band='g', kind='forced', mjd_utc=61375.,
                             flux_ujy=-5., error_ujy=1.)],
                tns=[dict(band='g-P1', mjd_utc=61375., magnitude=18., error=.1)])
    lightcurve_plots.draw(data, tmp_path)
    flux, tns = captured[0].axes
    for ax in (flux, tns):
        markers = [line for line in ax.lines if line.get_marker() in ('^', 'o')]
        assert len(markers) == 1
        color = markers[0].get_markeredgecolor() if ax is flux else markers[0].get_markerfacecolor()
        assert to_rgba(color) == to_rgba('#228B22')
        assert to_rgba(ax.get_legend().get_texts()[0].get_color()) == to_rgba('#228B22')
        lines = [line for line in ax.lines if line.get_label() == 'TNS discovery']
        assert len(lines) == bool(discovery)
        if discovery:
            assert list(lines[0].get_xdata()) == [0., 0.]
        assert list(markers[0].get_xdata()) == ([.5] if discovery else [-3.25])
        spectra = [line for line in ax.lines if line.get_label() == 'NTT spectrum']
        assert list(spectra[0].get_xdata()) == ([3.75, 3.75] if discovery else [0., 0.])
        assert ('Days since TNS discovery' if discovery else 'Days since NTT spectrum') in ax.get_xlabel()
    assert tns.yaxis_inverted()
    assert tns.yaxis.get_label_position() == 'right'
    assert not flux.child_axes  # A negative-only measurement has no AB equivalent.


def test_tns_filter_aliases_keep_canonical_colours():
    assert lightcurve_plots.filter_color('TNS', 'cyan-ATLAS') == '#00BFFF'
    assert lightcurve_plots.filter_color('TNS', 'orange-ATLAS') == '#FF4500'
    assert lightcurve_plots.filter_color('ZTF', 'r') == '#DC143C'


def test_survey_shapes_measurement_fill_and_positive_ab_ticks(monkeypatch, tmp_path):
    captured = []
    monkeypatch.setattr(lightcurve_plots.style, 'savefig_light', lambda fig, *a, **k: captured.append(fig))
    points = [dict(survey=survey, band='r', kind=kind, mjd_utc=60000.+i,
                   flux_ujy=100 if i else -10, error_ujy=2.)
              for survey in ('ztf', 'lsst') for i, kind in enumerate(('forced', 'detection'))]
    points.append(dict(survey='ztf', band='g', kind='limit', mjd_utc=59999., limit_ujy=50.))
    lightcurve_plots.draw(dict(points=points, tns=[], spectrum_mjd_utc=[60002.], target='Test'), tmp_path)
    ax = captured[0].axes[0]
    assert 'alert' not in ax.get_title().lower()
    assert ax.get_ylim()[0] < -10
    for shape in ('o', 's'):
        forced, alert = [line for line in ax.lines if line.get_marker() == shape]
        assert to_rgba(forced.get_markerfacecolor())[-1] == 0
        assert forced.get_markeredgewidth() == 2
        assert to_rgba(forced.get_markeredgecolor()) == to_rgba(alert.get_markerfacecolor())
        assert to_rgba(alert.get_markerfacecolor()) == to_rgba('xkcd:red')
        assert alert.get_markeredgecolor() == 'xkcd:dark'
        assert alert.get_markeredgewidth() == .1
    assert any(line.get_marker() == 'v' for line in ax.lines)
    right, = ax.child_axes
    assert 'AB magnitude' in right.get_ylabel()
    assert len(right.get_yticks()) >= 2
    for flux, label in zip(right.get_yticks(), right.get_yticklabels()):
        assert flux > 0
        assert flux == pytest.approx(10**((23.9-float(label.get_text()))/2.5))
        assert label.get_fontsize() == pytest.approx(23.4)
