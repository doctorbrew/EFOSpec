"""Publish a verified observer view. The current record is the commit point."""
from contextlib import contextmanager
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile

from .inventory import sha256
from .night_layout import FOLDERS, safe_path
from .night_records import read, verify
from .report_assets import report_names

CURRENT = 'QC/metadata/current.json'
PENDING = 'QC/metadata/pending.json'
INDEX = 'efospec/index.html'
CHANGES = 'history/CHANGELOG.md'


@contextmanager
def night_writer(layout):
    if layout.mode == 'legacy':
        raise ValueError('Historical nights use the original workflow')
    root = layout.date_root
    work = safe_path(root.parent, 'development/engine-'+root.name)
    work.mkdir(parents=True, exist_ok=True)
    with safe_path(work, '.writer').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Another writer is active') from None
        if recover(layout) == 'blocked':
            raise ValueError('Inspect interrupted publication before proceeding')
        # A detached reduction may outlive a killed supervisor. Keep the
        # writer lease until its worker has also exited.
        from .progress import writer_fd
        token = writer_fd.set(lock.fileno())
        try:
            yield work
        finally:
            writer_fd.reset(token)


def atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            if isinstance(content, Path):
                with content.open('rb') as source:
                    shutil.copyfileobj(source, stream)
            else:
                stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            stream.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2)+'\n').encode()


def _validated(root, record):
    folder = safe_path(root, 'history/'+record['generation'])
    if read(safe_path(folder, 'inventory.json')) != record:
        raise ValueError('History and current selection disagree')
    for key in ('snapshot', 'report'):
        if sha256(safe_path(root, record[key])) != record['report_sha256']:
            raise ValueError('Changed report')
    if 'index_sha256' in record and sha256(safe_path(root, INDEX)) != record['index_sha256']:
        raise ValueError('Changed nightly index')
    verify(record, {k:safe_path(root,k) for k in record['files']})


def recover(layout):
    root = layout.date_root
    pending = safe_path(root, PENDING)
    if not pending.exists():
        return 'clean'
    intent = read(pending)
    if intent.get('stage'):
        return 'clean'
    try:
        current = safe_path(root, CURRENT)
        record = read(current) if current.exists() else {}
        folder = safe_path(root, 'history/'+intent['generation'])
        if record.get('generation') == intent['generation']:
            _validated(root, record)
            outcome = 'completed'
        elif record.get('generation') == intent['parent']:
            for name in set(intent['new']) | set(intent['old']):
                path = safe_path(root,name)
                backup = safe_path(folder,'superseded/'+name)
                if backup.exists() and sha256(backup) != intent['old'][name]:
                    return 'blocked'
                if path.exists():
                    digest = sha256(path)
                    if digest == intent['old'].get(name):
                        continue
                    if digest != intent['new'].get(name):
                        return 'blocked'
                    path.unlink()
                if name in intent['old']:
                    os.replace(backup,path)
            # A first publication or upgrade may have created only the
            # compatibility directory before being interrupted.
            if INDEX in intent['new'] and INDEX not in intent['old']:
                directory = safe_path(root, INDEX).parent
                if directory.is_dir() and not any(directory.iterdir()):
                    directory.rmdir()
            if record:
                _validated(root, record)
            if folder.exists():
                atomic(folder/'aborted.json',encode(intent))
            outcome = 'rolled_back'
        else:
            return 'blocked'
        if outcome == 'rolled_back' and intent.get('previous'):
            atomic(pending, encode(intent['previous']))
        else:
            pending.unlink()
        return outcome
    except (ValueError, KeyError, OSError):
        return 'blocked'


def publish(layout, record, files, html):
    root = layout.date_root
    if layout.mode == 'legacy' or root.name != record['night']:
        raise ValueError('Wrong publication destination')
    generation = record['generation']
    if not generation or Path(generation).name != generation:
        raise ValueError('Invalid generation')
    folder = safe_path(root, 'history/'+generation)
    current, pending = safe_path(root, CURRENT), safe_path(root, PENDING)
    previous = read(pending) if pending.exists() else None
    if previous and not previous.get('stage'):
        raise ValueError('Unfinished publication')
    parent = read(current) if current.exists() else {}
    if parent.get('generation') != record['parent'] or folder.exists():
        raise ValueError('Changed parent or duplicate generation')
    if parent:
        _validated(root,parent)
    verify(record, files)
    taken = {p.name for p in root.glob('NightlyLog_*.html')}
    visible, archive = report_names(datetime.fromisoformat(record['generated_utc']),taken)
    checksum = hashlib.sha256(html).hexdigest()
    snapshot = folder/archive
    index = (f'<!doctype html><meta charset="utf-8"><title>Nightly log {root.name}</title>'
             f'<meta http-equiv="refresh" content="0;url=../{visible}">'
             f'<a href="../{visible}">Open the {root.name} nightly log</a>').encode()
    record = dict(record, report=visible, report_sha256=checksum,
                  index_sha256=hashlib.sha256(index).hexdigest(),
                  snapshot=str(snapshot.relative_to(root)))
    old = dict(parent.get('files',{}))
    if 'index_sha256' in parent:
        old[INDEX] = parent['index_sha256']
    if parent:
        old[parent['report']] = parent['report_sha256']
    changes = safe_path(root, CHANGES)
    log = changes.read_text() if changes.exists() else '# Nightly reductions\n'
    if changes.exists():
        old[CHANGES] = sha256(changes)
    targets = ', '.join(record.get('affected',[])) or 'night'
    log += (f"\n- [{record['generated_utc']}]({generation}/{archive}) · "
            f"{record.get('action','reduce')} · {targets} · {record.get('status','complete')} "
            f"{record.get('reason','')}\n")
    new = {**record['files'], visible:checksum, INDEX:record['index_sha256'], CHANGES:hashlib.sha256(log.encode()).hexdigest()}
    changed = {k:v for k,v in new.items() if old.get(k)!=v}
    removed = {k:v for k,v in old.items() if new.get(k)!=v}
    for key in changed:
        if safe_path(root,key).exists() and key not in old:
            raise ValueError('Unmanaged destination '+key)
    for key in record['files']:
        if key in (CURRENT,PENDING):
            raise ValueError('Reserved destination')
    root.parent.mkdir(parents=True, exist_ok=True)
    required = sum(files[k].stat().st_size for k in changed if k in files)
    if shutil.disk_usage(root.parent).free < required+2*len(html)+2*len(encode(record))+1048576:
        raise OSError('Insufficient publication space')
    intent = dict(night=root.name, generation=generation, parent=record['parent'],
                  previous=previous, old=removed, new=changed, status=record.get('status'))
    atomic(pending, encode(intent))
    for name in FOLDERS:
        safe_path(root,name).mkdir(exist_ok=True,parents=True)
    folder.mkdir(parents=True)
    atomic(snapshot, html)
    atomic(folder/'inventory.json', encode(record))
    for key in removed:
        dst = safe_path(folder, 'superseded/'+key)
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.replace(safe_path(root,key), dst)
    for key in changed:
        content = {visible:html, CHANGES:log.encode(), INDEX:index}.get(key,files.get(key))
        atomic(safe_path(root,key), content)
    _validated(root, record)
    atomic(current, encode(record))
    pending.unlink()
    return root/visible
