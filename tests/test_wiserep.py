import csv
import io
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest
from astropy.io import fits
from astropy.time import Time

from efospec.delivery import digest
from efospec.wiserep import init_manifest, package, main, DEFAULT_OBSERVERS, DEFAULT_REDUCERS
from functools import partial

zip_package = partial(package, archive_format="zip")


@pytest.fixture
def reviewed(tmp_path):
    rows = []
    for name, visibility in [('AT2026public', 'public'), ('AT2026private', 'private')]:
        h = fits.Header(dict(
            OBJECT=name, INSTRUME='EFOSC', FILETYPE=22208, WAVEMED='air',
            SPECSYS='TOPOCENT', CTYPE1='LINEAR', CUNIT1='Angstrom', CRVAL1=4000.,
            CRPIX1=1., CDELT1=5.5, BUNIT='erg / (s cm2 Angstrom)', EXPTIME=100.5,
            RA=10., DEC=-20., GRISM='Gr13', FILTER='Free', SLIT='slit1.0',
            EPSTATUS='EXPERIMENTAL', QUALITY='Rapid', WAVEVAL=True, FLXVALID=True))
        h['DATE-OBS'] = '2026-11-11T02:34:56.789'
        h['MJD-OBS'] = Time(h['DATE-OBS']).mjd
        data = np.ones((4, 1, 5)) * 1e-16
        data[0, 0, 2] = -2e-17
        mask = np.ones(data.shape, dtype=np.uint8)
        mask[:, :, 1] = 0
        product = tmp_path / f't{name}_20261110_Gr13_Free_slit1.0_1_f.fits'
        fits.HDUList([fits.PrimaryHDU(data, h), fits.ImageHDU(mask, name='VALID')]).writeto(product, checksum=True)
        rows.append(dict(
            product=product.name, sha256=digest(product), object=name,
            observers='Test Observer', reducers='Test Reducer', reviewer='Reviewer',
            review_notes='Synthetic review', source_group='Test team',
            reduction_date='2026-11-12T13:00:00', spectrum_type='Object',
            identity_reviewed=True, wavelength_reviewed=True, flux_reviewed=True,
            release_authorized=True, quality='Rapid', visibility=visibility,
            associated_groups=['Restricted team'] if visibility == 'private' else [],
            proprietary_until='2099-01-01T00:00:00' if visibility == 'private' else None,
        ))
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps(dict(observing_night='2026-11-10', spectra=rows)))
    return manifest, rows


def rewrite(manifest, rows, **extra):
    manifest.write_text(json.dumps(dict(observing_night='2026-11-10', spectra=rows, **extra)))


def pessto_inputs(manifest, rows):
    """Real FITS fixture with independently bound raw observational metadata."""
    for row in rows:
        source = manifest.parent / row['product']
        raw = manifest.parent / (row['object'] + '_raw.fits')
        h = fits.getheader(source)
        h['ARCFILE'] = raw.name
        h['ORIGFILE'] = 'observing-template-001.fits'
        h['HIERARCH ESO OBS PROG ID'] = '117.TEST.001'
        h['HIERARCH ESO TEL AMBI TEMP'] = 12.5
        h['CTYPE1'] = 'PIXEL'  # Must never replace the calibrated wavelength WCS.
        h['QUALITY'] = 'Final'  # Must never promote the source quality.
        fits.PrimaryHDU(np.zeros((8, 8)), h).writeto(raw, checksum=True)
        with fits.open(source, mode='update') as hd:
            hd[0].header['ARCFILE'] = raw.name
            for x in hd: x.add_checksum()
        row.update(sha256=digest(source), raw=str(raw), raw_sha256=digest(raw))
        image = manifest.parent / (row['object'] + '_2df.fits')
        ih = fits.getheader(source)
        ih['DISPAXIS'] = 2; ih['CTYPE2'] = 'LINEAR'
        ih['CRVAL2'] = 4000.; ih['CRPIX2'] = 1.; ih['CD2_2'] = 5.5
        fits.PrimaryHDU(np.full((5, 3), 1e-17), ih).writeto(image, checksum=True)
        row['related_files'] = [dict(path=str(image), sha256=digest(image), role='2d')]


def test_pessto_profile_roundtrip_preserves_science_and_restores_observational_headers(reviewed):
    import tarfile
    manifest, rows = reviewed
    pessto_inputs(manifest, rows)
    rewrite(manifest, rows, export_profile='pessto', run_mjd=61383)
    out = package(manifest, manifest.parent/'pessto', timestamp='2026-12-14T12:00:00')
    for prefix, row in zip(['pub', 'priv'], rows):
        name = f"t{row['object']}_20261110_Gr13_Free_slit1.0_61383_1_f.fits"
        with tarfile.open(out/f'{prefix}_pessto_20261214_12_00_Rapid_upload.tgz') as tar:
            table = tar.extractfile('pessto_20261214_12_00_Rapid_upload.txt').read().decode().splitlines()[2].split('\t')
            assert table[2] == name
            with fits.open(io.BytesIO(tar.extractfile(name).read())) as hd:
                h = hd[0].header
                np.testing.assert_array_equal(hd[0].data, fits.getdata(manifest.parent/row['product']))
                assert h['ESO OBS PROG ID'] == '117.TEST.001'
                assert h['ORIGFILE'] == 'observing-template-001.fits'
                assert h['CTYPE1'] == 'LINEAR' and h['QUALITY'] == 'Rapid'
                assert h['WAVELMIN'] == pytest.approx(399.725)
                assert h['WAVELMAX'] == pytest.approx(402.475)
                assert h['SPEC_BIN'] == .55
                assert h['OBSERVER'] == 'Test Observer'
                assert hd[0].verify_checksum() == 1
        assert digest(manifest.parent/row['product']) == row['sha256']
    coverage = json.loads((out/'coverage.json').read_text())
    assert coverage['spectra'][0]['grid_angstrom'] == [4000., 4022.]
    assert coverage['spectra'][0]['ascii_samples'] == 4
    assert coverage['spectra'][0]['invalid_samples'] == 1


