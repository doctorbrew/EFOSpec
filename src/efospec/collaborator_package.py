"""Package explicitly prepared science and context files without reducing them.

Unlike WISeREP ingestion, this permits provisional spectra and retains all saved
bands and flags. Checks establish file consistency, not scientific validation.
"""
from datetime import date, datetime, timedelta, timezone
import io
import json
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED

from astropy import units as u
from astropy.io import fits
import numpy as np

from .spectrum_download import digest, safe_name, sharing_name


def _spectrum(product, payloads, target, night):
    """Check identity, units, ASCII and coverage flags against the saved FITS."""
    ascii_name = product.with_suffix('.asci').name
    quality_name = product.with_suffix('.quality.asci').name
    if ascii_name not in payloads:
        raise ValueError('Missing paired ASCII spectrum: '+ascii_name)
    with fits.open(io.BytesIO(payloads[product.name]), memmap=False) as hdus:
        hdus.verify('exception')
        if any(h.verify_checksum() == 0 or h.verify_datasum() == 0 for h in hdus):
            raise ValueError('Invalid FITS checksum: '+product.name)
        h, data = hdus[0].header, hdus[0].data
        if h.get('OBJECT') != target:
            raise ValueError('FITS OBJECT differs from selected target: '+product.name)
        observed = datetime.fromisoformat(h['DATE-OBS'].replace('Z', '+00:00'))
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=timezone.utc)
        start = datetime.combine(night, datetime.min.time(), timezone.utc) + timedelta(hours=12)
        if not start <= observed < start + timedelta(days=1):
            raise ValueError('FITS exposure is outside the selected observing night')
        if not u.Unit(h.get('BUNIT', '')).is_equivalent(u.erg/u.s/u.cm**2/u.AA):
            raise ValueError('Expected flux density, not count-level data')
        if data is None or data.ndim != 3 or data.shape[:2] != (4, 1):
            raise ValueError('Expected EFOSpec four-band flux spectrum')
        step = h.get('CD1_1', h.get('CDELT1'))
        if step is None or not np.isfinite(step) or step <= 0:
            raise ValueError('Invalid wavelength grid')
        wave = h['CRVAL1'] + (np.arange(data.shape[-1])+1-h.get('CRPIX1', 1))*step
        ascii_text = payloads[ascii_name].decode('utf-8')
        ascii_data = np.loadtxt(io.StringIO(ascii_text), ndmin=2)
        expected = np.column_stack((wave, data[0, 0]))
        if (ascii_data.shape != expected.shape or
                not np.allclose(ascii_data, expected, rtol=1e-7, atol=0, equal_nan=True)):
            raise ValueError('ASCII does not match the saved FITS: '+ascii_name)
        declared_flags = re.findall(r'pixel flags:\s*(\S+)', ascii_text)
        if declared_flags and set(declared_flags) != {quality_name}:
            raise ValueError('Unexpected ASCII quality-sidecar reference')
        has_flags = 'CALIBRATION_FLAGS' in hdus
        if (has_flags or declared_flags) and quality_name not in payloads:
            raise ValueError('Missing coverage quality sidecar: '+quality_name)
        if quality_name in payloads:
            q = np.loadtxt(io.BytesIO(payloads[quality_name]), ndmin=2)
            if not has_flags or q.shape != (len(wave), 5):
                raise ValueError('Quality sidecar has no matching FITS flags')
            flags = np.asarray(hdus['CALIBRATION_FLAGS'].data)
            if (not np.allclose(q[:, 0], wave, rtol=1e-7, atol=0) or
                    flags.shape != (4, len(wave)) or not np.array_equal(q[:, 1:].T, flags)):
                raise ValueError('Quality sidecar differs from FITS flags')
        return dict(product=product.name, object=target, date_obs=h['DATE-OBS'],
                    status=h.get('EPSTATUS', 'not recorded'),
                    flux_validated=h.get('FLXVALID'), wavelength_validated=h.get('WAVEVAL'))


