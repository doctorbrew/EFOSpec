"""Date-selected ESO raw downloads; credentials exist only in request headers."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from copy import copy
from datetime import date, timedelta
import gzip
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from urllib.parse import parse_qs, urlsplit

import requests
from urllib3.exceptions import ReadTimeoutError
from astropy.io import fits
from astropy.io.votable import parse_single_table
from astropy.time import Time

from .inventory import sha256

TAP = 'https://archive.eso.org/tap_obs/sync'
DATALINK = 'https://archive.eso.org/datalink/links'
CALSELECTOR = 'https://archive.eso.org/calselector/v1/associations'
FILES = 'https://dataportal.eso.org/dataPortal/file/'
DEFAULT_DOWNLOAD_WORKERS = 6


class DownloadError(ValueError):
    """Safe-to-display error; never includes server bodies or credentials."""


class TemporaryFailure(DownloadError):
    """Retryable transport failure, never an identity or permissions error."""

    def __init__(self, message, *, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


def positive_timeout(value):
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError('Timeout must be a finite positive number of seconds.')
    return value


def _is_timeout(exc):
    # requests can wrap response-body read timeouts as ConnectionError.
    return isinstance(exc, requests.Timeout) or any(isinstance(arg, ReadTimeoutError) for arg in exc.args)


def night_bounds(night):
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', night):
        raise DownloadError('Use an observing-night date in YYYY-MM-DD format.')
    day = date.fromisoformat(night)
    return (day.isoformat()+'T12:00:00', (day+timedelta(days=1)).isoformat()+'T12:00:00')


def file_url(identifier):
    if not re.fullmatch(r'EFOSC\.\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3,6}', identifier):
        raise DownloadError('Invalid EFOSC archive identifier.')
    return FILES+identifier


def table_rows(payload):
    try:
        xml = ET.fromstring(payload)
        for element in xml.iter():
            if element.tag.split('}')[-1] == 'INFO' and element.get('name') == 'QUERY_STATUS':
                if element.get('value', '').upper() in {'ERROR', 'OVERFLOW'}:
                    raise DownloadError('ESO query failed or was truncated; narrow the selection.')
        table = parse_single_table(io.BytesIO(payload)).to_table()
        return [{key: '' if str(row[key]) == '--' else str(row[key]) for key in table.colnames}
                for row in table]
    except DownloadError:
        raise
    except Exception:
        raise DownloadError('ESO returned an invalid table response.') from None


class ESOClient:
    def __init__(self, *, public_only=False, environ=None, connect_timeout=45, read_timeout=90):
        self.connect_timeout = positive_timeout(connect_timeout)
        self.read_timeout = positive_timeout(read_timeout)
        env = os.environ if environ is None else environ
        self.session = requests.Session()
        # Do not pick up unrelated .netrc credentials or implicitly authenticate queries.
        self.session.trust_env = False
        self.token = None if public_only else env.get('ESO_TOKEN')
        username, password = (None, None) if public_only else (env.get('ESO_USERNAME'), env.get('ESO_PASSWORD'))
        if not self.token and bool(username) != bool(password):
            raise DownloadError('Set both ESO_USERNAME and ESO_PASSWORD, or neither.')
        self.auth = (username, password) if username and password else None
        self.auth_mode = 'token' if self.token else 'username_password' if self.auth else 'anonymous'

    def for_worker(self):
        """Keep the original authentication choice and timeouts, isolate cookies and connections."""
        worker = copy(self)
        worker.session = requests.Session()
        worker.session.trust_env = False
        return worker

    def close(self):
        self.session.close()

    def get(self, url, *, params=None, stream=False):
        # Allow only fixed ESO service URLs. Never forward secrets through redirects.
        if url not in (TAP, DATALINK, CALSELECTOR):
            if not url.startswith(FILES) or file_url(url[len(FILES):]) != url:
                raise DownloadError('Refusing an unrecognized download destination.')
        headers = {'Authorization': 'Bearer '+self.token} if self.token else {}
        auth = self.auth if url.startswith(FILES) and not self.token else None
        service = 'ESO Data Portal' if url.startswith(FILES) else 'ESO Archive'
        started = time.monotonic()
        try:
            # ESO TLS handshakes can exceed 15 seconds even for small queries.
            response = self.session.get(url, params=params, headers=headers, auth=auth,
                                        stream=stream, timeout=(self.connect_timeout, self.read_timeout),
                                        allow_redirects=False)
        except requests.RequestException as exc:
            if _is_timeout(exc):
                # TLS handshake timeouts can also arrive as ReadTimeout.
                elapsed = time.monotonic() - started
                raise TemporaryFailure(
                    f'{service} request timed out after {elapsed:.0f}s. '
                    f'Current limits: --connect-timeout {self.connect_timeout:g}, '
                    f'--read-timeout {self.read_timeout:g} (seconds). '
                    'Try increasing these limits; rerun to resume completed files.') from None
            if isinstance(exc, requests.exceptions.SSLError):
                raise DownloadError(f'{service} TLS connection failed; check certificates and network access.') from None
            raise TemporaryFailure(f'{service} connection failed; check network/DNS access and rerun to resume completed files.') from None
        if url == DATALINK and response.status_code == 303:
            # DataLink's documented raw-association redirect stays on archive.eso.org.
            location = urlsplit(response.headers.get('Location', ''))
            response.close()
            values = parse_qs(location.query)
            identifier = (params or {}).get('ID', '').removeprefix('ivo://eso.org/ID?')
            expected = {'dp_id': [identifier], 'mode': ['Raw2Raw'], 'responseformat': ['votable']}
            if (location.scheme+'://'+location.netloc+location.path != CALSELECTOR
                    or values != expected or location.fragment):
                raise DownloadError('Refusing an unexpected ESO association redirect.')
            file_url(identifier)
            return self.get(CALSELECTOR, params={key: value[0] for key, value in expected.items()})
        if response.status_code != 200:
            code = response.status_code
            response.close()
            if code in (401, 403):
                raise DownloadError('ESO access denied: check credentials and Data Access delegation.')
            if code in (408, 429, 500, 502, 503, 504):
                delay = response.headers.get('Retry-After', '1' if code == 429 else None)
                raise TemporaryFailure(f'ESO returned HTTP {code}.', retry_after=delay)
            raise DownloadError(f'ESO returned HTTP {code}; no file was accepted.')
        return response

    def query(self, night, programme=None, spectra_only=False):
        start, end = night_bounds(night)
        if programme is not None and not re.fullmatch(r'[A-Za-z0-9().+\-]{1,40}', programme):
            raise DownloadError('Invalid ESO programme identifier.')
        query = ("SELECT dp_id,date_obs,dp_cat,dp_type,dp_tech,prog_id,object,release_date "
                 "FROM dbo.raw WHERE instrument='EFOSC' "
                 f"AND mjd_obs >= {Time(start).mjd} AND mjd_obs < {Time(end).mjd}")
        if programme:
            query += f" AND prog_id='{programme}'"
        if spectra_only:
            query += " AND dp_tech='SPECTRUM'"
        with self.get(TAP, params={'REQUEST': 'doQuery', 'LANG': 'ADQL',
                                  'FORMAT': 'votable', 'MAXREC': 20000,
                                  'QUERY': query+' ORDER BY date_obs'}) as response:
            rows = table_rows(response.content)
        for row in rows:
            file_url(row['dp_id'])
            if not Time(start).mjd <= Time(row['date_obs']).mjd < Time(end).mjd:
                raise DownloadError('ESO returned an exposure outside the requested night.')
        return rows

    def associations(self, identifier):
        file_url(identifier)
        with self.get(DATALINK, params={'ID': 'ivo://eso.org/ID?'+identifier,
                                       'eso_download': 'calSelector_raw2raw'}) as response:
            return table_rows(response.content)


def validate_fits(path, identifier, night=None):
    try:
        with fits.open(path, memmap=False) as hdus:
            hdus.verify('exception')
            header = hdus[0].header
            if header.get('INSTRUME') != 'EFOSC' or header.get('ARCFILE') != identifier+'.fits':
                raise DownloadError('Downloaded FITS instrument or archive identity does not match.')
            if any(key in header for key in ('FILETYPE', 'PRODCATG', 'PROV1', 'TRACE1')):
                raise DownloadError('Downloaded FITS is a processed product, not a raw exposure.')
            observed = header['DATE-OBS']
            if night:
                lo, hi = map(lambda t: Time(t).mjd, night_bounds(night))
                if not lo <= Time(observed).mjd < hi:
                    raise DownloadError('Downloaded exposure is outside the requested night.')
            size = Path(path).stat().st_size
            for hdu in hdus:
                info = hdu.fileinfo()
                if info['datLoc']+info['datSpan'] > size:
                    raise DownloadError('Downloaded FITS is truncated.')
                if hdu.verify_checksum() == 0 or hdu.verify_datasum() == 0:
                    raise DownloadError('Downloaded FITS checksum failed.')
                _ = hdu.data  # Detect truncated arrays before accepting the file.
            return {'date_obs': observed, 'dpr_type': header.get('ESO DPR TYPE'),
                    'grism': header.get('ESO INS GRIS1 NAME')}
    except DownloadError:
        raise
    except Exception:
        raise DownloadError('Downloaded file is not a valid complete raw EFOSC FITS.') from None


def download_target(entry, root, previous=None):
    identifier = entry['dp_id']
    file_url(identifier)
    relative = Path('calibrations') if entry['relation'] == 'associated' else Path('.')
    target = root/relative/(identifier+'.fits')
    # Keep a verified exposure at its original path if its archive role changes.
    if previous and previous.get('path'):
        relative = Path(previous['path'])
        if relative not in (Path(identifier+'.fits'), Path('calibrations')/(identifier+'.fits')):
            raise DownloadError('Invalid existing download path; preserve the manifest for review.')
        target = root/relative
    if target.is_symlink() or target.parent.is_symlink():
        raise DownloadError('Refusing a symbolic-link download destination.')
    return target


def inspect_local(entry, root, previous=None, night=None):
    """Return verified reuse evidence, or None when a download is needed."""
    target = download_target(entry, root, previous)
    if target.exists():
        digest = sha256(target)
        if previous and previous.get('sha256') and previous['sha256'] != digest:
            raise DownloadError('Existing FITS changed since download; preserve it and use a fresh output root.')
        info = validate_fits(target, entry['dp_id'], night)
        return dict(info, status='complete', action='reused', path=str(target.relative_to(root)), sha256=digest)
    return None


def fetch_file(client, entry, root, previous=None, night=None, *, stop=None):
    existing = inspect_local(entry, root, previous, night)
    if existing is not None:
        return existing
    identifier = entry['dp_id']
    url = file_url(identifier)
    target = download_target(entry, root, previous)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Temporary files and final FITS are private; only complete verified files become visible.
    with tempfile.TemporaryDirectory(prefix='.download-', dir=target.parent) as directory:
        transport, unpacked = Path(directory)/'response', Path(directory)/'unpacked.fits'
        try:
            with client.get(url, stream=True) as response, transport.open('xb') as output:
                os.chmod(transport, 0o600)
                for block in response.iter_content(256*1024):
                    if stop is not None and stop.is_set():
                        raise DownloadError('Transfer cancelled.')
                    output.write(block)
        except requests.exceptions.SSLError:
            raise DownloadError('ESO Data Portal TLS connection failed; check certificates and network access.') from None
        except requests.RequestException as exc:
            if _is_timeout(exc):
                raise TemporaryFailure('ESO Data Portal download stalled waiting for data. '
                                    'Try increasing --read-timeout; rerun to resume completed files.') from None
            raise TemporaryFailure('Download interrupted; rerun to resume completed files.') from None
        with transport.open('rb') as source:
            magic = source.read(8)
        with unpacked.open('xb') as output:
            os.chmod(unpacked, 0o600)
            if magic.startswith(b'\x1f\x9d'):
                if not shutil.which('gzip'):
                    raise DownloadError('Install gzip to unpack ESO .fits.Z downloads.')
                result = subprocess.run(['gzip', '-dc', str(transport)], stdout=output, stderr=subprocess.DEVNULL)
                if result.returncode:
                    raise DownloadError('ESO compressed download is corrupt or incomplete.')
            elif magic.startswith(b'\x1f\x8b'):
                try:
                    with gzip.open(transport, 'rb') as source:
                        shutil.copyfileobj(source, output)
                except (OSError, EOFError):
                    raise DownloadError('ESO compressed download is corrupt or incomplete.') from None
            else:
                with transport.open('rb') as source:
                    shutil.copyfileobj(source, output)
        info = validate_fits(unpacked, identifier, night)
        digest = sha256(unpacked)
        transport_digest = sha256(transport)
        transferred_bytes = transport.stat().st_size
        os.link(unpacked, target)  # Atomic creation; never overwrite an existing file.
        return dict(info, status='complete', action='downloaded', path=str(target.relative_to(root)),
                    sha256=digest, transport_sha256=transport_digest, transferred_bytes=transferred_bytes)


def save_manifest(path, value):
    fd, name = tempfile.mkstemp(prefix='.manifest-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, indent=2, allow_nan=False)
            stream.write('\n')
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


class _TransferLimits:
    """Share ESO throttling between workers, but retry ordinary timeouts independently."""

    def __init__(self):
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.resume_at = 0

    def defer(self, retry_after, backoff):
        # If a delay is too long or not expressed in seconds, leave the rest
        # for a later invocation instead of retrying earlier than requested.
        if re.fullmatch(r'[0-9]{1,2}', retry_after) and int(retry_after) <= 60:
            deadline = time.monotonic() + max(int(retry_after), backoff)
        else:
            deadline = math.inf
        with self.lock:
            self.resume_at = max(self.resume_at, deadline)

    def wait(self):
        while not self.stop.is_set():
            with self.lock:
                remaining = self.resume_at - time.monotonic()
            if remaining <= 0:
                return
            if math.isinf(remaining):
                raise DownloadError('ESO requested a longer delay. Rerun later to resume.')
            self.stop.wait(remaining)
        raise DownloadError('Transfer cancelled.')


def _transfer(client, entry, previous, root, night, retries, limits):
    for attempt in range(retries + 1):
        try:
            limits.wait()
        except DownloadError as exc:
            return dict(status='failed', error=str(exc), attempts=attempt)
        try:
            result = fetch_file(client, entry, root, previous, night, stop=limits.stop)
            return dict(result, attempts=attempt + 1)
        except TemporaryFailure as exc:
            if exc.retry_after is not None:
                limits.defer(exc.retry_after, 2**attempt)
            if attempt == retries:
                return dict(status='failed', error=str(exc), attempts=attempt + 1)
            if exc.retry_after is None:
                limits.stop.wait(2**attempt)
        except (DownloadError, OSError) as exc:
            message = str(exc) if isinstance(exc, DownloadError) else 'Local file operation failed; check space and permissions.'
            return dict(status='failed', error=message, attempts=attempt + 1)


def _transfers(ids, entries, previous, root, night, client, workers, retries):
    """Bound in-flight requests. Only the caller mutates and checkpoints the manifest."""
    limits = _TransferLimits()
    local = threading.local()
    clients = []
    workers = min(workers, len(ids))

    def transfer(identifier):
        if not hasattr(local, 'client'):
            local.client = client
            if workers > 1 and isinstance(client, ESOClient):
                local.client = client.for_worker()
                clients.append(local.client)
        entry = entries[identifier]
        return _transfer(local.client, entry, previous.get(identifier), root,
                         night if entry['relation'] == 'night' else None, retries, limits)

    if workers <= 1:
        for identifier in ids:
            yield identifier, transfer(identifier)
        return

    queue = iter(ids)
    pending = {}
    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        while True:
            while len(pending) < workers:
                identifier = next(queue, None)
                if identifier is None:
                    break
                pending[pool.submit(transfer, identifier)] = identifier
            if not pending:
                break
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                yield pending.pop(future), future.result()
    finally:
        limits.stop.set()
        pool.shutdown(wait=True, cancel_futures=True)
        for worker in clients:
            worker.close()


def download_night(night, *, output_root='data', programme=None, spectra_only=False,
                   with_calibrations=False, dry_run=False, public_only=False, client=None, progress=None,
                   connect_timeout=45, read_timeout=90, events=None,
                   workers=DEFAULT_DOWNLOAD_WORKERS, retries=2):
    if (type(workers) is not int or workers not in range(1, 7)
            or type(retries) is not int or retries not in range(6)):
        raise DownloadError('Use 1–6 workers and 0–5 retries.')
    start, end = night_bounds(night)
    owned = client is None
    client = client or ESOClient(public_only=public_only, connect_timeout=connect_timeout,
                                read_timeout=read_timeout)
    root = Path(output_root).resolve()/night
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = root/'.download.lock'
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        if owned:
            client.close()
        raise DownloadError('Another download owns this folder; check .download.lock before retrying.') from None
    os.close(fd)
    try:
        manifest_path = root/('download-plan.json' if dry_run else 'download-manifest.json')
        # A preview must compare with actual downloads, never with an earlier plan.
        downloaded_manifest = root/'download-manifest.json'
        prior = json.loads(downloaded_manifest.read_text()) if downloaded_manifest.exists() else {}
        if prior and prior.get('night') != night:
            raise DownloadError('Existing download manifest belongs to a different observing night.')
        previous = {row['dp_id']: row for row in prior.get('files', [])}
        if progress:
            progress(f'Connecting to ESO Archive: {TAP}')
        rows = client.query(night, programme, spectra_only)
        if events:
            events('queried', count=len(rows))
        if progress:
            progress(f'ESO Archive query complete: {len(rows)} exposures for {night}.')
        entries = {r['dp_id']: dict(r, relation='night', status='pending') for r in rows}
        association_status, errors = [], []
        if with_calibrations:
            for row in rows:
                if row['dp_cat'] != 'SCIENCE' or row['dp_tech'] != 'SPECTRUM':
                    continue
                try:
                    associated = client.associations(row['dp_id'])
                    main = [a for a in associated if a.get('semantics') == '#this']
                    if not main or any(a.get('error_message') for a in associated):
                        raise DownloadError('ESO did not return a usable raw calibration association.')
                    description = main[0].get('description', '')
                    association_status.append({'dp_id': row['dp_id'], 'description': description})
                    if 'complete="true"' not in description or 'mode="Raw2Raw"' not in description:
                        errors.append({'dp_id': row['dp_id'], 'error': 'ESO raw association is incomplete.'})
                    for item in associated:
                        if item.get('semantics') != '#calibration':
                            continue
                        url = item.get('access_url', '')
                        if not url.startswith(FILES+'EFOSC.'):
                            continue  # Static reference tables are not raw EFOSC exposures.
                        identifier = url[len(FILES):]
                        file_url(identifier)
                        entries.setdefault(identifier, {'dp_id': identifier, 'relation': 'associated',
                                           'eso_category': item.get('eso_category'), 'status': 'pending'})
                except DownloadError as exc:
                    errors.append({'dp_id': row['dp_id'], 'error': str(exc)})
                    if progress:
                        progress(f"Calibration associations for {row['dp_id']}: {exc}")
        selected = len(entries)
        diff = {'new': [identifier for identifier in entries if identifier not in previous],
                'missing': [], 'to_download': [], 'reused': [], 'blocked': [],
                'retained': [identifier for identifier in previous if identifier not in entries]}
        # An evolving association response or narrower query must not discard
        # earlier raw inputs and their checksum evidence from the nightly inventory.
        for identifier in diff['retained']:
            entries[identifier] = dict(previous[identifier], status='pending')
            entries[identifier].pop('action', None)
            entries[identifier].pop('error', None)
        # Keep integrity evidence even if this invocation is interrupted.
        for identifier, entry in entries.items():
            for key in ('sha256', 'path', 'transport_sha256'):
                if previous.get(identifier, {}).get(key):
                    entry[key] = previous[identifier][key]
        report = {'schema_version': 1, 'night': night, 'utc_interval': [start, end],
                  'programme': programme, 'spectra_only': spectra_only, 'with_calibrations': with_calibrations,
                  'workers': workers, 'retries': retries,
                  'auth_mode': client.auth_mode, 'output_dir': str(root), 'status': 'planned' if dry_run else 'running',
                  'associations': association_status, 'errors': errors, 'diff': diff,
                  'selected': selected, 'files': list(entries.values())}
        if progress:
            progress(f'Checking local FITS identities and checksums for {len(entries)} files.')
        if events:
            events('checking', count=len(entries))
        for identifier, entry in entries.items():
            try:
                existing = inspect_local(entry, root, previous.get(identifier),
                                         night if entry['relation'] == 'night' else None)
                if existing is not None:
                    entry.update(existing)
                    diff['reused'].append(identifier)
                elif identifier in diff['retained']:
                    raise DownloadError('Previously recorded file is missing and is outside the current '
                                        'archive selection; restore it or repeat its original selection.')
                else:
                    diff['to_download'].append(identifier)
                    if identifier in previous:
                        diff['missing'].append(identifier)
            except (DownloadError, OSError) as exc:
                entry.update(status='failed', error=str(exc) if isinstance(exc, DownloadError)
                             else 'Local file operation failed; check space and permissions.')
                diff['blocked'].append(identifier)
                if progress:
                    progress(f"{identifier} — blocked: {entry['error']}")
                if events:
                    events('blocked', identifier=identifier, error=entry['error'])
        if progress:
            progress(f"Archive/local diff: {len(diff['new'])} new archive IDs; "
                     f"{len(diff['reused'])} verified local files; {len(diff['missing'])} previously listed files missing; "
                     f"{len(diff['to_download'])} to download; {len(diff['blocked'])} blocked; "
                     f"{len(diff['retained'])} prior records retained outside this selection.")
        save_manifest(manifest_path, report)
        if events:
            events('planned', diff=diff, workers=min(workers, len(diff['to_download'])))
        total_bytes = 0
        if not dry_run:
            started = time.monotonic()
            transfers = _transfers(diff['to_download'], entries, previous, root, night, client,
                                   workers, retries)
            with closing(transfers):
                for index, (identifier, update) in enumerate(transfers, 1):
                    entry = entries[identifier]
                    entry.update(update)
                    total_bytes += update.get('transferred_bytes', 0)
                    elapsed = max(time.monotonic() - started, .001)
                    save_manifest(manifest_path, report)
                    if events:
                        events('transferred', index=index, total=len(diff['to_download']), entry=entry,
                               transferred_bytes=total_bytes, elapsed=elapsed)
                    if progress and (index % 10 == 0 or index == len(diff['to_download']) or entry['status'] == 'failed'):
                        detail = f" — {entry['error']}" if entry['status'] == 'failed' else ''
                        progress(f"{index}/{len(diff['to_download'])}: {entry['dp_id']} — "
                                 f"{entry.get('action', entry['status'])}{detail}")
        report['status'] = ('empty' if not selected else 'incomplete' if errors or any(
            e['status'] == 'failed' for e in report['files']) else 'planned' if dry_run else 'complete')
        save_manifest(manifest_path, report)
        result = {'transferred_bytes': total_bytes, 'status': report['status'], 'output_dir': str(root), 'manifest': str(manifest_path),
                  'selected': selected, 'complete': sum(e['status'] == 'complete' for e in report['files']),
                  'failed': sum(e['status'] == 'failed' for e in report['files']), 'association_errors': len(errors),
                  **{key: len(diff[key]) for key in ('new', 'missing', 'to_download', 'blocked', 'retained')},
                  'downloaded': sum(e.get('action') == 'downloaded' for e in report['files']),
                  'reused': sum(e.get('action') == 'reused' for e in report['files'])}
        if progress and errors:
            progress(f"Calibration associations: {len(errors)} warnings from ESO (separate from file transfers). "
                     'See manifest associations/errors; rerunning refreshes these checks.')
        return result
    finally:
        lock.unlink()
        if owned:
            client.close()
