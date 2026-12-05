"""Verify downloaded raw inputs before preparing a backup standard."""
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