def test_pessto_refuses_missing_coverage_without_extending_spectrum(reviewed):
    manifest, rows = reviewed
    pessto_inputs(manifest, rows)
    rewrite(manifest, rows, export_profile='pessto', run_mjd=61383,
            required_wavelength_range=[3900., 4020.])
    out=manifest.parent/'short-coverage'
    with pytest.raises(ValueError, match='coverage'):
        package(manifest, out)
    assert not out.exists()


@pytest.mark.parametrize('damage', ['missing', 'wrong_object', 'uncalibrated', 'empty'])
def test_pessto_archive_validator_checks_required_2d_contents(reviewed, damage):
    import tarfile
    from efospec.wiserep_tar import validate_tar
    manifest, rows = reviewed
    pessto_inputs(manifest, rows)
    rewrite(manifest, rows[:1], export_profile='pessto', run_mjd=61383)
    out = package(manifest, manifest.parent/'complete')
    broken = manifest.parent/'broken.tgz'
    with tarfile.open(next(out.glob('*.tgz'))) as src, tarfile.open(broken, 'w:gz') as dst:
        for member in src:
            data = src.extractfile(member).read()
            if member.name.endswith('_2df.fits'):
                if damage == 'missing':
                    continue
                with fits.open(io.BytesIO(data)) as hd:
                    if damage == 'wrong_object':
                        hd[0].header['OBJECT'] = 'AT2026wrong'
                    elif damage == 'uncalibrated':
                        hd[0].header['FLXVALID'] = False
                    else:
                        hd[0].data[:] = np.nan
                    payload = io.BytesIO()
                    hd.writeto(payload, checksum=True)
                    data = payload.getvalue()
            elif damage == 'missing' and member.name.endswith('.txt'):
                lines = data.decode().splitlines()
                row = lines[2].split('\t'); row[27] = 'NULL'
                lines[2] = '\t'.join(row); data = ('\n'.join(lines)+'\n').encode()
            member.size = len(data)
            dst.addfile(member, io.BytesIO(data))
    with pytest.raises(ValueError, match='2D'):
        validate_tar(broken, strict=True)


def test_pessto_rejects_raw_header_from_another_exposure(reviewed):
    manifest, rows = reviewed
    pessto_inputs(manifest, rows)
    raw=Path(rows[0]['raw'])
    with fits.open(raw,mode='update') as hd:
        hd[0].header['EXPTIME']=99.
        hd[0].add_checksum()
    rows[0]['raw_sha256']=digest(raw)
    rewrite(manifest, rows, export_profile='pessto', run_mjd=61383)
    with pytest.raises(ValueError, match='Raw.*EXPTIME'):
        package(manifest, manifest.parent/'wrong-raw')


@pytest.mark.parametrize('options', [{}, {'require_2d': False}])
def test_pessto_always_requires_2d_and_canonicalizes_scaled_attachment(reviewed, options):
    import tarfile
    manifest, rows = reviewed
    pessto_inputs(manifest, rows)
    rows[0]['related_files'] = []
    rewrite(manifest, rows[:1], export_profile='pessto', run_mjd=61383, **options)
    with pytest.raises(ValueError, match='2D'):
        package(manifest, manifest.parent/'missing-2d')
    h=fits.getheader(manifest.parent/rows[0]['product'])
    h['BUNIT']='1e-20 erg / (s cm2 Angstrom)'
    h['CRVAL2']=4000.; h['CRPIX2']=1.; h['CD2_2']=5.5
    h['CTYPE2']='LINEAR';h['DISPAXIS']=2
    image=manifest.parent/'arbitrary_2df.fits'
    fits.PrimaryHDU(np.full((5,8),1000.),h).writeto(image,checksum=True)
    rows[0]['related_files']=[dict(path=str(image),sha256=digest(image),role='2d')]
    rewrite(manifest, rows[:1], export_profile='pessto', run_mjd=61383, require_2d=True)
    out=package(manifest, manifest.parent/'with-2d',timestamp='2026-12-14T12:00:00')
    with tarfile.open(next(out.glob('*.tgz'))) as tar:
        table=tar.extractfile('pessto_20261214_12_00_Rapid_upload.txt').read().decode().splitlines()[2].split('\t')
        assert table[27] == 'tAT2026public_20261110_Gr13_Free_slit1.0_61383_1_2df.fits'
        with fits.open(io.BytesIO(tar.extractfile(table[27]).read())) as hd:
            np.testing.assert_allclose(hd[0].data,1e-17,rtol=1e-12,atol=0)
            assert hd[0].header['FILETYPE']==22209
            assert hd[0].header['BUNIT']=='erg/cm2/s/Angstrom'
        with fits.open(io.BytesIO(tar.extractfile(table[2]).read())) as hd:
            assert hd[0].header['ASSON1']==table[27]


