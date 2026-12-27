"""Downloader contracts; no real credentials or external downloads in CI."""
from contextlib import redirect_stdout, redirect_stderr
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import numpy as np
from astropy.io import fits
from astropy.table import Table
from astropy.time import Time
import requests

from efospec.download import (DownloadError, ESOClient, TAP, DATALINK, FILES,
    download_night, fetch_file, file_url, night_bounds, table_rows)

ID = 'EFOSC.2026-10-30T02:42:46.563'
CAL = 'EFOSC.2026-10-25T09:00:00.000'


def row(identifier=ID):
    return dict(dp_id=identifier, date_obs='2026-10-30T02:42:46.562',
                dp_cat='SCIENCE', dp_type='OBJECT', dp_tech='SPECTRUM', prog_id='117.29T8.002')


def raw(identifier=ID, observed='2026-10-30T02:42:46.562'):
    stream = io.BytesIO()
    fits.PrimaryHDU(np.ones((10, 10), dtype=np.int16), fits.Header({
        'INSTRUME': 'EFOSC', 'ARCFILE': identifier+'.fits', 'DATE-OBS': observed})).writeto(stream)
    return stream.getvalue()


def response(payload, status=200):
    result = MagicMock(status_code=status, content=payload)
    result.__enter__.return_value = result
    result.iter_content.return_value = [payload]
    return result


def file_responses(files):
    """Match the requested exposure even when the calibration arrives first."""
    def get(url, *, stream):
        payload = files[url.removeprefix(FILES)]
        if isinstance(payload, Exception):
            raise payload
        return response(payload)
    return get


def table_bytes(rows):
    stream = io.BytesIO()
    Table(rows=rows).write(stream, format='votable')
    return stream.getvalue()


class DownloaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.client = MagicMock(auth_mode='anonymous')
        self.client.query.return_value = [row()]
        self.client.get.return_value = response(raw())

    def test_date_validation_and_year_rollover(self):
        self.assertEqual(night_bounds('2026-12-31'), ('2026-12-31T12:00:00', '2027-01-01T12:00:00'))
        for night in ('../escape', '2026-02-30', '2026-1-01', '2026-10-29T00:00:00'):
            with self.subTest(night=night), self.assertRaises(ValueError):
                night_bounds(night)

    def test_query_selects_half_open_noon_interval_and_optional_programme(self):
        with ESOClientForTest() as client:
            client.session.get.return_value = response(table_bytes([row()]))
            self.assertEqual(len(client.query('2026-10-29', '117.29T8.002', True)), 1)
            query = client.session.get.call_args.kwargs['params']['QUERY']
            self.assertIn(f"mjd_obs >= {Time('2026-10-29T12:00:00').mjd}", query)
            self.assertIn(f"mjd_obs < {Time('2026-10-30T12:00:00').mjd}", query)
            self.assertIn("prog_id='117.29T8.002'", query)
            self.assertIn("dp_tech='SPECTRUM'", query)
            with self.assertRaises(DownloadError):client.query('2026-10-29', "x' OR 1=1")

    def test_query_rejects_offnight_metadata(self):
        with ESOClientForTest() as client:
            client.session.get.return_value = response(table_bytes([dict(row(), date_obs='2026-10-30T12:00:00')]))
            with self.assertRaisesRegex(DownloadError, 'outside'):client.query('2026-10-29')

    def test_password_auth_is_only_sent_to_file_service_and_redirects_are_refused(self):
        with ESOClientForTest({'ESO_USERNAME': 'testuser', 'ESO_PASSWORD': 'private-test-value'}) as client:
            client.session.get.return_value = response(b'')
            client.get(TAP)
            self.assertIsNone(client.session.get.call_args.kwargs['auth'])
            client.get(file_url(ID))
            kwargs = client.session.get.call_args.kwargs
            self.assertEqual(kwargs['auth'], ('testuser', 'private-test-value'))
            self.assertFalse(kwargs['allow_redirects'])
            self.assertIsNone(kwargs['params'])
            for url in ('http://dataportal.eso.org/dataPortal/file/'+ID,
                        'https://example.org/'+ID, FILES+'../escape'):
                with self.assertRaises(DownloadError):client.get(url)
            client.session.get.return_value = response(b'private-test-value', 302)
            with self.assertRaises(DownloadError) as caught:client.get(file_url(ID))
            self.assertNotIn('private-test-value', str(caught.exception))

    def test_token_and_public_only_modes(self):
        with ESOClientForTest({'ESO_TOKEN': 'test-token'}) as client:
            client.session.get.return_value = response(b'')
            client.get(DATALINK)
            self.assertEqual(client.session.get.call_args.kwargs['headers'], {'Authorization': 'Bearer test-token'})
        client = ESOClient(public_only=True, environ={'ESO_USERNAME': 'user', 'ESO_PASSWORD': 'secret', 'ESO_TOKEN': 'token'})
        self.addCleanup(client.close)
        self.assertEqual(client.auth_mode, 'anonymous')
        self.assertIsNone(client.auth)
        self.assertIsNone(client.token)
        with self.assertRaises(DownloadError):ESOClient(environ={'ESO_USERNAME': 'user'})

    def test_only_the_expected_eso_raw_association_redirect_is_followed(self):
        from efospec.download import CALSELECTOR
        params = {'ID': 'ivo://eso.org/ID?'+ID, 'eso_download': 'calSelector_raw2raw'}
        redirect = response(b'', 303)
        redirect.headers = {'Location': CALSELECTOR+f'?dp_id={ID}&mode=Raw2Raw&responseformat=votable'}
        with ESOClientForTest({'ESO_TOKEN': 'test-token'}) as client:
            client.session.get.side_effect = [redirect, response(b'ok')]
            self.assertEqual(client.get(DATALINK, params=params).content, b'ok')
            self.assertEqual(client.session.get.call_args.args[0], CALSELECTOR)
            client.session.get.side_effect = None
            for location in ('https://example.org/', CALSELECTOR+f'?dp_id={CAL}&mode=Raw2Raw&responseformat=votable'):
                redirect.headers = {'Location': location}
                client.session.get.return_value = redirect
                with self.assertRaisesRegex(DownloadError, 'unexpected'):
                    client.get(DATALINK, params=params)

    def test_denial_and_network_errors_never_echo_server_body_or_request_secret(self):
        with ESOClientForTest() as client:
            client.session.get.return_value = response(b'pretend-secret-in-body', 401)
            with self.assertRaisesRegex(DownloadError, 'Data Access') as caught:client.get(file_url(ID))
            self.assertNotIn('pretend-secret', str(caught.exception))
            client.session.get.side_effect = requests.ConnectionError('pretend-secret-in-error')
            with self.assertRaises(DownloadError) as caught:client.get(file_url(ID))
            self.assertNotIn('pretend-secret', str(caught.exception))

    def test_timeout_reports_elapsed_time_limits_and_retry_without_secrets(self):
        from urllib3.exceptions import ReadTimeoutError
        for error in (requests.ConnectTimeout('pretend-secret'), requests.ReadTimeout('pretend-secret'),
                      requests.ConnectionError(ReadTimeoutError(None, 'private-url', 'pretend-secret'))):
            with self.subTest(error=error), ESOClientForTest() as client:
                client.connect_timeout, client.read_timeout = 60, 120
                client.session.get.side_effect = error
                with patch('efospec.download.time.monotonic', side_effect=[100, 145]), self.assertRaises(DownloadError) as caught:
                    client.get(TAP)
                message = str(caught.exception)
                self.assertIn('ESO Archive request timed out after 45s', message)
                self.assertIn('--connect-timeout 60', message)
                self.assertIn('--read-timeout 120', message)
                self.assertNotIn('pretend-secret', message)
                self.assertEqual(client.session.get.call_args.kwargs['timeout'], (60, 120))

    def test_tls_failure_is_distinct_from_timeout_and_redacted(self):
        with ESOClientForTest() as client:
            client.session.get.side_effect = requests.exceptions.SSLError('pretend-secret')
            with self.assertRaisesRegex(DownloadError, 'TLS connection failed') as caught:
                client.get(TAP)
            self.assertNotIn('pretend-secret', str(caught.exception))

    def test_stream_timeout_is_actionable_and_does_not_accept_partial_fits(self):
        from urllib3.exceptions import ReadTimeoutError
        self.client.get.return_value.iter_content.side_effect = requests.ConnectionError(
            ReadTimeoutError(None, 'private-url', 'pretend-secret'))
        messages = []
        result = download_night('2026-10-29', output_root=self.root, client=self.client, progress=messages.append)
        self.assertEqual(result['failed'], 1)
        self.assertIn('Connecting to ESO Archive: '+TAP, messages[0])
        self.assertTrue(any('--read-timeout' in message for message in messages))
        self.assertFalse(any('pretend-secret' in message or 'private-url' in message for message in messages))
        self.assertFalse(list(self.root.rglob('*.fits')))

    def test_cli_rejects_nonpositive_or_nonfinite_timeouts_before_network(self):
        from efospec.__main__ import main
        for option in ('--connect-timeout', '--read-timeout'):
            for value in ('0', '-1', 'nan', 'inf'):
                with self.subTest(option=option, value=value), patch('efospec.download.download_night') as download:
                    with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                        main(['download', '2026-10-29', option, value])
                    self.assertEqual(caught.exception.code, 2)
                    download.assert_not_called()

    def test_cli_timeout_prints_connection_then_actionable_error_and_releases_lock(self):
        from efospec.__main__ import main
        stderr = io.StringIO()
        with patch('efospec.download.requests.Session') as session:
            session.return_value.get.side_effect = requests.ConnectTimeout('pretend-secret')
            with redirect_stderr(stderr), patch('efospec.download.time.monotonic', side_effect=[100, 160]), self.assertRaises(SystemExit) as caught:
                main(['download', '2026-10-29', '--json', '--public-only', '--dry-run',
                      '--output-root', str(self.root), '--connect-timeout', '60', '--read-timeout', '120'])
        self.assertEqual(caught.exception.code, 2)
        lines = stderr.getvalue().splitlines()
        self.assertEqual(lines[0], 'Connecting to ESO Archive: '+TAP)
        self.assertIn('download: ESO Archive request timed out after 60s', lines[1])
        self.assertIn('--connect-timeout 60', lines[1])
        self.assertIn('--read-timeout 120', lines[1])
        self.assertNotIn('pretend-secret', stderr.getvalue())
        self.assertEqual(session.return_value.get.call_args.kwargs['timeout'], (60, 120))
        self.assertFalse((self.root/'2026-10-29'/'.download.lock').exists())

    def test_truncated_query_and_invalid_table_fail(self):
        for value in ('ERROR', 'OVERFLOW'):
            with self.assertRaisesRegex(DownloadError, 'truncated'):
                table_rows(f'<VOTABLE><INFO name="QUERY_STATUS" value="{value}"/></VOTABLE>'.encode())
        with self.assertRaises(DownloadError):table_rows(b'<html>Login</html>')

    def test_dry_run_writes_dated_plan_without_downloading(self):
        result = download_night('2026-10-29', output_root=self.root, dry_run=True, client=self.client)
        self.assertEqual(result['status'], 'planned')
        self.assertEqual(Path(result['output_dir']), self.root/'2026-10-29')
        self.client.get.assert_not_called()
        self.assertFalse(list(self.root.rglob('*.fits')))

    def test_gzip_download_resume_and_changed_file_detection(self):
        self.client.get.return_value = response(gzip.compress(raw()))
        first = download_night('2026-10-29', output_root=self.root, client=self.client)
        self.assertEqual(first['status'], 'complete')
        target = self.root/'2026-10-29'/(ID+'.fits')
        self.assertEqual(target.read_bytes(), raw())
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.client.get.reset_mock()
        second = download_night('2026-10-29', output_root=self.root, client=self.client)
        self.assertEqual(second['complete'], 1)
        self.client.get.assert_not_called()
        target.write_bytes(b'changed')
        third = download_night('2026-10-29', output_root=self.root, client=self.client)
        self.assertEqual(third['status'], 'incomplete')
        self.assertEqual(target.read_bytes(), b'changed')

    def test_late_arrival_downloads_only_the_diff_and_repeat_transfers_nothing(self):
        download_night('2026-10-29', output_root=self.root, client=self.client)
        target = self.root/'2026-10-29'/(ID+'.fits')
        before = (target.read_bytes(), target.stat().st_mtime_ns)
        late = 'EFOSC.2026-10-30T03:00:00.000'
        self.client.query.return_value = [row(), row(late)]
        self.client.get.reset_mock()
        self.client.get.return_value = response(raw(late))
        messages = []
        result = download_night('2026-10-29', output_root=self.root, client=self.client,
                                progress=messages.append)
        self.assertEqual((result['new'], result['downloaded'], result['reused']), (1, 1, 1))
        self.client.get.assert_called_once_with(file_url(late), stream=True)
        self.assertEqual((target.read_bytes(), target.stat().st_mtime_ns), before)
        diff = json.loads(Path(result['manifest']).read_text())['diff']
        self.assertEqual(diff['new'], [late])
        self.assertEqual(diff['to_download'], [late])
        self.assertTrue(any('Archive/local diff' in message for message in messages))
        self.client.get.reset_mock()
        result = download_night('2026-10-29', output_root=self.root, client=self.client)
        self.assertEqual((result['new'], result['downloaded'], result['reused']), (0, 0, 2))
        self.client.get.assert_not_called()

    def test_diff_preview_uses_download_manifest_and_preserves_it(self):
        first = download_night('2026-10-29', output_root=self.root, client=self.client)
        manifest = Path(first['manifest'])
        before = manifest.read_bytes()
        late = 'EFOSC.2026-10-30T03:00:00.000'
        self.client.query.return_value = [row(), row(late)]
        self.client.get.reset_mock()
        for _ in range(2):
            result = download_night('2026-10-29', output_root=self.root, client=self.client, dry_run=True)
            self.assertEqual((result['new'], result['to_download'], result['reused']), (1, 1, 1))
            self.assertEqual(result['downloaded'], 0)
            self.assertEqual(manifest.read_bytes(), before)
        self.client.get.assert_not_called()
        self.assertFalse((manifest.parent/(late+'.fits')).exists())

    def test_preview_detects_changed_files_and_missing_files_are_retried(self):
        first = download_night('2026-10-29', output_root=self.root, client=self.client)
        target = Path(first['output_dir'])/(ID+'.fits')
        self.client.get.reset_mock()
        target.write_bytes(raw()+b' '*2880)
        result = download_night('2026-10-29', output_root=self.root, client=self.client, dry_run=True)
        self.assertEqual((result['status'], result['blocked'], result['to_download']), ('incomplete', 1, 0))
        self.client.get.assert_not_called()
        target.unlink()
        result = download_night('2026-10-29', output_root=self.root, client=self.client)
        self.assertEqual((result['new'], result['missing'], result['downloaded']), (0, 1, 1))
        self.client.get.assert_called_once_with(file_url(ID), stream=True)

    def test_refresh_retains_previous_calibrations_when_association_service_fails(self):
        self.client.associations.return_value = [
            {'semantics': '#this', 'description': 'complete="true" mode="Raw2Raw"'},
            {'semantics': '#calibration', 'access_url': file_url(CAL)}]
        self.client.get.side_effect = file_responses({ID: raw(), CAL: raw(CAL, '2026-10-25T09:00:00')})
        first = download_night('2026-10-29', output_root=self.root, with_calibrations=True, client=self.client)
        old = json.loads(Path(first['manifest']).read_text())['files'][1]
        self.client.get.reset_mock()
        self.client.associations.side_effect = DownloadError('ESO raw association is incomplete.')
        result = download_night('2026-10-29', output_root=self.root, with_calibrations=True, client=self.client)
        self.assertEqual((result['status'], result['retained'], result['association_errors']), ('incomplete', 1, 1))
        files = json.loads(Path(result['manifest']).read_text())['files']
        self.assertEqual([(e['dp_id'], e['sha256']) for e in files if e['dp_id'] == CAL], [(CAL, old['sha256'])])
        self.client.get.assert_not_called()

    def test_existing_unlisted_fits_are_reused_without_a_manifest(self):
        root = self.root/'2026-10-29'
        root.mkdir()
        (root/(ID+'.fits')).write_bytes(raw())
        result = download_night('2026-10-29', output_root=self.root, client=self.client)
        self.assertEqual((result['new'], result['reused'], result['downloaded']), (1, 1, 0))
        self.client.get.assert_not_called()

    def test_late_calibration_is_downloaded_even_when_night_ids_are_unchanged(self):
        self.client.associations.return_value = [{'semantics': '#this', 'description': 'complete="false" mode="Raw2Raw"'}]
        first = download_night('2026-10-29', output_root=self.root, with_calibrations=True, client=self.client)
        self.assertEqual((first['complete'], first['association_errors']), (1, 1))
        self.client.associations.return_value = [
            {'semantics': '#this', 'description': 'complete="true" mode="Raw2Raw"'},
            {'semantics': '#calibration', 'access_url': file_url(CAL)}]
        self.client.get.reset_mock()
        self.client.get.return_value = response(raw(CAL, '2026-10-25T09:00:00'))
        result = download_night('2026-10-29', output_root=self.root, with_calibrations=True, client=self.client)
        self.assertEqual((result['status'], result['new'], result['downloaded'], result['reused']),
                         ('complete', 1, 1, 1))
        self.client.get.assert_called_once_with(file_url(CAL), stream=True)

    def test_missing_retained_file_is_blocked_without_transfer_outside_selection(self):
        first = download_night('2026-10-29', output_root=self.root, client=self.client)
        (Path(first['output_dir'])/(ID+'.fits')).unlink()
        self.client.query.return_value = []
        self.client.get.reset_mock()
        result = download_night('2026-10-29', output_root=self.root, client=self.client)
        self.assertEqual((result['status'], result['retained'], result['blocked'], result['to_download']),
                         ('empty', 1, 1, 0))
        self.client.get.assert_not_called()

    def test_associated_file_newly_in_night_query_reuses_original_verified_path(self):
        late = 'EFOSC.2026-10-30T03:00:00.000'
        self.client.associations.return_value = [
            {'semantics': '#this', 'description': 'complete="true" mode="Raw2Raw"'},
            {'semantics': '#calibration', 'access_url': file_url(late)}]
        self.client.get.side_effect = file_responses({ID: raw(), late: raw(late)})
        first = download_night('2026-10-29', output_root=self.root, with_calibrations=True, client=self.client)
        original = Path(first['output_dir'])/'calibrations'/(late+'.fits')
        before = original.stat().st_mtime_ns
        self.client.query.return_value = [row(), row(late)]
        self.client.get.reset_mock()
        result = download_night('2026-10-29', output_root=self.root, client=self.client)
        self.assertEqual((result['reused'], result['downloaded']), (2, 0))
        self.assertEqual(original.stat().st_mtime_ns, before)
        self.assertFalse((original.parent.parent/original.name).exists())
        self.client.get.assert_not_called()

    def test_preview_refuses_symlink_calibration_directory(self):
        root = self.root/'2026-10-29'
        root.mkdir()
        outside = self.root/'outside'
        outside.mkdir()
        (root/'calibrations').symlink_to(outside, target_is_directory=True)
        self.client.associations.return_value = [
            {'semantics': '#this', 'description': 'complete="true" mode="Raw2Raw"'},
            {'semantics': '#calibration', 'access_url': file_url(CAL)}]
        result = download_night('2026-10-29', output_root=self.root, with_calibrations=True,
                                dry_run=True, client=self.client)
        self.assertEqual((result['blocked'], result['to_download']), (1, 1))
        self.client.get.assert_not_called()
        self.assertEqual(list(outside.iterdir()), [])

    def test_changed_file_keeps_original_path_and_checksum_across_retries(self):
        first = download_night('2026-10-29', output_root=self.root, client=self.client)
        root = Path(first['output_dir'])
        (root/'calibrations').mkdir()
        target = root/'calibrations'/(ID+'.fits')
        (root/(ID+'.fits')).rename(target)
        manifest = Path(first['manifest'])
        record = json.loads(manifest.read_text())
        record['files'][0]['path'] = 'calibrations/'+target.name
        manifest.write_text(json.dumps(record))
        target.write_bytes(raw()+b' '*2880)
        self.client.get.reset_mock()
        for _ in range(2):
            result = download_night('2026-10-29', output_root=self.root, client=self.client)
            self.assertEqual((result['blocked'], result['downloaded']), (1, 0))
            saved = json.loads(manifest.read_text())['files'][0]
            self.assertEqual(saved['path'], record['files'][0]['path'])
            self.assertEqual(saved['sha256'], record['files'][0]['sha256'])
        self.client.get.assert_not_called()

    def test_invalid_or_wrong_identity_fits_never_reaches_final_path(self):
        for payload in (b'<html>Login</html>', raw(CAL), raw()[:-2880]):
            self.client.get.return_value = response(payload)
            with self.subTest(payload_size=len(payload)), self.assertRaises(DownloadError):
                fetch_file(self.client, {'dp_id': ID, 'relation': 'night'}, self.root, night='2026-10-29')
            self.assertFalse(list(self.root.glob('*.fits')))
            self.assertFalse(list(self.root.glob('.download-*')))

    def test_interrupted_resume_keeps_previous_integrity_evidence(self):
        first = download_night('2026-10-29', output_root=self.root, client=self.client)
        manifest = Path(first['manifest'])
        digest = json.loads(manifest.read_text())['files'][0]['sha256']
        self.client.query.return_value = [row(), row('EFOSC.2026-10-30T03:00:00.000')]
        with patch('efospec.download.fetch_file', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            download_night('2026-10-29', output_root=self.root, client=self.client)
        self.assertEqual(json.loads(manifest.read_text())['files'][0]['sha256'], digest)
        self.assertFalse((manifest.parent/'.download.lock').exists())
        (manifest.parent/(ID+'.fits')).write_bytes(raw()+b' '*2880)
        self.client.get.return_value = response(raw('EFOSC.2026-10-30T03:00:00.000'))
        result = download_night('2026-10-29', output_root=self.root, client=self.client)
        self.assertEqual(result['failed'], 1)

    def test_offnight_file_is_only_allowed_as_explicit_associated_calibration(self):
        self.client.get.return_value = response(raw(CAL, '2026-10-25T09:00:00'))
        with self.assertRaisesRegex(DownloadError, 'outside'):
            fetch_file(self.client, {'dp_id': CAL, 'relation': 'night'}, self.root, night='2026-10-29')
        result = fetch_file(self.client, {'dp_id': CAL, 'relation': 'associated'}, self.root)
        self.assertTrue(result['path'].startswith('calibrations/'))

    def test_association_deduplication_and_partial_access_failure(self):
        self.client.associations.return_value = [
            {'semantics': '#this', 'description': 'complete="true" certified="false" mode="Raw2Raw"'},
            {'semantics': '#calibration', 'access_url': file_url(CAL), 'eso_category': 'BIAS'},
            {'semantics': '#calibration', 'access_url': file_url(CAL), 'eso_category': 'BIAS'}]
        self.client.get.side_effect = file_responses({
            ID: DownloadError('ESO access denied'), CAL: raw(CAL, '2026-10-25T09:00:00')})
        result = download_night('2026-10-29', output_root=self.root, with_calibrations=True, client=self.client)
        self.assertEqual((result['status'], result['selected'], result['complete'], result['failed']),
                         ('incomplete', 2, 1, 1))
        manifest = json.loads(Path(result['manifest']).read_text())
        self.assertIn('certified="false"', manifest['associations'][0]['description'])

    def test_incomplete_associations_and_empty_night_are_not_success(self):
        self.client.associations.return_value = [{'semantics': '#this', 'description': 'complete="false" mode="Raw2Raw"'}]
        result = download_night('2026-10-29', output_root=self.root, dry_run=True, with_calibrations=True, client=self.client)
        self.assertEqual(result['status'], 'incomplete')
        self.client.query.return_value = []
        self.assertEqual(download_night('2026-10-29', output_root=self.root, client=self.client)['status'], 'empty')

    def test_concurrent_writer_is_refused(self):
        directory = self.root/'2026-10-29'
        directory.mkdir()
        (directory/'.download.lock').touch()
        with self.assertRaisesRegex(DownloadError, 'Another download'):
            download_night('2026-10-29', output_root=self.root, client=self.client)
        self.client.query.assert_not_called()

    def test_cli_passes_flags_and_returns_failure_for_incomplete_download(self):
        from efospec.__main__ import main
        with patch('efospec.download.download_night', return_value={'status': 'incomplete'}) as download, redirect_stdout(io.StringIO()):
            status = main(['download', '2026-10-29', '--json', '--programme', '117.29T8.002', '--with-calibrations',
                           '--connect-timeout', '60', '--read-timeout', '120', '--workers', '4', '--retries', '0'])
        self.assertEqual(status, 1)
        self.assertEqual(download.call_args.kwargs['workers'], 4)
        self.assertEqual(download.call_args.kwargs['retries'], 0)
        self.assertTrue(download.call_args.kwargs['with_calibrations'])
        self.assertEqual(download.call_args.kwargs['programme'], '117.29T8.002')
        self.assertEqual(download.call_args.kwargs['connect_timeout'], 60)
        self.assertEqual(download.call_args.kwargs['read_timeout'], 120)

    def run_human_cli(self, *options):
        from efospec.__main__ import main
        output = io.StringIO()
        def download(*args, **kwargs):
            return download_night(*args, **kwargs, client=self.client)
        with patch('efospec.download.download_night', side_effect=download), redirect_stdout(output):
            code = main(['download', '2026-10-29', '--output-root', str(self.root), *options])
        return code, output.getvalue()

    def test_human_cli_distinguishes_complete_files_from_association_warnings(self):
        self.client.associations.side_effect = DownloadError('ESO association unavailable')
        code, output = self.run_human_cli('--with-calibrations')
        self.assertEqual(code, 1)
        self.assertIn('EFOSpec download · 2026-10-29', output)
        self.assertIn('Result: Files complete; calibration checks incomplete', output)
        self.assertIn('MB/s · ETA', output)
        self.assertRegex(output, r'Files available:\s+1 / 1')
        self.assertRegex(output, r'Failed transfers:\s+0')
        self.assertRegex(output, r'Association warnings:\s+1')
        self.assertIn(str(self.root/'2026-10-29'/'download-manifest.json'), output)
        self.assertNotIn('\r', output)

    def test_human_cli_dry_run_and_reuse_do_not_show_a_false_download(self):
        code, output = self.run_human_cli('--dry-run')
        self.assertEqual(code, 0)
        self.assertIn('Result: Dry run; no files downloaded', output)
        self.assertNotIn('\nDownloading\n', output)
        self.client.get.assert_not_called()
        self.run_human_cli()
        self.client.get.reset_mock()
        code, output = self.run_human_cli()
        self.assertEqual(code, 0)
        self.assertIn('No files to download.', output)
        self.assertRegex(output, r'Reused:\s+1')
        self.client.get.assert_not_called()

    def test_human_cli_failed_transfer_remains_visible(self):
        self.client.get.side_effect = DownloadError('File unavailable')
        code, output = self.run_human_cli()
        self.assertEqual(code, 1)
        self.assertIn(f'Failed: {ID} — File unavailable', output)
        self.assertIn('Files processed: 1/1 · 1 failed', output)
        self.assertIn('Result: Files incomplete', output)
        self.assertRegex(output, r'Files available:\s+0 / 1')
        self.assertRegex(output, r'Failed transfers:\s+1')

    def test_human_cli_counts_retained_files_and_separates_blocked_files(self):
        self.run_human_cli()
        self.client.query.return_value = [row('EFOSC.2026-10-30T03:00:00.000')]
        self.client.get.return_value = response(raw('EFOSC.2026-10-30T03:00:00.000'))
        code, output = self.run_human_cli()
        self.assertEqual(code, 0)
        self.assertRegex(output, r'Files available:\s+2 / 2')
        self.assertRegex(output, r'Retained outside selection:\s+1')
        path = next(self.root.rglob(ID+'.fits'))
        path.write_bytes(b'changed')
        code, output = self.run_human_cli()
        self.assertEqual(code, 1)
        self.assertIn('Result: Files incomplete', output)
        self.assertRegex(output, r'Blocked files:\s+1')
        self.assertRegex(output, r'Failed transfers:\s+0')

    def test_json_cli_preserves_machine_readable_summary(self):
        code, output = self.run_human_cli('--json')
        self.assertEqual(code, 0)
        result = json.loads(output)
        self.assertEqual(result['downloaded'], 1)
        self.assertEqual(json.loads(Path(result['manifest']).read_text())['workers'], 6)


class ESOClientForTest:
    def __init__(self, env=None):self.env = env or {}
    def __enter__(self):
        self.client = ESOClient(environ=self.env)
        self.client.session.close()
        self.client.session = MagicMock()
        return self.client
    def __exit__(self, *args):self.client.close()
