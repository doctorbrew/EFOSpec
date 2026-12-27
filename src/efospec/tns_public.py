"""Optional TNS public catalogue. One guest request per night, no account or API key."""

import csv
import io
import json
import math
import os
from pathlib import Path
import tempfile
from zipfile import ZipFile

import requests

URL = 'https://www.wis-tns.org/sites/default/files/tns_public_objects/tns_public_objects.csv.zip'


def selected_rows(archive, names):
    """Keep only the named targets and discovery metadata, never assume AB units."""
    result = {}
    with ZipFile(archive) as z:
        members = [m for m in z.infolist() if m.filename.endswith('.csv')]
        if len(members) != 1 or members[0].file_size > 1_000_000_000:
            raise ValueError('Unexpected TNS public catalogue')
        with z.open(members[0]) as raw, io.TextIOWrapper(raw, encoding='utf-8-sig', newline='') as stream:
            stamp = next(stream).strip()
            for row in csv.DictReader(stream):
                name = row['name']
                if name not in names or row['name_prefix'] not in ('AT', 'SN'):
                    continue
                try:
                    mag = float(row['discoverymag'])
                    if not math.isfinite(mag):
                        continue
                except (ValueError, TypeError):
                    continue
                if name in result:
                    raise ValueError('Ambiguous public catalogue entry')
                result[name] = dict(
                    name=name,
                    date=row['discoverydate'],
                    magnitude=mag,
                    band=row['filter'],
                    catalogue_date=stamp,
                    source=URL,
                )
    return result


def catalogue(project, night, names):
    local = Path(project) / 'data' / night / 'photometry' / 'tns_public_objects.csv.zip'
    guest = os.environ.get('EFOSPEC_TNS_GUEST_NAME', '').strip()
    if not local.is_file() and not guest:
        return {}
    with tempfile.TemporaryFile(dir=Path(project) / 'runs') as tmp:
        if local.is_file():
            with local.open('rb') as stream:
                return selected_rows(stream, names)
        marker = dict(tns_id=0, type='guest', name=guest)
        with requests.Session() as session:
            session.trust_env = False
            with session.get(
                URL,
                headers={'User-Agent': 'tns_marker' + json.dumps(marker)},
                allow_redirects=False,
                stream=True,
                timeout=(5, 30),
            ) as response:
                if response.status_code != 200:
                    raise ValueError('TNS guest catalogue unavailable')
                for block in response.iter_content(1024 * 1024):
                    tmp.write(block)
                    if tmp.tell() > 250_000_000:
                        raise ValueError('Unexpected TNS download size')
        return selected_rows(tmp, names)
