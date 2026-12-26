"""Offline ZIP downloads of the science products actually displayed in a report."""
import base64
import hashlib
from html import escape
from html.parser import HTMLParser
from io import BytesIO
import json
from pathlib import Path
import re


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Articles(HTMLParser):
    def __init__(self):
        super().__init__()
        self.current = None
        self.articles = []
        self.heading = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'article':
            self.current = dict(title='', text=[], files=[], id=attrs.get('id', ''))
        if self.current is not None:
            if tag == 'h3':
                self.heading = True
            if tag == 'a' and attrs.get('download'):
                self.current['files'].append((attrs['download'], attrs.get('href', '')))

    def handle_data(self, data):
        if self.current is not None:
            self.current['text'].append(data)
            if self.heading:
                self.current['title'] += data

    def handle_endtag(self, tag):
        if tag == 'h3':
            self.heading = False
        if tag == 'article' and self.current is not None:
            self.articles.append(self.current)
            self.current = None


def safe_name(name):
    if not name or name in {'.', '..'} or re.search(r'[/\\\x00-\x1f]', name):
        raise ValueError('Unsafe download filename')
    return name


def sharing_name(filename, folder=''):
    """The common collaborator layout; rename only the exported acquisition JPG."""
    safe_name(filename)
    if folder not in ('', '_extraction/', '_hostemission/'):
        raise ValueError('Unknown sharing folder')
    if folder == '_hostemission/' and filename.endswith('_catalogues.jpg'):
        filename = filename.removesuffix('_catalogues.jpg') + '_acquisition.jpg'
    return folder + filename


def check_quality_sidecar(product, quality):
    """Match the exact sidecar bytes to all four flag bands and the FITS grid."""
    from astropy.io import fits
    import numpy as np

    with fits.open(product, memmap=False) as hdus:
        h = hdus[0].header
        n = h['NAXIS1']
        step = h.get('CD1_1', h.get('CDELT1'))
        if step is None or not np.isfinite(step) or step <= 0:
            raise ValueError('Invalid wavelength grid')
        wave = h['CRVAL1'] + (np.arange(n)+1-h.get('CRPIX1', 1))*step
        q = np.loadtxt(BytesIO(quality), ndmin=2)
        if 'CALIBRATION_FLAGS' not in hdus or q.shape != (n, 5):
            raise ValueError('Quality sidecar has no matching FITS flags')
        flags = hdus['CALIBRATION_FLAGS'].data
        if (not np.allclose(q[:, 0], wave, rtol=1e-7, atol=0) or
                flags.shape != (4, n) or not np.array_equal(q[:, 1:].T, flags)):
            raise ValueError('Quality sidecar differs from FITS flags')