def package_spectrum(directory, *, night, target, project_root='.', output=None):
    """Export one prepared target folder; diagnostic association is caller-reviewed.

    Only immediate files in the root, _extraction and _hostemission are considered.
    Unrecognized files are excluded and listed in the external verification record.
    Neither originals nor an existing ZIP/verification record can be overwritten.
    """
    safe_name(target)
    day = date.fromisoformat(night)
    if day.isoformat() != night:
        raise ValueError('Use YYYY-MM-DD for the observing night')
    source = Path(directory).resolve(strict=True)
    if not source.is_dir():
        raise ValueError('Expected a prepared sharing directory')
    sources, payloads, ignored = {}, {}, []
    for folder in ('', '_extraction/', '_hostemission/'):
        for path in sorted((source/folder).glob('*')):
            if not path.is_file():
                continue
            name = path.name
            if not folder:
                allowed = (name.endswith(('_f.fits', '_f.asci', '_f.quality.asci')) or
                           (name.startswith('FitSpectrum_') and name.endswith('.jpg')))
            elif folder == '_extraction/':
                allowed = ((name.startswith(('FitTrace_', 'FitSpatialProfile_', 'FitSpectrumTrace_'))
                            and name.endswith('.jpg')) or
                           (name.startswith('spec2d_') and name.endswith('.fits')))
            else:
                allowed = name.startswith('FitQC_') and name.endswith('.jpg')
            if not allowed:
                ignored.append(str(path.relative_to(source)))
                continue
            if not path.resolve().is_relative_to(source):
                raise ValueError('Sharing input symlink leaves the prepared directory')
            member = sharing_name(name, folder)
            data = path.read_bytes()
            if member in payloads:
                raise ValueError('Conflicting sharing filenames: '+member)
            sources[member], payloads[member] = path, data
    products = [p for n, p in sources.items() if '/' not in n and n.endswith('_f.fits')]
    if not products:
        raise ValueError('No reduced _f.fits spectra in the prepared directory')
    paired_names = {p.with_suffix(suffix).name for p in products for suffix in ('.asci', '.quality.asci')}
    if any(n.endswith('.asci') and n not in paired_names for n in payloads):
        raise ValueError('Unpaired ASCII spectrum in prepared directory')
    spectra = [_spectrum(p, payloads, target, day) for p in products]
    provisional = any(s['status'] == 'PROVISIONAL' for s in spectra)
    root = Path(project_root).resolve()/'runs/publication'/night
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S.%fZ')
    filename = target+'-'+night+('-PROVISIONAL' if provisional else '')+'-'+stamp+'.zip'
    archive = Path(output).resolve() if output is not None else root/filename
    if not archive.is_relative_to(root.resolve()) or archive.suffix != '.zip':
        raise ValueError('Sharing ZIP must be inside runs/publication/'+night)
    audit = archive.with_suffix('.verification.json')
    if archive.exists() or audit.exists():
        raise FileExistsError('Sharing ZIP or verification record already exists')
    archive.parent.mkdir(parents=True, exist_ok=True)
    created = []
    try:
        # Exclusive creation also protects against a concurrent packager.
        with archive.open('xb') as stream:
            created.append(archive)
            with ZipFile(stream, 'w', compression=ZIP_DEFLATED) as zipped:
                for name, data in payloads.items():
                    zipped.writestr(name, data)
        with ZipFile(archive) as zipped:
            if zipped.testzip() is not None or set(zipped.namelist()) != set(payloads):
                raise ValueError('Sharing ZIP integrity check failed')
            for name, data in payloads.items():
                if zipped.read(name) != data or sources[name].read_bytes() != data:
                    raise ValueError('Sharing input or ZIP member changed: '+name)
        record = dict(status='passed', night=night, target=target, archive=str(archive),
            archive_sha256=digest(archive.read_bytes()), source=str(source), spectra=spectra,
            scientific_validation='not performed; saved scientific status unchanged',
            diagnostic_association='caller-selected prepared context; not independently validated by packaging',
            files={name: dict(source=str(sources[name]), sha256=digest(data)) for name, data in payloads.items()},
            excluded=ignored)
        with audit.open('x') as stream:
            created.append(audit)
            json.dump(record, stream, indent=2)
            stream.write('\n')
    except Exception:
        for path in created:
            path.unlink()
        raise
    return dict(archive=str(archive), verification=str(audit), files=len(payloads),
                provisional=provisional, excluded=ignored)


def add_arguments(parser):
    parser.add_argument('directory', help='Prepared single-target sharing folder')
    parser.add_argument('--night', required=True, help='Observing night YYYY-MM-DD')
    parser.add_argument('--target', required=True, help='Exact FITS OBJECT')
    parser.add_argument('--project-root', default='.')
    parser.add_argument('--output', help='New ZIP inside runs/publication/DATE; default: timestamped name')


def execute(args):
    print(json.dumps(package_spectrum(args.directory, night=args.night, target=args.target,
        project_root=args.project_root, output=args.output), indent=2))
    return 0
