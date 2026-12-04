"""Keep downloaded off-night reference standards out of same-night extraction."""
import json
from pathlib import Path


def reduction_inventory(input_dir):
    """Use checksum-verified download paths, excluding unrelated IRAF outputs.

    Without a download manifest, retain the conservative directory inventory.
    A manifest never authorizes changed, missing, or incomplete downloads.
    """
    from .inventory import inventory, sha256
    root = Path(input_dir).resolve()
    manifest_path = root/'download-manifest.json'
    if not manifest_path.is_file():
        return inventory([root])
    manifest = json.loads(manifest_path.read_text())
    paths = []
    for entry in manifest.get('files', []):
        relative = Path(entry.get('path', ''))
        if (entry.get('status') != 'complete' or not relative.parts
                or relative.is_absolute() or '..' in relative.parts):
            raise ValueError('download manifest contains incomplete or invalid raw input')
        path = (root/relative).resolve()
        if not path.is_relative_to(root) or path in paths:
            raise ValueError('download manifest contains duplicate or escaping raw path')
        if not path.is_file() or sha256(path) != entry.get('sha256'):
            raise ValueError('downloaded raw input missing or changed: '+str(relative))
        paths.append(path)
    if not paths:
        raise ValueError('download manifest contains no completed raw files')
    report = inventory(paths)
    report['download_manifest'] = {'path': str(manifest_path), 'sha256': sha256(manifest_path)}
    return report


def associated_standard_exclusions(report, input_dir, night):
    """Exclude only manifest-verified associated standards; never foreign science."""
    root = Path(input_dir).resolve()
    foreign = [f for f in report['frames'] if f['role'] == 'standard_candidate'
               and f['night'] != night.replace('-', '') and 'duplicate_of' not in f]
    manifest_path = root/'download-manifest.json'
    if not foreign or not manifest_path.is_file():
        return {}
    manifest = json.loads(manifest_path.read_text())
    if manifest.get('night') != night:
        raise ValueError('download manifest observing night does not match requested night')
    entries = {}
    for entry in manifest.get('files', []):
        relative = Path(entry.get('path', ''))
        if (entry.get('relation') == 'associated' and entry.get('status') == 'complete'
                and not relative.is_absolute() and relative.parts
                and relative.parts[0] == 'calibrations' and '..' not in relative.parts):
            path = (root/relative).resolve()
            if path.is_relative_to(root/'calibrations'):
                entries.setdefault(str(path), []).append(entry)
    excluded = {}
    for frame in foreign:
        entries_for_frame = entries.get(str(Path(frame['path']).resolve()), [])
        if not entries_for_frame:
            continue
        if len(entries_for_frame) != 1:
            raise ValueError('ambiguous associated-standard download provenance')
        entry = entries_for_frame[0]
        if (entry.get('sha256') != frame['sha256'] or
                entry.get('dp_id', '')+'.fits' != frame['metadata'].get('ARCFILE')):
            raise ValueError('associated-standard download identity/checksum changed: '+Path(frame['path']).name)
        excluded[frame['path']] = ('Associated off-night standard retained as reference only; '
                                   'excluded from same-night extraction and flux calibration.')
    return excluded
