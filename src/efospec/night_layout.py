"""Recognise a published night without following historical output shortcuts."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .inventory import sha256

SCIENCE = ('extraction', 'wavelength_calib', 'flux_calib',
           'host_search_2Dspec', 'acquisition_NEDCrossmatch')
QC = ('calibrations', 'diagnostics', 'pypeit', 'recipes', 'logs', 'metadata')
FOLDERS = (*SCIENCE, *('QC/' + name for name in QC))


@dataclass(frozen=True)
class NightLayout:
    date_root: Path
    mode: str
    current: Path | None


def safe_path(root, relative):
    path = Path(relative)
    if path.is_absolute() or '..' in path.parts or not path.parts:
        raise ValueError(f'Unsafe night path {relative}')
    for part in path.parts:
        root = root / part
        if root.is_symlink():
            raise ValueError(f'Output shortcut {root}')
    return root


def resolve_night(project: Path, night: str) -> NightLayout:
    if date.fromisoformat(night).isoformat() != night:
        raise ValueError('Use YYYY-MM-DD')
    root = safe_path(Path(project).resolve(), Path('runs')/night)
    legacy = root/'efospec'
    if legacy.is_symlink():
        raise ValueError('Legacy root must not be a shortcut')
    # A flat publication owns just the latest-log shortcut under efospec/.
    # Never mistake an actual historical reduction tree for that shortcut.
    managed = False
    if legacy.is_dir() and not (root/'QC').is_symlink():
        for name in ('current', 'pending'):
            path = safe_path(root, f'QC/metadata/{name}.json')
            if path.is_file():
                record = json.loads(path.read_text())
                if 'index_sha256' in record or 'efospec/index.html' in record.get('new', {}):
                    managed = True
        if managed:
            safe_path(legacy, 'index.html')
            if any(p.name not in ('index.html','.DS_Store') for p in legacy.iterdir()):
                raise ValueError('Mixed flat and legacy outputs')
    if legacy.is_dir() and not managed:
        safe_path(legacy,'logs')
        safe_path(legacy,'nightly/current.json')
        if any((root/name).exists() for name in SCIENCE) or (
                not (root/'QC').is_symlink() and (root/'QC/metadata/current.json').exists()):
            raise ValueError('Mixed flat and legacy outputs')
        return NightLayout(root, 'legacy', legacy/'nightly/current.json')
    for folder in (*FOLDERS, 'history'):
        safe_path(root, folder)
    current = safe_path(root, 'QC/metadata/current.json')
    pending = safe_path(root, 'QC/metadata/pending.json')
    if pending.exists() or current.exists():
        for path in (pending, current):
            if path.exists() and json.loads(path.read_text()).get('night') != night:
                raise ValueError('Night record belongs to another date')
        return NightLayout(root, 'flat', current)
    if root.exists() and any(p.name not in ('pyraf', '.DS_Store') for p in root.iterdir()):
        raise ValueError('Unrecognised night layout. Inspect before writing.')
    return NightLayout(root, 'new', None)


def latest_log(layout: NightLayout) -> Path:
    if layout.mode == 'legacy':
        return layout.date_root/'efospec/index.html'
    if (layout.date_root/'QC/metadata/pending.json').exists():
        raise ValueError('Unfinished publication')
    if not layout.current or not layout.current.is_file():
        raise ValueError('No published night')
    record = json.loads(layout.current.read_text())
    path = safe_path(layout.date_root, record['report'])
    if path.parent != layout.date_root or sha256(path) != record['report_sha256']:
        raise ValueError('Invalid nightly report')
    return path
