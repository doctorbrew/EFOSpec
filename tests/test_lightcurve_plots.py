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
    for ax in captured[0].axes:
        markers = [line for line in ax.lines if line.get_marker() in ('s', 'o')]
        assert len(markers) == 1
        assert to_rgba(markers[0].get_markerfacecolor()) == to_rgba('#228B22')
        assert to_rgba(ax.get_legend().get_texts()[0].get_color()) == to_rgba('#228B22')
        lines = [line for line in ax.lines if line.get_label() == 'TNS discovery']
        assert len(lines) == bool(discovery)
        if discovery:
            assert list(lines[0].get_xdata()) == [0., 0.]
        assert list(markers[0].get_xdata()) == ([.5] if discovery else [-3.25])
        spectra = [line for line in ax.lines if line.get_label() == 'NTT spectrum']
        assert list(spectra[0].get_xdata()) == ([3.75, 3.75] if discovery else [0., 0.])
        assert ('Days since TNS discovery' if discovery else 'Days since NTT spectrum') in ax.get_xlabel()
    assert captured[0].axes[1].yaxis_inverted()


def test_tns_filter_aliases_keep_canonical_colours():
    assert lightcurve_plots.filter_color('TNS', 'cyan-ATLAS') == '#00BFFF'
    assert lightcurve_plots.filter_color('TNS', 'orange-ATLAS') == '#FF4500'
    assert lightcurve_plots.filter_color('ZTF', 'r') == '#DC143C'
