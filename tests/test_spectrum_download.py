import base64
import io
import json
from pathlib import Path
import shutil
import subprocess
import zipfile

from astropy.io import fits
import numpy as np
import pytest
from efospec.epoch_report import EpochPage
from efospec.spectrum_download import collect_downloads, digest, render_spectrum_download, safe_name


def link(name, data):
    return f'<a download="{name}" href="data:application/octet-stream;base64,{base64.b64encode(data).decode()}">file</a>'


@pytest.fixture
def saved(tmp_path):
    revision = tmp_path/'nightly/r1'
    folder = revision/'reduction'
    (folder/'products').mkdir(parents=True)
    frames = [dict(role='science', metadata={'OBJECT': n}) for n in ('AT2026a','SN2026b')]
    (revision/'observing-log.json').write_text(json.dumps(dict(frames=frames)))
    page = EpochPage(tmp_path); page.night = '2026-12-03'
    cards = ''; results = []
    for i, name in enumerate(('AT2026a','SN2026b')):
        product = folder/'products'/f'{name}.fits'; product.write_bytes(b'fits'+bytes([i]))
        native = folder/f'{name}-2d.fits'; native.write_bytes(b'2d'+bytes([i]))
        results.append(dict(object=name, product=str(product), native_spec2d=str(native),
                            native_spec2d_sha256=digest(native.read_bytes())))
        cards += f'<article id="spectrum-{i}"><h3>{name} · Gr11</h3><p>Target identity unverified</p>'
        for fn, data in [(product.name,product.read_bytes()), (name+'.asci',b'1 nan'),
                         ('FitSpectrum_'+name+'.jpg',b'jpg'), ('FitTrace_'+name+'.jpg',b'trace'),
                         ('record.json',b'{}'), ('plot.pdf',b'pdf')]: cards += link(fn,data)
        cards += '</article>'
        cards += f'<article><h3>{name} / Redshift evidence</h3>'+link('FitQC_'+name+'.jpg',b'host')+'</article>'
    return page, revision, [(folder,dict(results=results))], cards


def test_exact_layout_and_no_extras(saved):
    config = collect_downloads(*saved)
    assert len(config['targets']) == 2
    for target in config['targets']:
        names = {f['name'] for f in target['files']}
        assert len(names) == 6
        assert {n.split('/')[0] for n in names if '/' in n} == {'_extraction','_hostemission'}
        assert all(Path(n).suffix in {'.fits','.asci','.jpg'} for n in names)
        assert target['warnings'] == ['Target identity unverified']
    html = render_spectrum_download(*saved)
    assert 'Download selected ZIP' in html


def test_do_not_export_old_result_absent_from_display(saved):
    page, revision, groups, _ = saved
    assert collect_downloads(page, revision, groups, '<p>Latest attempt failed</p>')['targets'] == []


def test_changed_2d_rejected(saved):
    Path(saved[2][0][1]['results'][0]['native_spec2d']).write_bytes(b'changed')
    with pytest.raises(ValueError, match='checksum changed'): collect_downloads(*saved)


@pytest.mark.parametrize('bad_sidecar', [None, 'wavelength', 'flags'])
def test_acquisition_name_and_coverage_flags(saved, bad_sidecar):
    page, revision, groups, cards = saved
    result = groups[0][1]['results'][0]
    product = Path(result['product'])
    old = link(product.name, product.read_bytes())
    h = fits.Header(dict(CRVAL1=4000., CDELT1=4.))
    fits.HDUList([fits.PrimaryHDU(np.ones((4, 1, 1)), h),
        fits.ImageHDU(np.full((4, 1), 4), name='CALIBRATION_FLAGS')]).writeto(product, overwrite=True)
    cards = cards.replace(old, link(product.name, product.read_bytes()))
    quality = product.with_suffix('.quality.asci')
    quality.write_bytes(b'# flags\n4000 4 4 4 4\n')
    result['calibration_coverage'] = {'quality_ascii': str(quality)}
    if bad_sidecar:
        quality.write_text('4001 4 4 4 4' if bad_sidecar == 'wavelength' else '4000 4 4 4 8')
        with pytest.raises(ValueError, match='Quality sidecar differs'):
            collect_downloads(page, revision, groups, cards)
        return
    cards += ('<article><h3>AT2026a / Acquisition catalogues</h3>' +
              link('FitQC_AT2026a_catalogues.jpg', b'acquisition') + '</article>')
    target = collect_downloads(page, revision, groups, cards)['targets'][0]
    files = {f['name']: base64.b64decode(f['data']) for f in target['files']}
    assert files['_hostemission/FitQC_AT2026a_acquisition.jpg'] == b'acquisition'
    assert not any('_catalogues.' in n for n in files)
    assert files[quality.name] == quality.read_bytes()


def test_missing_declared_coverage_flags_rejected(saved):
    result = saved[2][0][1]['results'][0]
    result['calibration_coverage'] = {'quality_ascii': str(Path(result['product']).with_suffix('.quality.asci'))}
    with pytest.raises(OSError):
        collect_downloads(*saved)