def collect_downloads(page, revision, groups, sections):
    """Use displayed downloads, never rediscover an older successful reduction."""
    frames = page.read(revision/'observing-log.json').get('frames', [])
    names = sorted({f.get('metadata', {}).get('OBJECT', '') for f in frames if f.get('role') == 'science'})
    parser = Articles()
    parser.feed(sections)
    from .host_download_evidence import saved_host_figures
    host_evidence = saved_host_figures(page, revision, groups)
    results = []
    for name in filter(None, names):
        safe_name(name)
        files = {}
        warnings = []
        spectra = 0
        def add(filename, data):
            if filename in files and files[filename] != data:
                raise ValueError('Conflicting filenames: '+filename)
            files[filename] = data
        def read(path):
            path = Path(path).resolve()
            path.relative_to(page.root)
            return path.read_bytes()
        cards = [a for a in parser.articles if
                 a['title'].startswith(name+' ·') or a['title'].startswith(name+' /')]
        for index, card in enumerate(cards):
            science = 'spectrum' in card['id'] and 'counts' not in card['id']
            if not science and not any(word in card['title'].lower() for word in
                                      ('redshift', 'host', 'acquisition', 'catalogue',
                                       'emission close to', 'trace and nearby-region')):
                continue
            assets = []
            for filename, href in card['files']:
                safe_name(filename)
                if Path(filename).suffix.lower() not in {'.fits', '.asci', '.jpg'}:
                    continue
                if not science and not filename.endswith('.jpg'):
                    continue
                if not href.startswith('data:') or ';base64,' not in href:
                    continue
                assets.append((filename, base64.b64decode(href.split(';base64,', 1)[1], validate=True)))
            if science and not any(n.endswith('.fits') for n, _ in assets):
                continue
            if science:
                spectra += 1
                warnings.extend(t for t in card['text'] if any(w in t.lower() for w in
                    ('warning', 'unverified', 'provisional', 'unvalidated', 'pending')))
            # Keep each exposure's original filenames, including identical figure names.
            # Prefix collisions deterministically instead of overwriting another exposure.
            for filename, data in assets:
                folder = '' if science and (filename.endswith(('.fits', '.asci')) or
                                              filename.startswith('FitSpectrum_')) else (
                    '_extraction/' if science else '_hostemission/')
                dest = sharing_name(filename, folder)
                if dest in files and files[dest] != data:
                    dest = sharing_name(f'{index+1}_'+filename, folder)
                add(dest, data)
            if not science:
                continue
            spectra_by_hash = {digest(data): data for n, data in assets if n.endswith('.fits')}
            # Attach 2D data only from the same saved result as the displayed FITS.
            matched = False
            for folder, run in groups:
                for result in run.get('results', []):
                    if result.get('object') != name:
                        continue
                    product = Path(folder)/'products'/Path(result.get('product', '')).name
                    if not product.is_file():
                        continue
                    displayed = spectra_by_hash.get(digest(read(product)))
                    if displayed is None:
                        continue
                    matched = True
                    quality = result.get('calibration_coverage', {}).get('quality_ascii')
                    if quality:
                        quality = Path(quality)
                        if not quality.is_absolute():
                            quality = Path(folder)/quality
                        if quality.name != product.with_suffix('.quality.asci').name:
                            raise ValueError('Unexpected quality-sidecar name')
                        data = read(quality)
                        check_quality_sidecar(BytesIO(displayed), data)
                        add(safe_name(quality.name), data)
                    native = result.get('native_spec2d')
                    expected = result.get('native_spec2d_sha256')
                    if native and expected:
                        data = read(native)
                        if digest(data) != expected:
                            raise ValueError('Saved 2D spectrum checksum changed: '+Path(native).name)
                        add('_extraction/'+safe_name(Path(native).name), data)
                    else:
                        warnings.append('No checksum-verified 2D FITS is available for this exposure.')
                    break
                if matched:
                    break
            if not matched:
                warnings.append('No matching saved reduction for an additional 2D FITS attachment.')
        host_warnings = []
        host_hashes = {digest(b) for n, b in files.items() if n.startswith('_hostemission/')}
        if spectra:
            for evidence in host_evidence:
                if evidence['object'] != name:
                    continue
                added = False
                for path in evidence['paths']:
                    data = read(path)
                    if digest(data) in host_hashes:
                        continue
                    prefix = 'previous-reduction_' if evidence['earlier'] else ''
                    filename = prefix+Path(evidence['raw']).stem+'_'+path.name
                    add(sharing_name(filename, '_hostemission/'), data)
                    host_hashes.add(digest(data)); added = True
                if added:
                    message = Path(evidence['raw']).name+': saved host analysis — '+evidence['status']+'.'
                    if evidence['earlier']:
                        message += (' Earlier-reduction diagnostics, not refitted to the downloaded spectrum; '
                                    'filenames begin with previous-reduction_.')
                    host_warnings.append(message)
        if spectra:
            results.append(dict(name=name, spectra=spectra, warnings=list(dict.fromkeys(warnings)),
                host_warnings=host_warnings, host_plot_count=sum(n.startswith('_hostemission/') for n in files), files=[
                dict(name=n, data=base64.b64encode(b).decode('ascii'), sha256=digest(b))
                for n, b in files.items()]))
    return dict(night=page.night, targets=results)


def render_spectrum_download(page, revision, groups, sections):
    payload = collect_downloads(page, revision, groups, sections)
    rows = []
    for i, target in enumerate(payload['targets']):
        count = target['spectra']
        label = 'spectrum' if count == 1 else 'spectra'
        rows.append(f'<label class="spectrum-download-choice"><input class="spectrum-download-target" type="checkbox" value="{i}"> '
                    f'{escape(target["name"])} · {count} {label}</label>')
        if target['warnings']:
            rows.append('<details class="qc-unvalidated"><summary>Calibration and identity warnings</summary><ul>'
                        + ''.join('<li>'+escape(w)+'</li>' for w in target['warnings']) + '</ul></details>')
        rows.append('<span class="spectrum-host-note caption">Host and acquisition plots · '
                    +str(target['host_plot_count'])+'</span>')
        if target['host_warnings']:
            rows.append('<p class="spectrum-host-note qc-status-bad">'+escape(' '.join(target['host_warnings']))+'</p>')
    config = json.dumps(payload).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    script = (Path(__file__).parent/'web/spectrum_download.js').read_text()
    return ('<div id="spectrum-download">'
            '<p><label><input id="spectrum-download-host" type="checkbox" checked> '
            'Include host-emission and redshift plots</label></p>'
            '<ul class="caption"><li>FITS, ASCII and JPG files grouped by target.</li>'
            '<li>Optional host plots include acquisition images and labelled earlier checks.</li></ul>'
            '<div style="display:grid;gap:8px">'+(''.join(rows) or '<p>No saved science spectra available.</p>')+
            '</div><p><button type="button" id="spectrum-download-build">Download selected ZIP</button></p>'
            '<p id="spectrum-download-status" role="status" aria-live="polite">No targets selected.</p>'
            '<noscript>JavaScript is required to build the ZIP.</noscript></div>'
            '<script type="application/json" id="spectrum-download-payload">'+config+'</script>'
            '<script>'+script+'</script>')
