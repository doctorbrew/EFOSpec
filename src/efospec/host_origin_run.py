"""Add an immutable spatial check to one saved exposure, without reduction."""
from datetime import datetime, timezone
import json
from pathlib import Path
import numpy as np

from .host_origin import save_origin_check
from .inventory import sha256


def check_record(root, night, path, *, update_report=False):
    from .redshift_report import evidence_inside_night
    root = Path(root).resolve(); path = Path(path).resolve()
    if root.parent.name != night or not evidence_inside_night(path, root):
        raise ValueError('Spatial check must belong to requested observing night')
    record = json.loads(path.read_text()); parent_hash = sha256(path)
    current = json.loads((root/'nightly/current.json').read_text())
    revision = (root/'nightly'/current['revision']).resolve()
    if current['night'] != night or revision.parent != root/'nightly':
        raise ValueError('Invalid nightly revision')
    directory = revision/'QC/host-origin-reviews'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    if sha256(Path(record['images'])) != record['images_sha256']:
        raise ValueError('Spatial-origin images changed')
    with np.load(record['images']) as packet:
        arrays = {k:packet[k].copy() for k in packet.files}
    entry = save_origin_check(record, arrays, directory)
    if sha256(path) != parent_hash:
        raise ValueError('Parent redshift record changed during diagnostic')
    if update_report:
        pointer = root/'QC/host-origin-current.json'
        saved = json.loads(pointer.read_text()) if pointer.exists() else dict(night=night, records={})
        if saved['night'] != night:
            raise ValueError('Spatial-origin pointer night mismatch')
        saved['records'][Path(record['raw']).name] = dict(entry, parent=str(path), parent_sha256=parent_hash)
        pointer.parent.mkdir(parents=True, exist_ok=True)
        temporary = directory/'pointer.json'
        temporary.write_text(json.dumps(saved, indent=2)+'\n'); temporary.replace(pointer)
    return entry
