"""Explicit one-night TNS discovery fetch; nightly rendering stays offline."""
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import re
import time

from .inventory import sha256
from .paths import efospec_root


def tns_name(name):
    name = re.sub(r'^(AT|SN)\s*', '', name.strip(), flags=re.I)
    if not re.fullmatch(r'\d{4}[a-z]+', name):
        raise ValueError('Invalid TNS object name')
    return name


def discovery_metadata(payload, name):
    """Use TNS's discovery source, never the reporter or a follow-up survey."""
    name = tns_name(name)
    if payload.get('id_code') != 200:
        raise ValueError('TNS object request was not successful')
    data = payload.get('data', {})
    data = data.get('reply', data)
    if data.get('objname') != name:
        raise ValueError('TNS response belongs to another object')
    stamp = data.get('discoverydate') or ''
    if stamp:
        datetime.fromisoformat(stamp)
    source = data.get('discovery_data_source') or {}
    survey = source.get('group_name') or ''
    if not isinstance(survey, str):
        raise ValueError('Unsupported TNS discovery source')
    return dict(name=name, discovery_date=stamp, survey=survey,
                source_url='https://www.wis-tns.org/object/'+name)


def load_discovery(root, night):
    pointer = root/'classifications/discovery-current.json'
    if not pointer.exists():
        return {}
    index = json.loads(pointer.read_text())
    if index['night'] != night:
        raise ValueError('TNS discovery metadata belongs to another night')
    records = {}
    for name, entry in index['objects'].items():
        path = (root/entry['path']).resolve()
        if not path.is_relative_to((root/'classifications/discovery').resolve()) or sha256(path) != entry['sha256']:
            raise ValueError('TNS discovery evidence changed or outside dated archive')
        record = json.loads(path.read_text())
        if record['status'] != 'available':
            continue
        metadata = discovery_metadata(record['response'], name)
        records[name] = dict(metadata, fetched_at=record['fetched_at'])
    return records


def fetch_discovery(night, project_root='.'):
    import requests
    if date.fromisoformat(night).isoformat() != night:
        raise ValueError('Use one observing date in YYYY-MM-DD format')
    root = efospec_root(project_root, night)
    current = json.loads((root/'nightly/current.json').read_text())
    revision = (root/'nightly'/current['revision']).resolve()
    if current['night'] != night or revision.parent != root/'nightly':
        raise ValueError('Invalid observing-night pointer')
    inventory = json.loads((revision/'observing-log.json').read_text())
    names = sorted({tns_name(f['metadata']['OBJECT']) for f in inventory['frames'] if f.get('role') == 'science'})
    key, bot, botname = (os.environ.get(k) for k in ('TNS_API_KEY', 'TNS_BOT_ID', 'TNS_BOT_NAME'))
    if not all((key, bot, botname)):
        raise ValueError('TNS_API_KEY, TNS_BOT_ID and TNS_BOT_NAME are required')
    headers = {'User-Agent': 'tns_marker'+json.dumps({'tns_id': bot, 'type': 'bot', 'name': botname})}
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    folder = root/'classifications/discovery'/stamp
    folder.mkdir(parents=True, exist_ok=False)
    index = dict(night=night, objects={})
    with requests.Session() as session:
        for i, name in enumerate(names):
            if i:
                time.sleep(2)
            record = dict(name=name, fetched_at=datetime.now(timezone.utc).isoformat(), status='unavailable')
            try:
                response = session.post('https://www.wis-tns.org/api/get/object', headers=headers,
                    data={'api_key': key, 'data': json.dumps({'objname': name, 'photometry': '0', 'spectra': '0'})}, timeout=45)
                response.raise_for_status()
                payload = response.json()
                metadata = discovery_metadata(payload, name)
                record.update(response=payload, status='available')
                print(name, metadata['discovery_date'], metadata['survey'], flush=True)
            except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                # Do not log request headers, credentials, response bodies or exception strings.
                record['error_type'] = type(exc).__name__
                print(name, 'unavailable:', record['error_type'], flush=True)
            path = folder/(name+'.json')
            path.write_text(json.dumps(record, indent=2)+'\n')
            index['objects'][name] = dict(path=str(path.relative_to(root)), sha256=sha256(path))
    previous = root/'classifications/discovery-current.json'
    if previous.exists():
        (folder/'previous-pointer.json').write_bytes(previous.read_bytes())
    (folder/'pointer.json').write_text(json.dumps(index, indent=2)+'\n')
    temporary = previous.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(index, indent=2)+'\n'); temporary.replace(previous)
    return index
