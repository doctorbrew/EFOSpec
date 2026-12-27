"""Concurrent downloads with controlled response ordering and no network traffic."""
import json
from pathlib import Path
from threading import Barrier, Event, get_ident
from unittest.mock import MagicMock

import pytest
import requests

from efospec.download import DownloadError, ESOClient, TemporaryFailure, download_night
from efospec.inventory import sha256
from test_download import ID, file_responses, raw, response, row

NIGHT = '2026-10-29'
IDS = [ID[:-1] + str(i) for i in range(3, 9)]


def archive(ids):
    client = MagicMock(auth_mode='anonymous')
    client.query.return_value = [row(i) for i in ids]
    client.get.side_effect = file_responses({i: raw(i) for i in ids})
    return client


def test_default_workers_use_private_sessions_and_checkpoint_out_of_order(tmp_path, monkeypatch):
    client = ESOClient(environ={'ESO_TOKEN': 'test-token'}, read_timeout=37)
    monkeypatch.setattr(client, 'query', lambda *args: [row(i) for i in IDS])
    sessions = []
    barrier = Barrier(3, timeout=5)
    released = Event()
    coordinator = get_ident()
    finished = []

    def make_session():
        session = MagicMock()
        sessions.append(session)

        def get(url, **options):
            assert not session.trust_env
            assert options['headers'] == {'Authorization': 'Bearer test-token'}
            assert options['timeout'] == (45, 37) and not options['allow_redirects']
            identifier = url.split('/')[-1]
            if identifier in IDS[:3]:
                barrier.wait()
                if identifier == ID:
                    assert released.wait(5)
            return response(raw(identifier))

        session.get.side_effect = get
        return session

    def event(kind, **data):
        assert get_ident() == coordinator
        if kind == 'transferred':
            finished.append(data['entry']['dp_id'])
            saved = (tmp_path/NIGHT/'download-manifest.json').read_text()
            assert 'test-token' not in saved
            records = json.loads(saved)['files']
            assert [r['dp_id'] for r in records] == IDS
            assert sum(r['status'] == 'complete' for r in records) == len(finished)
            released.set()

    monkeypatch.setattr(requests, 'Session', make_session)
    try:
        result = download_night(NIGHT, output_root=tmp_path, client=client, events=event)
    finally:
        client.close()
    assert finished[0] != ID and sorted(finished) == IDS
    assert len(sessions) == 3
    for session in sessions:
        session.close.assert_called_once()
    assert result['downloaded'] == len(IDS)
    assert result['transferred_bytes'] == len(IDS)*len(raw())
    for item in json.loads(Path(result['manifest']).read_text())['files']:
        assert sha256(tmp_path/NIGHT/item['path']) == item['sha256']


def test_retry_only_transient_file_then_resume_without_duplicates(tmp_path):
    client = archive(IDS[:2])
    calls = []

    def get(url, *, stream):
        key = url.split('/')[-1]
        calls.append(key)
        if key == ID and calls.count(key) == 1:
            raise TemporaryFailure('unavailable')
        if key != ID:
            raise DownloadError('denied')
        return response(raw(key))

    client.get.side_effect = get
    result = download_night(NIGHT, output_root=tmp_path, client=client, workers=2)
    assert (result['downloaded'], result['failed']) == (1, 1)
    assert [r['attempts'] for r in json.loads(Path(result['manifest']).read_text())['files']] == [2, 1]
    assert len(calls) == 3
    client = archive(IDS[:2])
    resumed = download_night(NIGHT, output_root=tmp_path, client=client)
    assert (resumed['reused'], resumed['downloaded']) == (1, 1)
    assert client.get.call_count == 1 and client.get.call_args.args[0].endswith(IDS[1])


def test_cancel_after_first_checkpoint_releases_lock_and_resumes(tmp_path):
    client = archive(IDS)
    started = Barrier(2, timeout=5)
    fetch = client.get.side_effect

    def get(url, *, stream):
        started.wait()
        return fetch(url, stream=stream)

    def interrupt(kind, **kwargs):
        if kind == 'transferred':
            raise KeyboardInterrupt

    client.get.side_effect = get
    with pytest.raises(KeyboardInterrupt):
        download_night(NIGHT, output_root=tmp_path, client=client, workers=2, events=interrupt)
    assert client.get.call_count == 2
    assert not list((tmp_path/NIGHT).glob('.download*'))
    completed = set((tmp_path/NIGHT).glob('*.fits'))
    assert 1 <= len(completed) <= 2
    client = archive(IDS)
    result = download_night(NIGHT, output_root=tmp_path, client=client, workers=1)
    assert result['complete'] == len(IDS) and result['reused'] == len(completed)
    assert client.get.call_count == len(IDS) - len(completed)


@pytest.mark.parametrize('status,delay,retries', [(403, None, 2), (429, '120', 2), (503, None, 0)])
def test_no_early_or_disabled_retry(tmp_path, monkeypatch, status, delay, retries):
    client = ESOClient(environ={})
    monkeypatch.setattr(client, 'query', lambda *args: [row()])
    failure = response(b'private-response-body', status)
    failure.headers = {'Retry-After': delay} if delay else {}
    monkeypatch.setattr(client.session, 'get', MagicMock(return_value=failure))
    try:
        result = download_night(NIGHT, output_root=tmp_path, client=client, retries=retries)
    finally:
        client.close()
    assert client.session.get.call_count == 1 and result['failed'] == 1
    assert 'private-response-body' not in Path(result['manifest']).read_text()


@pytest.mark.parametrize('option,value', [('workers', 0), ('workers', 7), ('workers', 1.0),
                                           ('retries', -1), ('retries', 6)])
def test_invalid_options_rejected_before_query(tmp_path, option, value):
    client = archive([ID])
    with pytest.raises(DownloadError):
        download_night(NIGHT, output_root=tmp_path, client=client, **{option: value})
    client.query.assert_not_called()


def test_long_retry_after_defers_queued_files_without_requesting_them(tmp_path):
    client = archive(IDS)
    gate = Barrier(2, timeout=5)

    def throttled(url, *, stream):
        gate.wait()
        raise TemporaryFailure('throttled', retry_after='120')

    client.get.side_effect = throttled
    result = download_night(NIGHT, output_root=tmp_path, client=client, workers=2)
    assert result['status'] == 'incomplete' and result['failed'] == len(IDS)
    assert client.get.call_count == 2
    files = json.loads(Path(result['manifest']).read_text())['files']
    assert [r['attempts'] for r in files] == [1, 1, 0, 0, 0, 0]
    assert all('resume' in r['error'] for r in files)


def test_http_throttle_pauses_before_retrying(tmp_path, monkeypatch):
    client = ESOClient(environ={})
    monkeypatch.setattr(client, 'query', lambda *args: [row()])
    failure = response(b'busy', 429)
    failure.headers = {'Retry-After': '1'}
    get = MagicMock(side_effect=[failure, response(raw())])
    monkeypatch.setattr(client.session, 'get', get)
    try:
        result = download_night(NIGHT, output_root=tmp_path, client=client)
    finally:
        client.close()
    assert result['downloaded'] == 1 and get.call_count == 2
    assert json.loads(Path(result['manifest']).read_text())['files'][0]['attempts'] == 2