def test_pessto_2d_rectification_preserves_flux_and_masks_bad_pixels():
    # A two-to-one binning must average density, not add it or fill masked bins.
    from efospec.wiserep_2d import rectify_columns
    wave=np.array([[4000.,4000.],[4002.,4002.],[4004.,4004.],[4006.,4006.]])
    image=np.array([[1.,2.],[3.,4.],[5.,6.],[7.,8.]])
    mask=np.ones((4,2),bool);mask[0,1]=False
    flux,valid=rectify_columns(image,wave,np.ones_like(image),mask,
                               np.full_like(image,1e-17),np.array([4001.,4005.]))
    np.testing.assert_allclose(flux[:,0],[2e-17,6e-17],rtol=1e-12,atol=0)
    assert np.isnan(flux[0,1]) and not valid[0,1]
    assert flux[1,1]==pytest.approx(7e-17,rel=1e-12,abs=0)


def test_pessto_init_binds_raw_and_2d_export_rejects_changed_saved_inputs(reviewed):
    from efospec.wiserep_2d import export_saved_2d
    manifest,rows=reviewed
    source=manifest.parent/rows[0]['product']
    # Mirror the real dated reduction/products directory and saved run manifest.
    product_dir=manifest.parent/'reduction'/'products';product_dir.mkdir(parents=True)
    import shutil
    product=product_dir/source.name;shutil.copyfile(source,product)
    with fits.open(product,mode='update') as hd:
        hd[0].header['FLUXCAL']='NATIVE'
        for x in hd:x.add_checksum()
    run=product_dir.parent/'run.json'
    run.write_text(json.dumps({'results':[dict(product=str(product),raw=str(source),
        raw_sha256='wrong',images='missing.npz',images_sha256='wrong')]}))
    output=manifest.parent/'profile-review.json'
    init_manifest('2026-11-10',[product],output,profile='pessto',run_mjd=61383)
    assert json.loads(output.read_text())['spectra'][0]['raw']==str(source)
    with pytest.raises(ValueError,match='hash'):
        export_saved_2d(product,manifest.parent/'export_2df.fits')


def native_source(reviewed, folder):
    pytest.importorskip('pypeit')
    from pypeit import dataPaths
    from pypeit.core.wave import airtovac
    from astropy import units as u
    manifest,rows=reviewed
    pessto_inputs(manifest,rows)
    source=manifest.parent/rows[0]['product']
    product_dir=folder/'products';product_dir.mkdir(parents=True)
    import shutil
    product=product_dir/source.name;shutil.copyfile(source,product)
    with fits.open(product,mode='update') as hd:
        hd[0].header['FLUXCAL']='NATIVE';hd[0].header['GAINEPAD']=1.1
        for x in hd:x.add_checksum()
    raw=Path(rows[0]['raw'])
    with fits.open(raw,mode='update') as hd:
        hd[0].header['HIERARCH ESO TEL AIRM START']=1.1;hd[0].add_checksum()
    response=product_dir.parent/'response.fits'
    w=airtovac(np.linspace(3900.,4200.,100)*u.AA).value
    table=fits.BinTableHDU.from_columns([
        fits.Column(name='WAVE',format='D',array=w),
        fits.Column(name='ZEROPOINT',format='D',array=np.full(100,20.)),
        fits.Column(name='VALID',format='L',array=np.ones(100,bool))],name='RESPONSE')
    fits.HDUList([fits.PrimaryHDU(header=fits.Header(dict(EXTFILE='lasillaextinct.dat',GAINEPAD=1.1))),table]).writeto(response,checksum=True)
    extinction=Path(dataPaths.extinction.get_file_path('lasillaextinct.dat'))
    image=product_dir.parent/'images.npz'
    wave=np.broadcast_to((4000.+np.arange(5)*5.5)[:,None],(5,3))
    mask=np.zeros((5,3),int);mask[2,1]=1
    np.savez(image,data=np.full((5,3),10.),waveair=wave,ivar=np.ones((5,3)),mask=mask,
             spatial_origin=350,raw_y_origin=25)
    run=product_dir.parent/'run.json'
    run.write_text(json.dumps({'results':[dict(product=str(product),raw=str(raw),raw_sha256=digest(raw),
        images=str(image),images_sha256=digest(image),sensitivity=dict(path=str(response),sha256=digest(response)),
        extinction=dict(path=str(extinction),sha256=digest(extinction)))]}))
    return product, raw, image, response, run


def test_saved_2d_export_uses_real_response_and_preserves_input_bytes(reviewed):
    from efospec.wiserep_2d import export_saved_2d
    manifest, rows = reviewed
    product, raw, image, response, run = native_source(reviewed, manifest.parent/'native-run')
    before={p:digest(p) for p in (product,raw,image,response,run)}
    target=manifest.parent/'new_2df.fits';export_saved_2d(product,target)
    with fits.open(target) as hd:
        assert len(hd)==1 and hd[0].data.shape==(5,3)
        assert np.isnan(hd[0].data[2,1])
        assert np.sum(np.isfinite(hd[0].data))==14
        assert np.all(hd[0].data[:,0]>0) and np.all(hd[0].data[:,0]<1e-10)
        assert hd[0].header['CRVAL2']==4000. and hd[0].header['CD2_2']==5.5
        assert hd[0].header['CRVAL1']==450. and hd[0].header['RAWX0']==449
        assert hd[0].verify_checksum()==1
    assert all(digest(p)==value for p,value in before.items())
    with pytest.raises(ValueError,match='exists'):
        export_saved_2d(product,target)


