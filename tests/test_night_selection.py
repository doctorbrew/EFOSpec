"""Only complete, unchanged downloads may enter backup calibration."""
import json
from pathlib import Path

import pytest
from astropy.io import fits

from efospec.inventory import sha256
from efospec.night_selection import reduction_inventory


def manifest(root, entries):
    path = root/'download-manifest.json'
    path.write_text(json.dumps({'files': entries}))
    return path


@pytest.fixture
def raw(tmp_path):
    path = tmp_path/'raw.fits'
    fits.PrimaryHDU().writeto(path)
    return {'path': path.name, 'status': 'complete', 'sha256': sha256(path)}


def test_manifest_excludes_unrelated_products_and_records_provenance(tmp_path, raw):
    fits.PrimaryHDU().writeto(tmp_path/'unrelated.fits')
    path = manifest(tmp_path, [raw])
    result = reduction_inventory(tmp_path)
    assert [f['path'] for f in result['frames']] == [str(tmp_path/'raw.fits')]
    assert result['download_manifest'] == {'path': str(path), 'sha256': sha256(path)}


def test_without_manifest_retains_directory_inventory(tmp_path, raw):
    assert len(reduction_inventory(tmp_path)['frames']) == 1


@pytest.mark.parametrize('change', [
    {'status': 'partial'}, {'path': ''}, {'path': '../raw.fits'},
    {'path': '/tmp/raw.fits'}, {'sha256': 'changed'}, {'path': 'missing.fits'},
])
def test_invalid_or_changed_download_fails_closed(tmp_path, raw, change):
    manifest(tmp_path, [dict(raw, **change)])
    with pytest.raises(ValueError):
        reduction_inventory(tmp_path)


def test_duplicate_and_empty_manifests_are_rejected(tmp_path, raw):
    for entries in ([raw, raw], []):
        manifest(tmp_path, entries)
        with pytest.raises(ValueError):
            reduction_inventory(tmp_path)


def test_symlink_cannot_escape_download_directory(tmp_path, raw):
    root = tmp_path/'download'; root.mkdir()
    (root/'link.fits').symlink_to(tmp_path/'raw.fits')
    manifest(root, [dict(raw, path='link.fits')])
    with pytest.raises(ValueError, match='escaping'):
        reduction_inventory(root)
