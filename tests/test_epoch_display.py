"""Terminal presentation must retain diagnostics and scientific exit statuses."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from efospec.epoch_display import EpochDisplay


def event(kind, **details):
    return ('@EFOSPEC '+json.dumps(dict(kind=kind, **details))+'\n').encode()


def test_split_utf8_warnings_and_unterminated_crash_are_visible():
    output = io.StringIO()
    display = EpochDisplay('2026-12-08', stream=output)
    payload = (b'    [INFO] - metadata.py:_build:252 - Building metadata for 16 files.\n'
               + '    [WARNING] - trace.py:fit:12 - Résiduals need review\n'.encode() * 2
               + b'Unexpected native abort without newline')
    for byte in payload:
        display.feed(2, bytes([byte]))
    display.flush()
    display.finish(7)
    text = output.getvalue()
    assert 'Warning: Résiduals need review' in text
    assert '1 repeated messages' in text
    assert 'Unexpected native abort without newline' in text
    assert 'Result: Failed or interrupted' in text


@pytest.mark.parametrize('verbose', [False, True])
def test_nested_worker_output_is_saved_and_compact_mode_keeps_failures(tmp_path, verbose):
    nested = """
from efospec.progress import workflow_event, progress
workflow_event('exposure_start', index=1, total=7, object='Feige110', raw='/data/EFOSC.example.fits')
progress('Calibration: build from raw; /data/EFOSC.example.fits')
workflow_event('exposure_step', step='Calibration', detail='built from raw')
workflow_event('exposure_step', step='Counts export')
print('    [INFO] - metadata.py:_build:252 - Building metadata for 16 files.', flush=True)
print('    [WARNING] - trace.py:fit:12 - Background needs review', flush=True)
print('    [WARNING] - trace.py:fit:12 - Background needs review', flush=True)
workflow_event('exposure_end', status='counts_extracted', pending=['Flux response unavailable'])
print('{"status":"partial","details":"saved worker JSON"}', flush=True)
raise SystemExit(1)
"""
    worker = f"""
from efospec.progress import workflow_event, streaming_run
import sys
workflow_event('start', steps=['reduce'], targets=None, calibration='same-night', python=sys.executable, output='/revision')
workflow_event('stage_start', stage='reduce')
workflow_event('plan', process=7, retained=16)
with open({str(tmp_path/'worker.log')!r}, 'w') as log:
    result = streaming_run([sys.executable, '-c', {nested!r}], stdout=log)
workflow_event('stage_end', stage='reduce', result=dict(status='partial', spectra=0, review_counts=1, failed=1), elapsed=1.5)
workflow_event('finish', status='partial', report='/night/index.html')
raise SystemExit(result.returncode)
"""
    args = ['2026-12-08'] + (['--verbose'] if verbose else [])
    parent = ("from efospec.progress import supervised; import sys; "
              f"raise SystemExit(supervised([sys.executable,'-c',{worker!r}],{args!r},"
              f"project_root={str(tmp_path)!r},epoch=True))")
    result = subprocess.run([sys.executable, '-c', parent], capture_output=True, text=True, timeout=15)
    assert result.returncode == 1, result.stderr
    transcript = next(tmp_path.glob('runs/2026-12-08/efospec/logs/*.log')).read_text()
    assert 'Building metadata for 16 files.' in transcript
    assert 'saved worker JSON' in transcript
    assert (tmp_path/'worker.log').read_text().count('Background needs review') == 2
    if verbose:
        assert 'Building metadata for 16 files.' in result.stderr
        assert not result.stdout
        assert '@EFOSPEC ' not in result.stderr
    else:
        assert not result.stderr
        assert 'Building metadata' not in result.stdout
        assert 'saved worker JSON' not in result.stdout
        assert 'Exposure 1/7: Feige110' in result.stdout
        assert 'Retained:   16 verified successes' in result.stdout
        assert result.stdout.count('Warning: Background needs review') == 1
        assert 'Warning: Flux response unavailable' in result.stdout
        assert 'Status: counts extracted' in result.stdout
        assert 'Calibration: done · built from raw' in result.stdout
        assert 'Counts export: done' in result.stdout
        assert 'Result: Partial' in result.stdout
        assert 'Exit code:  1' in result.stdout
        assert 'Transcript:' in result.stdout and 'Report:     /night/index.html' in result.stdout


def test_heartbeat_works_while_suppressed_diagnostics_continue(monkeypatch):
    now = [0.]
    monkeypatch.setattr('efospec.epoch_display.time.monotonic', lambda: now[0])
    output = io.StringIO()
    display = EpochDisplay('2026-12-08', stream=output)
    display.feed(2, event('start', steps=['reduce'], targets=None, calibration='same-night', python='python', output='/revision'))
    display.feed(2, event('stage_start', stage='reduce'))
    now[0] = 31.
    display.feed(2, b'[INFO] - Internal iteration\n')
    display.heartbeat()
    assert 'Reduction: still running · 31 s' in output.getvalue()


@pytest.mark.parametrize('entry', ['script', 'cli'])
def test_real_entrypoint_help_and_missing_input_remain_readable(tmp_path, entry):
    root = Path(__file__).resolve().parents[1]
    prefix = ([sys.executable, str(root/'scripts/reduce_epoch.py')] if entry == 'script'
              else [sys.executable, '-m', 'efospec', 'night'])
    env = dict(os.environ, PYTHONPATH=str(root/'src'))
    env.pop('EFOSPEC_TRANSCRIPT_ACTIVE', None)
    help_result = subprocess.run([*prefix, '--help', '--project-root', str(tmp_path)],
                                 capture_output=True, text=True, env=env, timeout=15)
    assert help_result.returncode == 0
    assert '--verbose' in help_result.stdout
    missing = subprocess.run([*prefix, '2026-12-08', '--project-root', str(tmp_path)],
                             capture_output=True, text=True, env=env, timeout=15)
    assert missing.returncode == 2
    assert 'raw directory missing' in missing.stdout
    assert 'Result: Failed or interrupted' in missing.stdout
    assert 'Exit code:  2' in missing.stdout


def test_post_run_report_diagnostics_use_the_same_view():
    from efospec.progress import diagnostic_tee
    output, log = io.StringIO(), io.StringIO()
    display = EpochDisplay('2026-12-08', stream=output)
    display.flush()
    with diagnostic_tee(log, terminal=display.as_stream()):
        print('[INFO] - Building report')
        print('[WARNING] - Missing preview')
    display.flush()
    assert 'Building report' in log.getvalue() and 'Missing preview' in log.getvalue()
    assert 'Building report' not in output.getvalue()
    assert 'Warning: Missing preview' in output.getvalue()


def test_same_warning_remains_visible_for_each_exposure():
    output = io.StringIO()
    display = EpochDisplay('2026-12-08', stream=output)
    for index in (1, 2):
        display.feed(2, event('exposure_start', index=index, total=2, object='Target', raw=f'/raw/{index}.fits'))
        display.feed(2, b'[WARNING] - Background needs review\n' * 2)
    assert output.getvalue().count('Warning: Background needs review') == 2
    assert display.repeated_warnings == 2