def test_split_roundtrip_and_metadata(reviewed):
    manifest, rows = reviewed
    sources = {manifest.parent / row['product']: row['sha256'] for row in rows}
    output = zip_package(manifest, manifest.parent / 'out')
    for visibility, other in [('public', 'private'), ('private', 'public')]:
        archive = output / f'efospec_2026-11-10_upload_{visibility}.zip'
        with ZipFile(archive) as zipped:
            assert zipped.testzip() is None
            assert not any(other in name for name in zipped.namelist())
            table = list(csv.reader(io.StringIO(zipped.read('pesstowise-metadata.tsv').decode()), delimiter='\t'))
            assert len(table) == 2 and all(len(r) == 28 for r in table)
            row = dict(zip(table[0], table[1]))
            assert row['Inst-Id'] == '31'
            assert row['Exptime'] == '100.5'  # no truncation
            assert row['Slit'] == '1.0'
            assert row['Obs-UT [HH:MM:SS]'] == '02:34:56.789000'
            assert row['Grating'] == 'NULL'  # Free filter is not a grating
            assert row['Redshift'] == row['Obj-type-Id'] == 'NULL'
            access = json.loads(zipped.read('access.json'))
            assert access['visibility'] == visibility
            assert len(access['spectra']) == 1
            ascii_data = np.loadtxt(io.BytesIO(zipped.read(row['Ascii-filename'])))
            assert ascii_data.shape == (4, 2)
            np.testing.assert_array_equal(ascii_data[:, 0], [4000, 4011, 4016.5, 4022])
            assert ascii_data[1, 1] == -2e-17
            with fits.open(io.BytesIO(zipped.read(row['FITS-filename'])), checksum=True) as hdus:
                for hdu in hdus:
                    assert hdu.verify_checksum() == hdu.verify_datasum() == 1
                np.testing.assert_array_equal(hdus[0].data, fits.getdata(manifest.parent / row['FITS-filename']))
                assert hdus[0].header['WAVEMED'] == 'air'
                assert hdus[0].header['EPSTATUS'] == 'EXPERIMENTAL'
                assert hdus[0].header['OBSERVER'] == 'Test Observer'
                assert hdus[0].header['REDUCER'] == 'Test Reducer'
                assert hdus[0].header['DATE-RED'] == '2026-11-12T13:00:00'
                if visibility == 'private':
                    assert hdus[0].header['WISEREP PROPRIETARY UNTIL'] == '2099-01-01T00:00:00'
            if visibility == 'public':
                for name in zipped.namelist():
                    assert b'AT2026private' not in zipped.read(name)
                    assert b'Restricted team' not in zipped.read(name)
            for line in zipped.read('SHA256SUMS').decode().splitlines():
                from hashlib import sha256
                checksum, filename = line.split('  ', 1)
                assert sha256(zipped.read(filename)).hexdigest() == checksum
    assert (output / 'efospec_2026-11-10_upload_private.zip').stat().st_mode & 0o777 == 0o600
    assert all(digest(path) == before for path, before in sources.items())


@pytest.mark.parametrize('changes', [
    {'visibility': None}, {'release_authorized': False}, {'flux_reviewed': False},
    {'quality': 'Final'}, {'observers': 'Name\tother'}, {'review_notes': 'a\nb'},
    {'sha256': 'bad'}, {'redshift': float('nan')}, {'object_type_id': True},
    {'visibility': 'private', 'associated_groups': []},
    {'visibility': 'private', 'associated_groups': ['team'], 'proprietary_until': '2020-01-01T00:00:00'},
    {'visibility': 'public', 'associated_groups': ['Restricted team']},
    {'object': 'DifferentObject'},
])
def test_invalid_review_is_atomic(reviewed, changes):
    manifest, rows = reviewed
    rows[0].update(changes)
    rewrite(manifest, rows)
    with pytest.raises(ValueError):
        zip_package(manifest, manifest.parent / 'out')
    assert not (manifest.parent / 'out').exists()
    assert not list(manifest.parent.glob('.wiserep-*'))


def test_content_cannot_cross_access_classes(reviewed):
    manifest, rows = reviewed
    copied = manifest.parent / 'renamed.fits'
    copied.write_bytes((manifest.parent / rows[0]['product']).read_bytes())
    rows[1].update(product=copied.name, sha256=digest(copied))
    rewrite(manifest, rows)
    with pytest.raises(ValueError, match='across public/private'):
        zip_package(manifest, manifest.parent / 'out')


def test_product_cannot_overwrite_package_metadata(reviewed):
    manifest, rows = reviewed
    source = manifest.parent / 'access.json'
    source.write_bytes((manifest.parent / rows[0]['product']).read_bytes())
    rows[0].update(product=source.name, sha256=digest(source))
    rewrite(manifest, rows)
    with pytest.raises(ValueError, match='.fits filenames'):
        zip_package(manifest, manifest.parent / 'out')


def test_related_files_are_explicit_and_hashed(reviewed):
    manifest, rows = reviewed
    plot = manifest.parent / 'classification.png'
    plot.write_bytes(b'fixture attachment')
    rows[1]['related_files'] = [dict(path=plot.name, role='plot', sha256=digest(plot))]
    rewrite(manifest, rows)
    output = zip_package(manifest, manifest.parent / 'out')
    with ZipFile(output / 'efospec_2026-11-10_upload_private.zip') as z:
        assert z.read(plot.name) == plot.read_bytes()
        assert plot.name in z.read('pesstowise-metadata.tsv').decode()
    with ZipFile(output / 'efospec_2026-11-10_upload_public.zip') as z:
        assert plot.name not in z.namelist()
    plot.write_bytes(b'changed')
    with pytest.raises(ValueError, match='hash mismatch'):
        zip_package(manifest, manifest.parent / 'second')