def test_near_trace_and_comparison_plots_are_included(saved):
    page, revision, groups, cards = saved
    for title in ('Emission close to the SN trace', 'Trace and nearby-region comparison'):
        cards += '<article><h3>AT2026a / '+title+'</h3>'+link(title+'.jpg',title.encode())+'</article>'
    target = collect_downloads(page, revision, groups, cards)['targets'][0]
    assert target['host_plot_count'] == 3
    assert any(f['name'].endswith('Emission close to the SN trace.jpg') for f in target['files'])


@pytest.fixture
def archived_host(saved):
    page, revision, groups, cards = saved
    folder, run = groups[0]
    row = run['results'][0]
    # A previous reduction of the same raw exposure, with bound line-fit figures.
    raw = page.root/'science.fits'; raw.write_bytes(b'raw')
    row.update(raw=str(raw), raw_sha256=digest(b'raw'), images_sha256=digest(b'new images'))
    (folder/'run.json').write_text(json.dumps(run))
    evidence = page.root/'QC/host-evidence'; evidence.mkdir(parents=True)
    record = dict(object=row['object'], raw=str(raw), raw_sha256=digest(b'raw'),
                  spectral={'status':'no_reliable_line_system'}, figures={})
    for key in ('product', 'images', 'diagnostic_arrays'):
        p = evidence/key; p.write_bytes(key.encode())
        record[key] = str(p); record[key+'_sha256'] = digest(p.read_bytes())
    query = evidence/'ned.json'; query.write_text('{}')
    record['ned'] = dict(query_file=str(query),query_sha256=digest(query.read_bytes()))
    figure = evidence/'FitQC_AT2026a_redshift.jpg'; figure.write_bytes(b'2d and fits')
    record['figures'][str(figure)] = digest(figure.read_bytes())
    path = evidence/'record.json'; path.write_text(json.dumps(record))
    manifest = evidence/'redshifts.json'
    manifest.write_text(json.dumps(dict(night=page.night,status='complete',
        parent_run_sha256={str(folder/'run.json'):digest((folder/'run.json').read_bytes())},
        results=[dict(raw=str(raw),path=str(path),sha256=digest(path.read_bytes()))])))
    (page.root/'QC/redshift-current.json').write_text(json.dumps(dict(night=page.night,
        path=str(manifest.relative_to(page.root)),sha256=digest(manifest.read_bytes()))))
    return saved, figure


def test_previous_host_figures_labelled_and_byte_exact(archived_host):
    saved, figure = archived_host
    target = collect_downloads(*saved)['targets'][0]
    exported = next(f for f in target['files'] if 'previous-reduction_' in f['name'])
    assert base64.b64decode(exported['data']) == figure.read_bytes()
    assert 'not refitted' in ' '.join(target['host_warnings'])
    assert 'no reliable line system' in ' '.join(target['host_warnings'])


def test_changed_host_figure_withheld(archived_host):
    saved, figure = archived_host
    figure.write_bytes(b'changed')
    target = collect_downloads(*saved)['targets'][0]
    assert not any('previous-reduction_' in f['name'] for f in target['files'])
    assert any('redshift figure changed' in w for w in saved[0].warnings)


@pytest.mark.parametrize('name', ['../bad', 'bad\\name', '.', 'a\x00b'])
def test_unsafe_names(name):
    with pytest.raises(ValueError): safe_name(name)


@pytest.mark.parametrize('selection', [[0], [0,1]])
@pytest.mark.parametrize('include_host', [True, False])
def test_browser_zip_readable_and_byte_exact(saved, tmp_path, selection, include_host):
    node = shutil.which('node')
    if not node: pytest.skip('Node unavailable')
    config = collect_downloads(*saved)
    payload = tmp_path/'config.json'; payload.write_text(json.dumps(config))
    script = Path(__file__).parents[1]/'src/efospec/web/spectrum_download.js'
    harness = tmp_path/'run.cjs'
    harness.write_text("const fs=require('fs');eval(fs.readFileSync(process.argv[2],'utf8'));"
                       "const c=JSON.parse(fs.readFileSync(process.argv[3],'utf8'));"
                       "const r=EFOSpecSpectrumDownload.build(c,JSON.parse(process.argv[4]),new Date(),{includeHost:JSON.parse(process.argv[6])});"
                       "r.blob.arrayBuffer().then(b=>{fs.writeFileSync(process.argv[5],Buffer.from(b));console.log(r.name)});")
    out = tmp_path/'result.zip'
    run = subprocess.run([node,str(harness),str(script),str(payload),json.dumps(selection),str(out),json.dumps(include_host)],
                         capture_output=True,text=True,check=True)
    assert 'collaborator' not in run.stdout
    expected = {(t['name']+'/' if len(selection)>1 else '')+f['name']:base64.b64decode(f['data'])
                for i in selection for t in [config['targets'][i]] for f in t['files']
                if include_host or not f['name'].startswith('_hostemission/')}
    with zipfile.ZipFile(out) as z:
        assert z.testzip() is None
        assert set(z.namelist()) == set(expected)
        for name,data in expected.items(): assert z.read(name) == data
