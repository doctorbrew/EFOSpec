import json
from pathlib import Path
from zipfile import ZipFile

from astropy.io import fits
import numpy as np
import pytest

from efospec.collaborator_package import package_spectrum


@pytest.fixture
def prepared(tmp_path):
    folder = tmp_path / 'prepared'
    folder.mkdir()
    stem = 'tAT2026a_20261203_Gr11_Free_slit1.5_1_f'
    h = fits.Header({'OBJECT': 'AT2026a', 'DATE-OBS': '2026-12-04T01:00:00',
                     'BUNIT': 'erg / (s cm2 Angstrom)', 'CRVAL1': 4000., 'CDELT1': 4.,
                     'CRPIX1': 1., 'EPSTATUS': 'PROVISIONAL', 'FLXVALID': False})
    fits.writeto(folder / (stem + '.fits'), np.ones((4, 1, 3)), h, checksum=True)
    np.savetxt(folder / (stem + '.asci'), [[4000, 1], [4004, 1], [4008, 1]])
    (folder / 'FitSpectrum_AT2026a_Gr11_air.jpg').write_bytes(b'preview')
    (folder / '_extraction').mkdir()
    (folder / '_extraction/FitTrace_AT2026a_Gr11_air.jpg').write_bytes(b'trace')
    (folder / '_hostemission').mkdir()
    (folder / '_hostemission/FitQC_AT2026a_catalogues.jpg').write_bytes(b'acquisition')
    (folder / 'record.json').write_text('{}')
    (folder / '.DS_Store').write_bytes(b'finder')
    return folder, tmp_path, stem


def build(prepared, **kwargs):
    folder, root, _ = prepared
    return package_spectrum(folder, night='2026-12-03', target='AT2026a', project_root=root, **kwargs)


def test_package_layout_preserves_bytes_and_status(prepared):
    folder, root, stem = prepared
    original = {p: p.read_bytes() for p in folder.rglob('*') if p.is_file()}
    result = build(prepared)
    archive = Path(result['archive'])
    assert archive.parent == root / 'runs/publication/2026-12-03'
    assert 'PROVISIONAL' in archive.name
    with ZipFile(archive) as z:
        assert z.testzip() is None
        assert set(z.namelist()) == {stem+'.fits', stem+'.asci', 'FitSpectrum_AT2026a_Gr11_air.jpg',
            '_extraction/FitTrace_AT2026a_Gr11_air.jpg', '_hostemission/FitQC_AT2026a_acquisition.jpg'}
        assert z.read(stem+'.fits') == original[folder/(stem+'.fits')]
        assert z.read('_hostemission/FitQC_AT2026a_acquisition.jpg') == b'acquisition'
    assert all(p.read_bytes() == b for p, b in original.items())
    audit = json.loads(Path(result['verification']).read_text())
    assert audit['status'] == 'passed'
    assert audit['spectra'][0]['status'] == 'PROVISIONAL'


@pytest.mark.parametrize('fault', ['ascii', 'target', 'date', 'counts', 'missing_ascii', 'missing_flags', 'collision'])
def test_invalid_package_never_creates_archive(prepared, fault):
    folder, root, stem = prepared
    product = folder / (stem+'.fits')
    if fault == 'ascii':
        np.savetxt(folder/(stem+'.asci'), [[4000, 8], [4004, 1], [4008, 1]])
    elif fault in ('target', 'date', 'counts'):
        with fits.open(product, mode='update') as hdus:
            key, value = {'target': ('OBJECT', 'SNwrong'), 'date': ('DATE-OBS', '2026-11-01T01:00:00'),
                          'counts': ('BUNIT', 'electron')}[fault]
            hdus[0].header[key] = value
    elif fault == 'missing_ascii':
        (folder/(stem+'.asci')).unlink()
    elif fault == 'missing_flags':
        with (folder/(stem+'.asci')).open('a') as f:
            f.write('# pixel flags: '+stem+'.quality.asci\n')
    else:
        (folder/'_hostemission/FitQC_AT2026a_acquisition.jpg').write_bytes(b'different')
    with pytest.raises((ValueError, OSError)):
        build(prepared)
    assert not list((root/'runs/publication').rglob('*.zip'))


def test_quality_sidecar_preserved(prepared):
    folder, _, stem = prepared
    q = folder/(stem+'.quality.asci')
    np.savetxt(q, [[4000, 4, 4, 4, 4], [4004, 0, 0, 0, 0], [4008, 8, 8, 8, 8]])
    with fits.open(folder/(stem+'.fits'), mode='update') as hdus:
        hdus.append(fits.ImageHDU(np.array([[4, 0, 8]]*4), name='CALIBRATION_FLAGS'))
    result = build(prepared)
    with ZipFile(result['archive']) as z:
        assert z.read(q.name) == q.read_bytes()


def test_cannot_overwrite_or_escape_output_root(prepared):
    result = build(prepared)
    original = Path(result['archive']).read_bytes()
    with pytest.raises(FileExistsError):
        build(prepared, output=result['archive'])
    assert Path(result['archive']).read_bytes() == original
    with pytest.raises(ValueError, match='runs/publication'):
        build(prepared, output=prepared[1]/'bad.zip')


def test_cli(prepared, capsys):
    from efospec.__main__ import main
    folder, root, _ = prepared
    assert main(['share-spectrum', str(folder), '--night', '2026-12-03', '--target', 'AT2026a',
                 '--project-root', str(root)]) == 0
    assert Path(json.loads(capsys.readouterr().out)['archive']).is_file()
