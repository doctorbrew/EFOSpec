"""Hash-bound presentation revisions; numerical evidence stays unchanged."""
import json
from pathlib import Path
from .inventory import sha256


def display_figures(page, kind, evidence_path, original):
    pointer = page.root/'QC/report-display-current.json'
    if not pointer.exists():
        return original
    saved = json.loads(pointer.read_text())
    if saved['night'] != page.night:
        raise ValueError('Display revision night mismatch')
    entry = saved.get(kind, {}).get(str(Path(evidence_path).resolve()))
    # A newer scientific attempt always takes precedence over an old display.
    if not entry or entry['parent_sha256'] != sha256(Path(evidence_path)):
        return original
    for path, digest in entry['figures'].items():
        path = Path(path).resolve()
        if not path.is_relative_to((page.root/'QC').resolve()) or sha256(path) != digest:
            raise ValueError('Display figure changed or outside dated QC')
    return entry['figures']