def test_init_requires_review_and_never_overwrites(reviewed):
    manifest, rows = reviewed
    output = init_manifest('2026-11-10', [manifest.parent / rows[0]['product']], manifest.parent / 'review.json')
    cfg = json.loads(output.read_text())
    assert cfg['spectra'][0]['source_group'] == 'ePESSTO+'
    assert cfg['spectra'][0]['observers'] == DEFAULT_OBSERVERS
    assert cfg['spectra'][0]['reducers'] == DEFAULT_REDUCERS
    assert cfg['private_defaults']['associated_groups'] == ['ePESSTO+']
    assert cfg['spectra'][0]['associated_groups'] == []
    assert cfg['spectra'][0]['visibility'] is None
    assert cfg['spectra'][0]['release_authorized'] is False
    with pytest.raises(ValueError):
        zip_package(output, manifest.parent / 'out')
    with pytest.raises(FileExistsError):
        init_manifest('2026-11-10', [manifest.parent / rows[0]['product']], output)


def test_manifest_group_defaults_apply_only_to_private_spectra(reviewed):
    manifest, rows = reviewed
    output = init_manifest('2026-11-10', [manifest.parent / r['product'] for r in rows],
                           manifest.parent / 'defaults.json')
    config = json.loads(output.read_text())
    for initialized, reviewed_row in zip(config['spectra'], rows):
        initialized.update({k: v for k, v in reviewed_row.items()
                            if k not in {'source_group', 'associated_groups', 'observers', 'reducers'}})
    # Retain the generated private default, with no per-spectrum override.
    for groups, expected in [(None, 'ePESSTO+'), (['Other collaboration'], 'Other collaboration')]:
        config['spectra'][1]['associated_groups'] = groups or []
        output.write_text(json.dumps(config))
        destination = package(output, manifest.parent / expected)
        for access in ('public', 'private'):
            row = next(r for r in rows if r['visibility'] == access)
            header = fits.getheader(destination / access / row['product'])
            assert header['WISEREP SOURCE GROUP'] == 'ePESSTO+'
            assert header['OBSERVER'] == DEFAULT_OBSERVERS
            assert header['REDUCER'] == DEFAULT_REDUCERS
            if access == 'private':
                assert header['WISEREP ASSOCIATED GROUPS'] == expected
            else:
                assert 'WISEREP ASSOCIATED GROUPS' not in header
    config['spectra'][1]['associated_groups'] = ''
    output.write_text(json.dumps(config))
    with pytest.raises(ValueError, match='Invalid associated_groups'):
        package(output, manifest.parent / 'invalid-groups')


def test_single_class_no_empty_archive_and_no_overwrite(reviewed):
    manifest, rows = reviewed
    rewrite(manifest, rows[:1])
    output = zip_package(manifest, manifest.parent / 'out')
    assert len(list(output.glob('*.zip'))) == 1
    with pytest.raises(ValueError, match='exists'):
        zip_package(manifest, output)


def test_wrong_night_rejected(reviewed):
    manifest, rows = reviewed
    manifest.write_text(json.dumps(dict(observing_night='2026-10-28', spectra=rows)))
    with pytest.raises(ValueError, match='outside'):
        zip_package(manifest, manifest.parent / 'out')


def test_cli_failure_has_no_traceback(reviewed, capsys):
    manifest, rows = reviewed
    rows[0]['visibility'] = None
    rewrite(manifest, rows)
    with pytest.raises(SystemExit) as exc:
        main(['build', str(manifest), str(manifest.parent / 'out')])
    assert exc.value.code == 2
    assert 'Packaging failed' in capsys.readouterr().err


def test_public_copy_replaces_old_private_delivery_headers(reviewed):
    manifest, rows = reviewed
    source = manifest.parent / rows[0]['product']
    with fits.open(source, mode='update', checksum=True) as hdus:
        hdus[0].header['HIERARCH WISEREP ASSOCIATED GROUPS'] = 'Old secret group'
        hdus[0].header['HIERARCH WISEREP PROPRIETARY UNTIL'] = '2099-01-01T00:00:00'
    rows[0]['sha256'] = digest(source)
    rewrite(manifest, rows)
    out = zip_package(manifest, manifest.parent / 'out')
    h = fits.getheader(out / 'public' / source.name)
    assert 'WISEREP ASSOCIATED GROUPS' not in h
    assert 'WISEREP PROPRIETARY UNTIL' not in h
    assert h['PESSTO ACCESS'] == 'public'
    assert 'WISEREP ASSOCIATED GROUPS' in fits.getheader(source)


@pytest.mark.parametrize('key,value', [
    ('WAVEVAL', False), ('FLXVALID', False), ('EPSTATUS', 'PROVISIONAL'),
    ('BUNIT', 'count'), ('WAVEMED', 'vacuum'), ('MJD-OBS', 0.),
])
def test_unusable_products_are_not_silently_packaged(reviewed, key, value):
    manifest, rows = reviewed
    source = manifest.parent / rows[0]['product']
    with fits.open(source, mode='update', checksum=True) as hdus:
        hdus[0].header[key] = value
    rows[0]['sha256'] = digest(source)
    rewrite(manifest, rows)
    with pytest.raises(ValueError):
        zip_package(manifest, manifest.parent / 'out')
    assert not (manifest.parent / 'out').exists()


