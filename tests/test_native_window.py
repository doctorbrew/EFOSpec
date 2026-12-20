"""Window expansion may add calibrated room, never relax scientific gates."""
import json
import pytest

from efospec import native_reduction
from efospec.local_sky import BackgroundSupportError


def test_native_window_expands_only_for_unplaceable_bands(tmp_path, monkeypatch):
    calls=[]
    def prepare(frame, associations, directory, position, cached, **options):
        width=options['spatial_half_width'];calls.append((width,cached))
        if width==100:
            (directory/'calibration').mkdir()
            (directory/'calibration/calibration.json').write_text('{}')
            raise BackgroundSupportError('insufficient room',trials=[dict(status='geometry_unavailable')])
        return dict(engine=dict(background_fit={}))
    monkeypatch.setattr(native_reduction,'_prepare_window',prepare)
    result=native_reduction.prepare({}, {}, tmp_path, 548., adaptive_window=True)
    assert calls==[(100,None),(150,tmp_path/'calibration')]
    saved=json.loads((tmp_path/'window-attempts.json').read_text())
    assert [a['status'] for a in saved]==['failed','extracted']
    assert result['engine']['background_fit']['window_attempts']==saved


@pytest.mark.parametrize('review,trial', [(None,'fit_failed'), ({'explicit':True},'geometry_unavailable')])
def test_solver_failure_and_reviewed_geometry_do_not_resize(tmp_path, monkeypatch, review, trial):
    calls=[]
    def prepare(*args, **options):
        calls.append(options['spatial_half_width'])
        raise BackgroundSupportError('scientific check failed',trials=[dict(status=trial)])
    monkeypatch.setattr(native_reduction,'_prepare_window',prepare)
    with pytest.raises(BackgroundSupportError) as caught:
        native_reduction.prepare({}, {}, tmp_path, 548., adaptive_window=True, reviewed_source=review)
    assert calls==[100]
    # Failure evidence remains serializable; no self-referential diagnostics.
    assert json.loads(json.dumps(caught.value.diagnostics))['window_attempts'][0]['status']=='failed'


@pytest.mark.parametrize('drift,review,expected', [(.85,None,[0,1]),(1.1,None,[0]),(.7,{},[0])])
def test_trace_drift_only_retries_once_for_small_automatic_changes(tmp_path, monkeypatch, drift, review, expected):
    calls = []
    def prepare(frame, associations, destination, position, cached, **options):
        calls.append(options['trace_padding'])
        assert options['spatial_half_width'] == 100
        assert destination == (tmp_path if len(calls) == 1 else tmp_path/'trace-padding-retry')
        raise BackgroundSupportError('trace crossed band', maximum_trace_change_pixels=drift)
    monkeypatch.setattr(native_reduction, '_prepare_window', prepare)
    with pytest.raises(BackgroundSupportError, match='trace crossed band') as caught:
        native_reduction.prepare({}, {}, tmp_path, 548., adaptive_window=True, reviewed_source=review)
    assert calls == expected
    assert [a['trace_padding_pixels'] for a in caught.value.diagnostics['window_attempts']] == expected
