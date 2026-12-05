"""Offline transport regressions: identity, immutable revisions and failure records."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import sys

import pytest
from efospec import argus_worker, lightcurves, tns_discovery
from test_lightcurves import payload
from test_tns_discovery import response


@pytest.fixture
def night(tmp_path):
    root = tmp_path/'runs/2026-12-03/efospec'
    revision = root/'nightly/r1'
    revision.mkdir(parents=True)
    (root/'nightly/current.json').write_text(json.dumps({'night': '2026-12-03', 'revision': 'r1'}))
    inventory = revision/'observing-log.json'
    inventory.write_text(json.dumps({'frames': [
        {'role': 'science', 'metadata': {'OBJECT': 'AT2026alet', 'MJD-OBS': 61378.}},
        {'role': 'standard_candidate', 'metadata': {'OBJECT': 'standard'}}]}))
    repo = tmp_path/'ARGUS'
    adapter = repo/'backend/adapters/babamul_adapter.py'
    adapter.parent.mkdir(parents=True)
    adapter.write_text('# fixture adapter')
    return SimpleNamespace(project=tmp_path, root=root, revision=revision, inventory=inventory, repo=repo)


def fetch_lc(night):
    return lightcurves.fetch('2026-12-03', 'AT2026alet', 12., -30., 'TNS', night.repo,
                            project_root=night.project, argus_python='/fixture/python')


def test_lightcurve_revisions_keep_raw_evidence_and_failed_latest_attempt(night, monkeypatch):
    from efospec import lightcurve_plots
    monkeypatch.setattr(lightcurve_plots, 'draw', lambda data, folder: (folder/'FitLightcurve.jpg').write_bytes(b'fixture'))
    calls = []
    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload()))
    monkeypatch.setattr(lightcurves.subprocess, 'run', run)
    first = fetch_lc(night)
    before = first.read_bytes()
    record = json.loads(before)
    assert record['status'] == 'available' and record['spectrum_mjd_utc'] == [61378.]
    assert record['coordinate_source'] == 'TNS' and record['points'][0]['flux_ujy'] > 0
    assert calls[0][0][0] == '/fixture/python' and calls[0][1]['timeout'] == 240
    assert 'flux_ujy' in first.with_name('photometry.csv').read_text()
    page = SimpleNamespace(root=night.root, night='2026-12-03',
        download=lambda p, label: label, figure=lambda p, label: label)
    assert 'AT2026alet / Light curve' in lightcurves.panel(page, 'AT2026alet')
    def fail(*args, **kwargs):
        raise lightcurves.subprocess.TimeoutExpired('fixture', 240)
    monkeypatch.setattr(lightcurves.subprocess, 'run', fail)
    last = fetch_lc(night)
    assert last != first and first.read_bytes() == before
    saved = json.loads(last.read_text())
    assert saved['status'] == 'unavailable' and 'TimeoutExpired' in saved['warnings'][-1]
    assert 'unavailable' in lightcurves.panel(page, 'AT2026alet')
    night.inventory.write_text('{}')
    assert 'failed verification' in lightcurves.panel(page, 'AT2026alet')


@pytest.mark.parametrize('kind', ['malformed', 'nonzero', 'plot_failure'])
def test_worker_or_plot_failures_are_archived_without_promoting_photometry(night, monkeypatch, kind):
    from efospec import lightcurve_plots
    def draw(*args):
        raise RuntimeError('fixture plot failure')
    monkeypatch.setattr(lightcurve_plots, 'draw', draw)
    data = 'not JSON' if kind == 'malformed' else json.dumps(payload())
    monkeypatch.setattr(lightcurves.subprocess, 'run', lambda *a, **k:
        SimpleNamespace(returncode=1 if kind == 'nonzero' else 0, stdout=data))
    record = json.loads(fetch_lc(night).read_text())
    assert record['warnings']
    assert record['status'] == ('available' if kind == 'plot_failure' else 'unavailable')
    assert 'raw.json' in record['files']


def test_attach_preserves_prior_portable_report_and_other_sources(night, monkeypatch):
    root = night.root
    original = '<html>2026-12-03<article id="spectrum-1"><h3>AT2026alet · Gr13</h3>data</article><article id="spectrum-2"><h3>SNother · Gr11</h3>other</article></html>'
    (root/'index-portable.html').write_text(original)
    monkeypatch.setattr(lightcurves, 'panel', lambda *a: '<details class="lightcurve">saved context</details>')
    result = lightcurves.attach('2026-12-03', 'AT2026alet', night.project)
    assert Path(result['previous_portable']).read_text() == original
    assert result['source_cards'] == 1
    updated = (root/'index-portable.html').read_text()
    assert '<h3>SNother · Gr11</h3>other</article>' in updated
    assert 'saved context' in updated


@pytest.mark.parametrize('change', ['coordinates', 'pointer', 'target', 'adapter'])
def test_lightcurve_fetch_rejects_invalid_inputs_before_running_worker(night, monkeypatch, change):
    monkeypatch.setattr(lightcurves.subprocess, 'run', lambda *a, **k: pytest.fail('worker must not start'))
    if change == 'pointer':
        (night.root/'nightly/current.json').write_text(json.dumps({'night':'2026-12-02','revision':'r1'}))
    elif change == 'target':
        night.inventory.write_text(json.dumps({'frames': []}))
    elif change == 'adapter':
        (night.repo/'backend/adapters/babamul_adapter.py').unlink()
    with pytest.raises(ValueError):
        if change == 'coordinates':
            lightcurves.fetch('2026-12-03','AT2026alet',400.,0.,'TNS',night.repo,project_root=night.project)
        else:
            fetch_lc(night)


def test_tns_fetch_preserves_success_failure_and_previous_pointer(night, monkeypatch, capsys):
    import requests
    for key in ('TNS_API_KEY','TNS_BOT_ID','TNS_BOT_NAME'):
        monkeypatch.setenv(key, 'fixture-secret')
    night.inventory.write_text(json.dumps({'frames': [
        {'role':'science','metadata':{'OBJECT':'AT2026alet'}},
        {'role':'science','metadata':{'OBJECT':'SN2026test'}},
        {'role':'science','metadata':{'OBJECT':'AT2026alet'}}]}))
    requests_seen = []
    class Session:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def post(self, url, **kwargs):
            name = json.loads(kwargs['data']['data'])['objname']
            requests_seen.append(name)
            if name == '2026test': raise requests.HTTPError('fixture-secret must not be logged')
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: response(name))
    monkeypatch.setattr(requests, 'Session', Session)
    sleeps = []
    monkeypatch.setattr(tns_discovery.time, 'sleep', sleeps.append)
    first = tns_discovery.fetch_discovery('2026-12-03', night.project)
    pointer = night.root/'classifications/discovery-current.json'
    original = pointer.read_bytes()
    second = tns_discovery.fetch_discovery('2026-12-03', night.project)
    assert requests_seen == ['2026alet','2026test']*2 and sleeps == [2,2]
    assert first != second
    last = night.root/second['objects']['2026alet']['path']
    assert last.with_name('previous-pointer.json').read_bytes() == original
    assert set(tns_discovery.load_discovery(night.root,'2026-12-03')) == {'2026alet'}
    failed = json.loads((night.root/second['objects']['2026test']['path']).read_text())
    assert failed['status']=='unavailable' and failed['error_type']=='HTTPError'
    assert 'fixture-secret' not in capsys.readouterr().out
    assert 'fixture-secret' not in json.dumps(failed)


def test_tns_missing_credentials_creates_no_revision(night, monkeypatch):
    for key in ('TNS_API_KEY','TNS_BOT_ID','TNS_BOT_NAME'):
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(ValueError,match='are required'):
        tns_discovery.fetch_discovery('2026-12-03',night.project)
    assert not (night.root/'classifications').exists()


@pytest.mark.parametrize('case,expected', [('single','retrieved'),('empty','no_match'),
    ('ambiguous','ambiguous'),('truncated','truncated_search'),('error','unavailable')])
def test_argus_requires_unique_cone_match_and_sanitizes_errors(tmp_path, monkeypatch, case, expected):
    monkeypatch.setattr(sys, 'path', list(sys.path))
    monkeypatch.setitem(sys.modules,'dotenv',SimpleNamespace(load_dotenv=lambda *a,**k: None))
    monkeypatch.setitem(sys.modules,'schema',SimpleNamespace(FilterParams=SimpleNamespace))
    seen = []
    class Client:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self,*args): pass
        async def get(self,url,**kwargs):
            seen.append(url)
            return SimpleNamespace(raise_for_status=lambda:None,json=lambda:{'objectId':'one/slash'})
    monkeypatch.setitem(sys.modules,'httpx',SimpleNamespace(AsyncClient=Client))
    async def search(client,survey,filters):
        assert 0 <= filters.ra_min < 360 and 0 <= filters.ra_max < 360
        if case=='error': raise RuntimeError('secret token')
        if case=='truncated': return [{}]*500
        rows = [{'objectId':'far','candidate':{'ra':1.,'dec':0.}}, {'objectId':'missing'}]
        if case in ('single','ambiguous'):
            rows.append({'objectId':'one/slash','candidate':{'ra':.00001,'dec':0.}})
        if case=='ambiguous':
            rows.append({'objectId':'two','candidate':{'ra':359.99999,'dec':0.}})
        return rows
    monkeypatch.setitem(sys.modules,'adapters.babamul_adapter',SimpleNamespace(
        _fetch_survey=search,BABAMUL_BASE='https://fixture.invalid',_auth_headers=lambda:{}))
    result = asyncio.run(argus_worker.retrieve(tmp_path,0.,0.,2.))
    assert {r['status'] for r in result['surveys'].values()} == {expected}
    assert 'secret token' not in json.dumps(result)
    if case=='single':
        assert len(seen)==2 and all('/one%2Fslash' in url for url in seen)
    else:
        assert not seen