def test_tgz_matches_supplied_preamble_and_minimal_members(reviewed):
    import tarfile
    from efospec.wiserep_tar import validate_tar
    manifest, rows = reviewed
    before = {row['product']: digest(manifest.parent / row['product']) for row in rows}
    out = package(manifest, manifest.parent / 'tgz', timestamp='2026-11-18T14:03:00')
    preamble = (Path(__file__).parent / 'fixtures/pesstowise-upload-preamble.txt').read_bytes()
    for visibility, other in [('public', 'private'), ('private', 'public')]:
        archive = out / f'pessto_20261118_14_03_Rapid_upload_{visibility}.tgz'
        assert validate_tar(archive)['spectra'] == 1
        with tarfile.open(archive) as tar:
            assert len(tar.getmembers()) == 3
            assert all(m.isfile() and '/' not in m.name and not m.name.startswith('._') for m in tar)
            table = tar.extractfile('pessto_20261118_14_03_Rapid_upload.txt').read()
            assert table.startswith(preamble)
            row = table.decode().splitlines()[2].split('\t')
            assert len(row) == 28
            assert row[7] == '100'  # legacy table seconds; FITS retains 100.5
            assert row[19] == 'Free' and row[23] == '0'
            assert row[4] == '02:34:56.789' and row[10] == '2026-11-12'
            assert row[26:] == ['NULL', 'NULL']
            ascii_bytes = tar.extractfile(row[1]).read()
            assert all(len(line.split(b'\t')) == 2 for line in ascii_bytes.splitlines())
            with fits.open(io.BytesIO(tar.extractfile(row[2]).read())) as hdus:
                assert len(hdus) == 1
                assert hdus[0].header['EXPTIME'] == 100.5
                assert hdus[0].header['CD1_1'] == hdus[0].header['CDELT1'] == 5.5
                assert hdus[0].header['WAT0_001'] == 'system=equispec'
                assert hdus[0].verify_checksum() == 1
                np.testing.assert_array_equal(hdus[0].data, fits.getdata(manifest.parent / row[2]))
            if visibility == 'public':
                for member in tar:
                    assert b'AT2026private' not in tar.extractfile(member).read()
        with fits.open(out / visibility / row[2]) as audit:
            assert 'VALID' in audit
    assert not list(out.glob('*.zip'))
    assert all(digest(manifest.parent / path) == old for path, old in before.items())


def test_tgz_related_role_columns_and_validation(reviewed):
    import tarfile
    from efospec.wiserep_tar import validate_tar
    manifest, rows = reviewed
    image = manifest.parent / 'target_2df.fits'
    fits.PrimaryHDU(np.ones((3, 4)), fits.Header({'BUNIT': 'erg / (s cm2 Angstrom)'})).writeto(image)
    rows[0]['related_files'] = [dict(path=image.name, role='2d', sha256=digest(image))]
    rewrite(manifest, rows)
    out = package(manifest, manifest.parent / 'tgz')
    archive = next(out.glob('*public.tgz'))
    assert validate_tar(archive)['files'] == 4
    with tarfile.open(archive) as tar:
        table = next(m for m in tar if m.name.endswith('.txt'))
        row = tar.extractfile(table).read().decode().splitlines()[2].split('\t')
        assert row[26:] == ['NULL', image.name]
        assert tar.extractfile(image.name).read() == image.read_bytes()
    # Native PypeIt spec2d is not an already calibrated primary image.
    fits.HDUList([fits.PrimaryHDU(), fits.ImageHDU(np.ones((3, 4)))]).writeto(image, overwrite=True)
    rows[0]['related_files'][0]['sha256'] = digest(image)
    rewrite(manifest, rows)
    with pytest.raises(ValueError, match='not native PypeIt'):
        package(manifest, manifest.parent / 'bad')


def test_tgz_validator_rejects_broken_file_reference(reviewed):
    import tarfile
    from efospec.wiserep_tar import validate_tar
    manifest, _ = reviewed
    out = package(manifest, manifest.parent / 'tgz')
    broken = manifest.parent / 'broken.tgz'
    with tarfile.open(next(out.glob('*public.tgz'))) as source, tarfile.open(broken, 'w:gz') as dest:
        for member in source:
            if not member.name.endswith('.asci'):
                dest.addfile(member, source.extractfile(member))
    with pytest.raises(ValueError, match='missing'):
        validate_tar(broken)


def test_tgz_failure_keeps_destination_absent(reviewed, monkeypatch):
    import efospec.wiserep as exporter
    manifest, _ = reviewed
    def fail(*args, **kwargs):
        raise ValueError('failed final tar validation')
    monkeypatch.setattr(exporter, 'write_tar', fail)
    with pytest.raises(ValueError, match='final tar validation'):
        package(manifest, manifest.parent / 'tgz')
    assert not (manifest.parent / 'tgz').exists()
    assert not list(manifest.parent.glob('.wiserep-*'))


@pytest.mark.parametrize('new_name', ['SN2026afqt', 'AT2025advo', 'CSS121015:004244+132827'])
def test_reviewed_identity_revises_delivery_only(reviewed, new_name):
    import tarfile
    from efospec.wiserep_tar import validate_tar
    manifest, rows = reviewed
    source = manifest.parent / rows[0]['product']
    rows[0].update(delivery_object=new_name, identity_evidence='Reviewed TNS/OB record; synthetic test')
    rewrite(manifest, rows[:1])
    out = package(manifest, manifest.parent / 'out')
    archive = next(out.glob('*.tgz'))
    assert validate_tar(archive, strict=True)['strict']
    with tarfile.open(archive) as tar:
        table = next(m for m in tar if m.name.endswith('.txt'))
        row = tar.extractfile(table).read().decode().splitlines()[2].split('\t')
        assert row[0] == new_name
        assert row[2].startswith('t' + new_name.replace(':', '_') + '_20261110_')
        with fits.open(io.BytesIO(tar.extractfile(row[2]).read())) as hdus:
            assert hdus[0].header['OBJECT'] == new_name
            assert hdus[0].header['ORIGOBJ'] == rows[0]['object']
            assert hdus[0].verify_checksum() == 1
            np.testing.assert_array_equal(hdus[0].data, fits.getdata(source))
        audit = json.loads((out/'public'/(Path(row[2]).stem+'-metadata.json')).read_text())
        assert audit['object'] == new_name and audit['source_object'] == rows[0]['object']
    assert digest(source) == rows[0]['sha256']


@pytest.mark.parametrize('changes', [
    {'delivery_object': 'SN2026afqt'},
    {'delivery_object': 'SN2026afqt', 'identity_evidence': 'TODO'},
    {'delivery_object': 'SN2026afqt', 'identity_evidence': 'TNS checked', 'iau_name': 'AT2026afqt'},
])
def test_identity_requires_evidence_and_consistency(reviewed, changes):
    manifest, rows = reviewed
    rows[0].update(changes)
    rewrite(manifest, rows)
    with pytest.raises(ValueError):
        package(manifest, manifest.parent/'out')
    assert not (manifest.parent/'out').exists()


@pytest.mark.parametrize('key,value', [('CRVAL1', 1.), ('CUNIT1', 'pixel'), ('FLUXCAL', 'NONE'), ('FILETYPE', 22106)])
def test_initialization_rejects_uncalibrated_products(reviewed, key, value):
    manifest, rows = reviewed
    source = manifest.parent/rows[0]['product']
    with fits.open(source, mode='update', checksum=True) as hdus:
        hdus[0].header[key] = value
    with pytest.raises(ValueError):
        init_manifest('2026-11-10', [source], manifest.parent/'review.json')
    assert not (manifest.parent/'review.json').exists()


def test_raw_filename_rejected_even_if_header_claims_calibration(reviewed):
    manifest, rows = reviewed
    source = manifest.parent/rows[0]['product']
    raw = source.with_name('EFOSC.2026-11-11T02:34:56.789.fits')
    raw.write_bytes(source.read_bytes())
    with pytest.raises(ValueError, match='never raw'):
        init_manifest('2026-11-10', [raw], manifest.parent/'review.json')


def test_strict_validation_catches_txt_only_name_fix(reviewed):
    import tarfile
    from efospec.wiserep_tar import validate_tar
    manifest, rows = reviewed
    out = package(manifest, manifest.parent/'out')
    broken = manifest.parent/'txt-only.tgz'
    with tarfile.open(next(out.glob('*public.tgz'))) as src, tarfile.open(broken, 'w:gz') as dst:
        for member in src:
            data = src.extractfile(member).read()
            if member.name.endswith('.txt'):
                data = data.replace(b'AT2026public\t', b'SN2026public\t')
            member.size = len(data)
            dst.addfile(member, io.BytesIO(data))
    assert validate_tar(broken)['valid']  # historical-format compatibility
    with pytest.raises(ValueError, match='identity mismatch'):
        validate_tar(broken, strict=True)


def test_identity_correction_updates_matching_2d_copy(reviewed):
    manifest, rows = reviewed
    source = manifest.parent/rows[0]['product']
    image = manifest.parent/'old_2df.fits'
    h = fits.getheader(source)
    fits.writeto(image, np.ones((4, 5)), h)
    before = digest(image)
    rows[0].update(delivery_object='AT2025advo', identity_evidence='OB typo checked',
                   related_files=[dict(path=image.name, role='2d', sha256=before)])
    rewrite(manifest, rows[:1])
    out = package(manifest, manifest.parent/'out')
    copied = next((out/'public').glob('*_2df.fits'))
    assert copied.name.startswith('tAT2025advo_')
    assert fits.getheader(copied)['OBJECT'] == 'AT2025advo'
    np.testing.assert_array_equal(fits.getdata(copied), fits.getdata(image))
    assert digest(image) == before


def test_identity_revision_preserves_full_processing_mjd_and_counter(reviewed):
    manifest, rows = reviewed
    source = manifest.parent/rows[0]['product']
    full = source.with_name(source.name.replace('_1_f.fits', '_61369_12_f.fits'))
    source.rename(full)
    rows[0].update(product=full.name, delivery_object='SN2026afqt', identity_evidence='TNS reviewed')
    rewrite(manifest, rows[:1])
    out = package(manifest, manifest.parent/'out')
    assert (out/'public'/'tSN2026afqt_20261110_Gr13_Free_slit1.0_61369_12_f.fits').is_file()


def test_identity_change_cannot_relabel_plot_contents(reviewed):
    manifest, rows = reviewed
    plot = manifest.parent/'old-name.png'
    plot.write_bytes(b'old visible identity')
    rows[0].update(delivery_object='SN2026afqt', identity_evidence='TNS reviewed',
                   related_files=[dict(path=plot.name, role='plot', sha256=digest(plot))])
    rewrite(manifest, rows[:1])
    with pytest.raises(ValueError, match='visible labels'):
        package(manifest, manifest.parent/'out')
    assert not (manifest.parent/'out').exists()


@pytest.mark.parametrize('utc,allowed', [
    ('2026-11-10T11:59:59.999', False), ('2026-11-10T12:00:00', True),
    ('2026-11-10T12:00:00.001', True), ('2026-11-11T11:59:59.999', True),
    ('2026-11-11T12:00:00', False), ('2026-11-11T12:00:00.001', False),
])
def test_same_night_boundaries_for_draft_build_and_report(reviewed, utc, allowed):
    from efospec.delivery_report import product_payload
    manifest, rows = reviewed
    row = rows[0]
    source = manifest.parent/row['product']
    with fits.open(source, mode='update') as hd:
        hd[0].header['DATE-OBS'] = utc
        hd[0].header['MJD-OBS'] = Time(utc).mjd
        for hdu in hd:
            hdu.add_checksum()
    row['sha256'] = digest(source)
    rewrite(manifest, [row])
    for function, args in [
        (init_manifest, ('2026-11-10', [source], manifest.parent/'draft.json')),
        (package, (manifest, manifest.parent/'archive')),
        (product_payload, (source, row, '2026-11-10')),
    ]:
        if allowed:
            function(*args)
        else:
            with pytest.raises(ValueError, match='outside'):
                function(*args)


@pytest.mark.parametrize('historical_standard', [False, True])
def test_flat_pessto_from_original_extraction(reviewed, historical_standard):
    from efospec.night_layout import resolve_night
    from efospec.night_records import collect
    from efospec.night_publish import publish
    from efospec.wiserep_2d import export_saved_2d
    from efospec.wiserep_tar import validate_tar

    manifest, rows = reviewed
    root, night = manifest.parent, '2026-11-10'
    worker = root/'runs/development'/('engine-'+night)
    revision = worker/'runs'/night/'efospec/nightly/revision-1'
    product, raw, image, response, run = native_source(reviewed, revision/'reduction')
    product.with_suffix('.asci').write_text('science')
    pointer = dict(night=night, revision=revision.name)
    (revision.parent/'current.json').write_text(json.dumps(pointer))
    (revision/'night.json').write_text(json.dumps(pointer))
    log = revision/'observing-log.json'
    frame = dict(path=str(raw), sha256=digest(raw), role='science')
    log.write_text(json.dumps(dict(frames=[frame])))
    # A later scoped run retained this exposure from revision-1. Its own
    # run.json must never be used as the extraction origin.
    current = revision.parent/'revision-2'
    (current/'reduction').mkdir(parents=True)
    (current/'reduction/run.json').write_text('{"results":[]}')
    (current/'night.json').write_text(json.dumps(dict(night=night)))
    (revision.parent/'current.json').write_text(json.dumps(dict(night=night, revision=current.name)))
    log = current/'observing-log.json'
    log.write_text(json.dumps(dict(frames=[frame])))
    (current/'report-products.json').write_text(json.dumps(dict(
        parent_sha256=digest(current/'reduction/run.json'), groups=[dict(
            folder='nightly/revision-1/reduction', manifest_sha256=digest(run),
            results=[str(raw)], product_sha256={str(p):digest(p) for p in (product, product.with_suffix('.asci'))})])))
    record, files = collect(current, 'generation-1')
    record.update(worker=str(worker), generated_utc='2026-11-12T00:00:00+00:00')
    if historical_standard:
        # Simulate the old collector that listed standards as deliverable.
        record['artifacts']['extraction/'+raw.name].pop('role')
        frame['role'] = 'standard_candidate'
        log.write_text(json.dumps(dict(frames=[frame])))
        record['files']['QC/metadata/observing-log.json'] = digest(log)
        record['artifacts']['metadata']['files']['QC/metadata/observing-log.json'] = digest(log)
    layout = resolve_night(root, night)
    publish(layout, record, files, b'fixture')
    flat = layout.date_root/'extraction'/product.name
    stage = root/'runs/publication'/night
    draft, attached, output = stage/'review.json', stage/'review_2df.fits', stage/'delivery'
    original = {p:digest(p) for p in (product, flat, raw, image, response, run)}
    if historical_standard:
        row = dict(rows[0], product=str(flat), sha256=digest(flat), science_selection='generation-1')
        rewrite(manifest, [row])
        for fn, args in [(init_manifest, (night, [flat], draft)), (package, (manifest, output)),
                         (export_saved_2d, (flat, attached))]:
            with pytest.raises(ValueError, match='science'):
                fn(*args)
        assert not any(p.exists() for p in [draft, attached, output])
        return
    invalid = layout.date_root/'efospec'
    for fn, args in [(init_manifest, (night, [flat], invalid/'draft.json')),
                     (package, (manifest, invalid/'package')),
                     (export_saved_2d, (flat, invalid/'attachment.fits'))]:
        with pytest.raises(ValueError, match='runs/publication'):
            fn(*args)
    assert not any(p.name != 'index.html' for p in invalid.glob('*'))
    main(['init', night, str(flat), '--profile', 'pessto', '--run-mjd', '61383', '--output', str(draft)])
    main(['make-2d', str(flat), str(attached)])
    provenance = json.loads(attached.with_suffix('.json').read_text())
    assert provenance['sources'][str(run)] == original[run]
    review = json.loads(draft.read_text())
    row = review['spectra'][0]
    assert row['raw_sha256'] == original[raw] and row['science_selection'] == 'generation-1'
    row.update({key: rows[0][key] for key in ('reviewer', 'review_notes', 'reduction_date',
        'visibility', 'identity_reviewed', 'wavelength_reviewed', 'flux_reviewed', 'release_authorized')})
    row['related_files'] = [provenance['related_file']]
    draft.write_text(json.dumps(review))
    main(['build', str(draft), str(output)])
    archive, = output.glob('*.tgz')
    assert validate_tar(archive, strict=True)['spectra'] == 1
    assert all(digest(p) == expected for p, expected in original.items())
    run.write_text(run.read_text()+' ')
    with pytest.raises(ValueError, match='hash mismatch'):
        export_saved_2d(flat, stage/'changed.fits')
    assert not (stage/'changed.fits').exists()
