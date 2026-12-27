"""A copied epoch page keeps its evidence and navigation without sibling files."""
import base64
from html.parser import HTMLParser
import json
from pathlib import Path

import pytest
from PIL import Image

from efospec.epoch_report import build_epoch_page
from efospec.inventory import sha256


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


@pytest.fixture
def epoch_page(tmp_path):
    root = tmp_path/'runs/2026-10-28/efospec'
    revision = root/'nightly/revision-1'
    run = revision/'reduction'
    save(root/'nightly/current.json', {'night':'2026-10-28', 'revision':'revision-1'})
    save(revision/'night.json', {'night':'2026-10-28', 'status':'partial', 'stages':{'reduce':{'status':'partial'}}})
    frame = {'path':'/raw/science.fits', 'role':'science', 'metadata':{'OBJECT':'SN <test>', 'DATE-OBS':'2026-10-29T02:00:00', 'EXPTIME':60},
             'setup':{'grism':'Gr13', 'filter':'Free', 'slit':'slit1.0'}}
    save(revision/'observing-log.json', {'frames':[frame]})
    product = run/'products/spectrum.fits';product.parent.mkdir(parents=True);product.write_bytes(b'saved spectrum\x00\x01')
    plots = run/'style-preview';plots.mkdir()
    images = []
    for prefix in ['FitSpectrum_', 'FitTrace_', 'FitSpatialProfile_']:
        image = plots/(prefix+'target.jpg');Image.new('RGB', (32, 24), '#244d3d').save(image);images.append(str(image))
    save(plots/'FitSpectrum_target.json', {'outputs':images, 'input_sha256':{str(product):sha256(product)}})
    save(run/'run.json', {'results':[{'raw':frame['path'], 'object':'SN <test>', 'product':str(product), 'grism':'Gr13'}],
        'errors':[{'path':'/raw/ambiguous.fits', 'object':'Ambiguous', 'code':'source_selection_required'}], 'skipped':[]})
    save(root/'archive/initial-reduction/run.json', {'results':[], 'errors':[{}], 'skipped':[{}]})
    return tmp_path, root, product


def test_spectrum_display_revision_keeps_trace_and_profile(epoch_page,monkeypatch):
    from efospec.epoch_report import EpochPage
    _,root,product=epoch_page
    run=root/'nightly/revision-1/reduction'
    figure=root/'QC/new-spectrum.jpg';figure.parent.mkdir()
    Image.new('RGB',(32,24),'white').save(figure)
    pointer=dict(night='2026-10-28',spectrum={str(product.resolve()):dict(
        parent_sha256=sha256(product),figures={str(figure):sha256(figure)})})
    save(root/'QC/report-display-current.json',pointer)
    seen=[]
    def capture(self,path,*args,**kwargs):
        seen.append(path)
        return ''
    monkeypatch.setattr(EpochPage,'figure',capture)
    manifest=json.loads((run/'run.json').read_text())
    manifest['errors']=[]
    EpochPage(root).spectra(run,manifest)
    assert seen==[figure,run/'style-preview/FitTrace_target.jpg',run/'style-preview/FitSpatialProfile_target.jpg']
    pointer['spectrum'][str(product.resolve())]['parent_sha256']='stale'
    save(root/'QC/report-display-current.json',pointer);seen.clear()
    EpochPage(root).spectra(run,manifest)
    assert seen[0]==run/'style-preview/FitSpectrum_target.jpg'


def test_pending_response_counts_show_actual_stage_and_direct_anchor(epoch_page):
    from efospec.epoch_report import EpochPage
    project, root, product=epoch_page
    revision=root/'nightly/revision-1'; run=revision/'reduction'
    ascii_path=product.with_suffix('.asci');ascii_path.write_text('saved counts')
    record=dict(raw='/raw/science.fits',object='SN <test>',setup=dict(grism='Gr13',filter='GG495',slit='slit1.0'),
        product=str(product),ascii=str(ascii_path),product_sha256={str(product):sha256(product)},
        delivery_status='Counts extracted; flux calibration pending',
        pending_checks=['response selection: no matching physical reference'])
    manifest=dict(results=[],errors=[],skipped=[],review_counts=[record])
    page=EpochPage(root)
    html=page.spectra(run,manifest)+page.observations(revision,manifest)
    assert 'Counts extracted; flux calibration pending' in html
    assert 'no matching physical reference' in html and 'GG495' in html
    from efospec.nightly_collage import selected_panels
    assert 'no matching physical reference' in selected_panels([((0,), html)])[0]['warnings']
    assert 'Wavelength validation failed' not in html
    assert 'id="spectrum-counts-0"' in html and 'href="#spectrum-counts-0"' in html
    assert 'efospec://review?' in html and 'Open in EFOSpec GUI' in html

    # A retained count product may have a response but fail the earlier sky gate.
    manifest['errors']=[dict(path=record['raw'],object=record['object'],setup=record['setup'],
        code='wavelength_validation_failed',stage='wavelength_validation',
        error='independent 6363-A residual is -4.16 A')]
    record['pending_checks']=['Exposure-specific wavelength/flexure validation failed']
    before=json.dumps(manifest,sort_keys=True)
    html=page.spectra(run,manifest)+page.observations(revision,manifest)
    assert html.count('Counts extracted; flux withheld — wavelength validation failed')==2
    assert 'flux calibration pending' not in html
    assert json.dumps(manifest,sort_keys=True)==before


def test_split_spectrum_sections_preserve_observing_table_anchors(epoch_page):
    from efospec.epoch_report import EpochPage
    project, root, product = epoch_page
    revision = root/'nightly/revision-1'
    ascii_path = product.with_suffix('.asci'); ascii_path.write_text('counts')
    counts = [dict(raw=f'/raw/count-{i}.fits', object=f'Count {i}', setup={'grism':'Gr13'},
                   product=str(product), ascii=str(ascii_path),
                   product_sha256={str(product):sha256(product)}) for i in range(2)]
    errors = [dict(path=f'/raw/error-{i}.fits', object=f'Error {i}',
                   code='source_selection_required') for i in range(2)]
    original = dict(results=[], review_counts=counts, errors=errors)
    page = EpochPage(root)
    html = ''.join(page.spectra(revision/'reduction',
        dict(results=[], review_counts=[counts[i]], errors=[errors[i]]),
        original_run=original) for i in (1, 0))
    for group in ('counts', 'errors'):
        for i in range(2):
            assert html.count(f'id="spectrum-{group}-{i}"') == 1
    assert html.index('id="spectrum-counts-1"') < html.index('id="spectrum-counts-0"')


def test_review_report_keeps_selected_page_and_pointer_unchanged(epoch_page):
    from efospec.epoch_report import build_epoch_page
    project, root, product=epoch_page
    build_epoch_page('2026-10-28', project)
    before={p:sha256(p) for p in (root/'index.html',root/'nightly/current.json',product)}
    revision=root/'nightly/revision-1'
    build_epoch_page('2026-10-28',project,revision_dir=revision)
    assert (revision/'index.html').exists()
    assert 'The selected nightly reduction is unchanged' in (revision/'index.html').read_text()
    assert all(sha256(p)==h for p,h in before.items())
    with pytest.raises(ValueError,match='belong to this observing night'):
        build_epoch_page('2026-10-28',project,revision_dir=project/'runs/2026-10-29/efospec/QC/other')


def test_red_response_ready_status_and_confirmed_aperture(epoch_page):
    from efospec.review_handoff import counts_delivery_status, failures
    from efospec.epoch_report import EpochPage
    project,root,product=epoch_page
    counts=dict(raw='red.fits',object='Feige110',setup={},product='counts.fits',route='red',
        selected_response={'path':'response.fits'},sky_flexure={'status':'unvalidated'})
    manifest=dict(errors=[],review_counts=[counts])
    expected='Extraction succeeded; response ready; wavelength check pending'
    assert counts_delivery_status(counts,manifest)==expected
    assert failures(manifest)[0]['reason'].startswith(expected)
    run=root/'nightly/revision-1/reduction'
    saved=json.loads((run/'run.json').read_text())
    saved['results'][0]['target']={'aperture_review':{'status':'operator_confirmed','candidate':'C1'}}
    html=EpochPage(root).spectra(run,saved)
    assert 'C1 aperture confirmed by operator' in html
    assert 'identified visually by operator' not in html


class Assets(HTMLParser):
    def __init__(self, html):
        super().__init__();self.ids=set();self.links=[];self.handoffs=[];self.images=[];self.downloads={};self.feed(html)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if 'id' in a:self.ids.add(a['id'])
        if 'data-review-url' in a:self.handoffs.append(a['data-review-url'])
        if tag=='a':
            self.links.append(a['href'])
            if 'download' in a:self.downloads[a['download']]=a['href']
        if tag=='img' and 'src' in a:self.images.append(a['src'])


def test_iraf_supplement_is_separate_from_main_log(epoch_page,monkeypatch):
    from efospec import iraf_report
    from efospec.epoch_report import build_epoch_page
    project,root,_=epoch_page
    monkeypatch.setattr(iraf_report,'comparison_section',lambda page,revision:'<p>Unique overlay evidence</p>')
    build_epoch_page(root.parent.name,project)
    main=(root/'index.html').read_text()
    supplement=(root/'iraf-comparison.html').read_text()
    assert 'href="iraf-comparison.html"' in main
    assert 'Unique overlay evidence' not in main
    assert 'Unique overlay evidence' in supplement
    assert 'href="index.html"' in supplement
    assert (root/'iraf-comparison-portable.html').is_file()


def test_old_high_snr_sky_failure_gets_precise_explanation_without_changing_record(tmp_path):
    from copy import deepcopy
    from efospec.epoch_report import EpochPage
    item=dict(object='SNtest',code='wavelength_validation_failed',
        error='sky line 6363.78 is weak or unconstrained (SNR 31.8, centroid error 3.33 A)',
        diagnostics={'lines':[dict(rest_air_angstrom=6363.776,peak_snr=31.8,
            centroid_error_angstrom=3.33,sigma_angstrom=11.95,
            profile='uniform_slit_convolved_gaussian')]})
    before=deepcopy(item)
    html=EpochPage(tmp_path).problems(dict(flux_calibration='same-night',errors=[item]),tmp_path)
    assert 'centroid uncertainty 3.33 A exceeds 1.50 A' in html
    assert 'peak/residual SNR 31.8; minimum 5' in html
    assert 'weak or unconstrained' not in html
    assert item==before


def test_single_file_keeps_assets_local_and_only_explicit_reference_links(epoch_page):
    project, root, product = epoch_page
    before = {p:sha256(p) for p in root.rglob('*') if p.is_file()}
    result = build_epoch_page('2026-10-28', project)
    html = (root/'index-portable.html').read_text();assets = Assets(html)
    assert result['embedded_figures']==4 and result['warnings']==[]
    assert 'SN &lt;test&gt;' in html and 'Target identity unverified' in html
    assert 'source_selection_required' in html and 'archive/initial-reduction' not in html
    assert 'No earlier reductions.' in html
    assert all(url.startswith(('data:', '#', 'efospec://review?')) for url in assets.links)
    assert all(url.startswith('data:') for url in assets.images)
    assert all(url[1:] in assets.ids for url in assets.links if url.startswith('#'))
    assert base64.b64decode(assets.downloads[product.name].split(',',1)[1])==product.read_bytes()
    assert all(sha256(p)==digest for p,digest in before.items())


def test_manual_downloads_preserve_bytes_and_prior_versions(epoch_page):
    from efospec.manual_report import MANUALS
    project, root, product = epoch_page
    for relative, _ in MANUALS:
        path=project/relative;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(b'<!doctype html><title>Manual</title>' if path.suffix=='.html' else b'%PDF-1.4\nmanual')
    build_epoch_page('2026-10-28',project)
    portable=Assets((root/'index-portable.html').read_text())
    compact=Assets((root/'index.html').read_text())
    for relative, _ in MANUALS:
        source=project/relative
        assert base64.b64decode(portable.downloads[source.name].split(',',1)[1])==source.read_bytes()
        asset=root/compact.downloads[source.name]
        assert asset.suffix==source.suffix and asset.read_bytes()==source.read_bytes()
    revision=root/'nightly/revision-1'
    before={p:sha256(p) for p in (revision/'documentation').rglob('*') if p.is_file()}
    (project/'manual_pessto.html').write_text('<!doctype html><title>Revised manual</title>')
    build_epoch_page('2026-10-28',project)
    assert all(sha256(p)==digest for p,digest in before.items())
    assert len(list((revision/'documentation').rglob('manual_pessto.html')))==2


def test_stale_plot_hash_is_never_shown_as_current_spectrum(epoch_page):
    project, root, product = epoch_page
    product.write_bytes(b'changed reduction')
    result = build_epoch_page('2026-10-28', project)
    assert result['embedded_figures']==1  # Collage contains missing-spectrum placeholders.
    collage = next((root/'nightly/revision-1/collages').glob('*/*.json'))
    assert all(p['image'] is None for p in json.loads(collage.read_text())['panels'])
    assert 'figure unavailable' in (root/'index.html').read_text()


def test_spectrum_notes_are_collapsed_deduplicated_and_only_issues_stay_open(epoch_page):
    import re
    from efospec.epoch_report import EpochPage
    _, root, _ = epoch_page
    folder = root/'nightly/revision-1/reduction'
    run = json.loads((folder/'run.json').read_text())
    row = run['results'][0]
    row['target'] = {'association': 'operator_selected'}
    row['date_obs'] = '2026-10-29T01:02:03'
    row['sky_flexure'] = {'warnings': [{'message': 'Diagnostic warning'}] * 2}
    html = EpochPage(root).spectra(folder, run)
    log = re.search(r'<details class="reduction-log">.*?</details>', html, re.S)[0]
    assert '<summary>Reduction Log</summary><ul>' in log
    assert log.count('<li>Wavelength warning: Diagnostic warning</li>') == 1
    assert '<li>2026-10-29T01:02:03 UTC</li>' in log
    visible = html.replace(log, '')
    assert 'Wavelength warnings. See Reduction Log.' in visible
    assert 'Diagnostic warning' not in visible and '2026-10-29T01:02:03' not in visible
    row['sky_flexure']['warnings'] = []
    clean = EpochPage(root).spectra(folder, run)
    assert 'See Reduction Log' not in clean


@pytest.mark.parametrize('mode', ['current','stale','accepted'])
def test_rescue_report_keeps_failed_wavelength_status_and_parent_identity(epoch_page,mode):
    project,root,product=epoch_page
    parent=root/'nightly/revision-1/reduction/run.json'
    original=json.loads(parent.read_text())
    raw='/raw/science.fits' if mode=='accepted' else '/raw/failed-wave.fits'
    original['errors'].append(dict(path='/raw/failed-wave.fits',object='Failed wave',code='wavelength_validation_failed'))
    save(parent,original)
    rescue=root/'rescue/trial'
    spectrum=rescue/'provisional.fits';spectrum.parent.mkdir(parents=True);spectrum.write_bytes(b'provisional')
    run=dict(night='2026-10-28',parent_sha256='stale' if mode=='stale' else sha256(parent),
        wavelength_policy='provisional_arc_only',results=[dict(raw=raw,object='AT2026afvu',grism='Gr11',
            product=str(spectrum),product_sha256={str(spectrum):sha256(spectrum)},status='PROVISIONAL',
            wavelength_validated=False,interpretation='Selected trace; identity unverified.')])
    save(rescue/'run.json',run)
    save(root/'rescue/current.json',dict(night='2026-10-28',path='rescue/trial',run_sha256=sha256(rescue/'run.json')))
    diagnostic=root/'diagnostics/telluric-recovery';diagnostic.mkdir(parents=True)
    save(diagnostic/'recipe.json',{})
    save(diagnostic/'result.json',dict(kind='telluric',night='2026-10-28',object='AT2026afvu',
        status='single_band_review_required',bands=[],applied_shift_angstrom=0.,
        input_sha256={str(spectrum):sha256(spectrum)},recipe_sha256=sha256(diagnostic/'recipe.json')))
    (diagnostic/'result.sha256').write_text(sha256(diagnostic/'result.json'))
    before=sha256(parent)
    if mode=='accepted':
        with pytest.raises(ValueError,match='cannot replace an accepted product'):
            build_epoch_page('2026-10-28',project)
    else:
        result=build_epoch_page('2026-10-28',project)
        html=(root/'index.html').read_text()
        if mode=='current':
            assert 'AT2026afvu / Telluric wavelength check' in html
            assert 'id="rescue-spectrum-0"' in html
            assert 'Provisional: wavelength unvalidated' in html
            assert 'Provisional rescue spectra' not in html
            assert 'id="spectrum-0"' in html
            assert html.index('id="rescue-spectrum-0"') < html.index('id="spectrum-0"')
            source_card=html.split('id="rescue-spectrum-0"',1)[1].split('</article>',1)[0]
            assert 'class="qc-status-bad"' in source_card
            assert 'Superseded attempts and review counts' in html
        else:
            assert 'id="rescue-spectrum-0"' not in html
            assert 'Retained provisional rescue belongs' not in html
    assert sha256(parent)==before and product.read_bytes()==b'saved spectrum\x00\x01'


def test_transients_appear_before_standards_and_spectrum_links_keep_identity(epoch_page):
    from efospec.epoch_report import EpochPage
    project, root, product = epoch_page
    revision = root/'nightly/revision-1'
    run = json.loads((revision/'reduction/run.json').read_text())
    template = json.loads((revision/'observing-log.json').read_text())['frames'][0]
    frames, results = [], []
    for name, role in [('vma2','standard_candidate'), ('SN2026ayt','science'),
                       ('L745a','standard_candidate'), ('AT2026agzp','science')]:
        frames.append(dict(template, path=f'/raw/{name}.fits', role=role,
                           metadata=dict(template['metadata'], OBJECT=name)))
        results.append(dict(run['results'][0], raw=frames[-1]['path'], object=name))
    save(revision/'observing-log.json', {'frames':frames})
    run['results'] = results
    page = EpochPage(root)
    table = page.observations(revision, run)
    spectra = page.spectra(revision/'reduction', run)
    names = ['AT2026agzp','SN2026ayt','L745a','vma2']
    assert [table.index('<td>'+n+'</td>') for n in names] == sorted(table.index('<td>'+n+'</td>') for n in names)
    assert [spectra.index('id="spectrum-'+str(i)+'"') for i in [3,1,2,0]] == sorted(spectra.index('id="spectrum-'+str(i)+'"') for i in [3,1,2,0])
    for index, name in enumerate(['vma2','SN2026ayt','L745a','AT2026agzp']):
        row = next(row for row in table.split('<tr>') if '<td>'+name+'</td>' in row)
        assert f'href="#spectrum-{index}"' in row


def test_source_profiles_have_a_separate_full_width_card(epoch_page):
    project, root, _ = epoch_page
    packet = root/'nightly/revision-1/QC/ambiguous'
    save(packet/'review.json', {'object':'AT2026agzp', 'raw_name':'ambiguous.fits',
                               'identity':'UNVERIFIED', 'candidates':[]})
    for kind in ['science', 'traces', 'profiles', 'acquisition-1', 'acquisition-2']:
        Image.new('RGB', (40, 10), 'white').save(packet/f'FitQC_AT2026agzp_{kind}.jpg')
    result = build_epoch_page('2026-10-28', project)
    html = (root/'index.html').read_text()
    assert result['embedded_figures'] == 9
    labels = ['2D Spectrum', 'Sky-subtracted 2D spectrum',
              'Spatial Profile and Trace Identification', 'Acquisition 1', 'Acquisition 2']
    positions = [html.index('<figcaption>AT2026agzp / '+label) for label in labels]
    assert positions == sorted(positions)
    assert '<figure class="plot full-width"><figcaption>AT2026agzp / Spatial Profile and Trace Identification' in html
    profile_card=html[positions[2]:positions[3]]
    assert 'style="aspect-ratio:2"' not in profile_card
    assert 'object-fit:contain' in html


def test_report_does_not_follow_a_different_nights_pointer(epoch_page):
    project, root, _ = epoch_page
    save(root/'nightly/current.json', {'night':'2026-10-28', 'revision':'../../2026-10-29'})
    with pytest.raises(ValueError, match='dated revision pointer'):
        build_epoch_page('2026-10-28', project)
    assert not (root/'index.html').exists()


def test_calibration_checks_order_transients_and_mark_failed_or_unvalidated(epoch_page):
    from efospec.epoch_report import EpochPage
    _,root,_=epoch_page
    run=root/'nightly/revision-1/reduction'
    for i,(name,status) in enumerate([('vma2','failed'),('SN2026aadx','passed'),
                                     ('AT2026twd','unvalidated'),('L745a','passed')]):
        save(run/f'checks/{i}/check.json',{'metadata':{'object':name},'status':status})
    html=EpochPage(root).wavelength_checks(run)
    names=['AT2026twd','SN2026aadx','L745a','vma2']
    assert [html.index(name) for name in names]==sorted(html.index(name) for name in names)
    assert html.count('class="qc-unvalidated"')==2
    assert 'Wavelength correction is not validated' in html


def test_calibration_table_uses_selected_manifest_outside_canonical_folder(epoch_page):
    from efospec.epoch_report import EpochPage
    _,root,_=epoch_page;revision=root/'nightly/revision-1'
    selected=root/'native-selected'
    save(selected/'run.json',{'groups':[{'id':'selected','setup':{'grism':'Gr16','filter':'OG530','slit':'slit1.5'},
                                       'status':'unvalidated','wave_qa':[]}]})
    state=json.loads((revision/'night.json').read_text());state['native_calibrations']=str(selected)
    save(revision/'night.json',state)
    html=EpochPage(root).calibrations(revision)
    assert 'Gr16' in html and 'qc-status-bad' in html


def test_background_is_bound_to_its_exposure_and_later_recipe_revision(epoch_page):
    project, root, _ = epoch_page
    packet = root/'QC/ambiguous'
    save(packet/'review.json', {'object':'SN with host', 'raw_name':'ambiguous.fits', 'identity':'UNVERIFIED',
        'input_sha256':{'raw':'correct'}, 'candidates':[{'number':3, 'anchor_raw_x':548.84}]})
    recipe = {'input_sha256':{'raw':'correct'}, 'objects':[{'label':'C3 provisional', 'spat':548.84}],
              'sky':{'degree':2, 'include':[[520,535],[555,575]]}}
    for folder, fraction in [('degree2', .8), ('degree2-v2', .928)]:
        save(packet/folder/'recipe.json', recipe)
        save(packet/folder/'background.json', {'valid_spectrum_fraction':fraction})
    wrong = dict(recipe, input_sha256={'raw':'different exposure'})
    save(packet/'unrelated/recipe.json', wrong)
    save(packet/'unrelated/background.json', {'valid_spectrum_fraction':.123})
    save(root/'QC/other/review.json', {'object':'Other epoch', 'raw_name':'other.fits'})
    build_epoch_page('2026-10-28', project)
    html = (root/'index.html').read_text()
    assert 'C3 provisional' in html and '[520, 535), [555, 575)' in html
    assert '92.8%' in html and '80.0%' not in html and '12.3%' not in html
    assert 'Other epoch' not in html


def test_copied_page_works_offline_with_zoom_navigation_and_download(epoch_page, tmp_path):
    from playwright.sync_api import sync_playwright
    project, root, product = epoch_page
    build_epoch_page('2026-10-28', project)
    standalone = tmp_path/'standalone.html';standalone.write_bytes((root/'index-portable.html').read_bytes())
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(offline=True, accept_downloads=True)
        page = context.new_page();page.goto(standalone.as_uri())
        page.locator('.daily-collage summary').click()
        page.locator('.enlarge').first.scroll_into_view_if_needed()
        page.wait_for_function('(() => { const i = document.querySelector(".enlarge img"); return i.complete && i.naturalWidth > 0; })()')
        page.locator('.enlarge').first.click()
        assert page.locator('dialog').is_visible()
        with page.expect_download() as figure_download:
            page.locator('dialog').get_by_role('link', name='Save figure', exact=True).click()
        import base64
        original = page.locator('.enlarge').first.locator('..').locator('a[download]').get_attribute('href')
        assert Path(figure_download.value.path()).read_bytes() == base64.b64decode(original.split(',',1)[1])
        assert page.get_by_role('heading', name='Science Products (for TNS uploads)', exact=True).count() == 1
        page.get_by_role('button', name='Close', exact=True).click()
        page.get_by_role('link', name='Reduction Archive', exact=True).click()
        assert page.url.endswith('#archive')
        with page.expect_download() as download:
            page.get_by_role('link', name='FITS', exact=True).click()
        assert Path(download.value.path()).read_bytes()==product.read_bytes()
        page.set_viewport_size({'width':390, 'height':844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        context.close();browser.close()


def test_nightly_reports_omit_astronote_and_keep_delivery_tools(epoch_page):
    project, root, _ = epoch_page
    build_epoch_page('2026-10-28', project)
    for name in ('index.html', 'index-portable.html'):
        html = (root/name).read_text()
        assert 'astronote' not in html.casefold()
        assert 'id="delivery-export"' in html and 'id="slack-handover"' in html
        assert 'id="spectrum-download"' in html


def test_local_background_geometry_is_not_reported_as_a_successful_reduction(epoch_page):
    project,root,_=epoch_page
    manifest=root/'nightly/revision-1/reduction/run.json'
    run=json.loads(manifest.read_text());run['results'][0]['raw_sha256']='a'*64
    save(manifest,run)
    directory=root/'QC/local-background-test/Target';directory.mkdir(parents=True)
    image=directory/'FitQC_target.jpg';Image.new('RGB',(32,24),'white').save(image)
    record={'night':'2026-10-28','parent_manifest_sha256':sha256(manifest),'mode':'geometry_preflight',
        'targets':[{'object':'Target','raw_name':'science.fits','input_sha256':{'raw':'a'*64},
          'figures':{image.name:sha256(image)},'cases':[{'candidate':1,'raw_x':548.,'width_pixels':40,
          'status':'insufficient_two_sided_space'}]}]}
    save(directory.parent/'local-background.json',record)
    result=build_epoch_page('2026-10-28',project)
    html=(root/'index.html').read_text()
    assert result['embedded_figures']==5
    assert 'Geometry checks only' in html and 'Insufficient two-sided space' in html
    image.write_bytes(b'changed')
    result=build_epoch_page('2026-10-28',project)
    assert result['embedded_figures']==4
    assert any('figure is missing or changed' in warning for warning in result['warnings'])
    record['parent_manifest_sha256']='b'*64
    save(directory.parent/'local-background.json',record)
    build_epoch_page('2026-10-28',project)
    assert 'Bounded background' not in (root/'index.html').read_text()


def test_daily_response_provenance_download_and_tamper_check(epoch_page):
    project,root,product=epoch_page
    manifest=root/'nightly/revision-1/reduction/run.json'
    run=json.loads(manifest.read_text())
    response=manifest.parent/'response.fits';response.write_bytes(b'new response')
    run['flux_calibration']='same-night'
    run['results'][0]['sensitivity']=dict(standard_name='VMa2',standard_raw='/raw/today.fits')
    run['standards']=[dict(frame=dict(path='/raw/today.fits',metadata={'OBJECT':'VMa2','DATE-OBS':'2026-10-29T03:00'},
        setup=dict(grism='Gr13',filter='Free',slit='slit1.0')),
        fit=dict(status='response_built_unvalidated',response=dict(path=str(response),sha256=sha256(response))))]
    save(manifest,run)
    build_epoch_page('2026-10-28',project)
    html=(root/'index.html').read_text(); assets=Assets(html)
    assert 'Same-night standard responses' in html and 'today.fits' in html
    assert 'absolute-scale uncertainty not independently measured' in html
    assert '0 held-out exposure transfers' in html
    assert (root/assets.downloads['response.fits']).read_bytes()==response.read_bytes()
    response.write_bytes(b'changed')
    with pytest.raises(ValueError,match='daily response changed'):
        build_epoch_page('2026-10-28',project)


def test_log_stage_with_retained_rescue_does_not_require_new_reduction_manifest(epoch_page):
    project,root,product=epoch_page
    parent=root/'nightly/revision-1/reduction/run.json'
    rescue=root/'rescue/earlier'
    save(rescue/'run.json',dict(night='2026-10-28',parent_sha256=sha256(parent),
        wavelength_policy='provisional_arc_only',results=[]))
    save(root/'rescue/current.json',dict(night='2026-10-28',path='rescue/earlier',
        run_sha256=sha256(rescue/'run.json')))
    parent.unlink()
    before=sha256(product)
    result=build_epoch_page('2026-10-28',project)
    html=(root/'index.html').read_text()
    assert 'Retained provisional rescue belongs' not in html
    assert 'Provisional rescue spectra' not in html
    assert sha256(product)==before
    assert not parent.exists()


def test_failed_and_skipped_exposures_keep_target_reason_log_and_handoff(epoch_page):
    from efospec.review_handoff import parse_review_url
    project,root,_=epoch_page
    run=root/'nightly/revision-1/reduction'
    manifest=json.loads((run/'run.json').read_text())
    log=run/'failure.log';log.write_text('saved traceback <unaltered>')
    item=dict(object='SN <failed>',path='/raw/failed.fits',code='background_support_required',
              error='Final trace crosses band',traceback=str(log),setup={'grism':'Gr13'})
    manifest['errors']=[item]
    manifest['skipped']=[dict(object='SN <failed>',path='/raw/red.fits',code='unsupported_setup',reason='Gr16 unsupported')]
    save(run/'run.json',manifest)
    before=sha256(run/'run.json')
    build_epoch_page(root.parent.name,project)
    html=(root/'index-portable.html').read_text();assets=Assets(html)
    assert '<h3>SN &lt;failed&gt; · Gr13</h3><p class="qc-status-bad">background_support_required: Final trace crosses band' in html
    links=[parse_review_url(url) for url in assets.handoffs]
    assert links==[(str(run),'failed.fits'),(str(run),'red.fits')]
    assert {'spectrum-errors-0','spectrum-skipped-0'} <= assets.ids
    assert base64.b64decode(assets.downloads[log.name].split(',',1)[1])==log.read_bytes()
    assert sha256(run/'run.json')==before


def test_detailed_failure_is_only_in_source_logs_and_headings_include_seconds(epoch_page):
    project,root,_=epoch_page
    run=root/'nightly/revision-1/reduction';path=run/'run.json'
    manifest=json.loads(path.read_text())
    manifest['errors']=[dict(object='SN <test>',path='/raw/science.fits',
        code='wavelength_validation_failed',error='native sky anchors disagree by more than 3 A')]
    save(path,manifest)
    build_epoch_page(root.parent.name,project)
    html=(root/'index.html').read_text()
    observations=html.split('id="observations"')[1].split('</section>')[0]
    spectra=html.split('id="spectra"')[1].split('</section>')[0]
    assert 'native sky anchors disagree' not in observations
    assert 'native sky anchors disagree' in spectra
    assert '<h3>SN &lt;test&gt; · Gr13 · 60 s</h3>' in spectra
    assert spectra.count('<article')==1  # keep the error beside its actual spectrum, not a duplicate empty triplet
    assert '<button type="button" class="review-launch"' in spectra
    assert '<a class="review-launch"' not in spectra


def test_explicit_historical_report_does_not_change_new_current(epoch_page):
    project,root,_=epoch_page
    legacy=root.parent/'nightly/legacy'
    save(legacy/'night.json',{'night':'2026-10-28','status':'complete','stages':{}})
    save(legacy/'observing-log.json',{'frames':[]})
    save(legacy/'reduction/run.json',{'results':[],'errors':[],'skipped':[]})
    pointer=root/'nightly/current.json';before=sha256(pointer)
    build_epoch_page('2026-10-28',project,revision_dir=legacy)
    assert (legacy/'index.html').is_file()
    assert sha256(pointer)==before
    assert not (root.parent/'index.html').exists()


@pytest.mark.parametrize('remaining', [False, True])
def test_manual_recovery_does_not_collapse_unresolved_issues(epoch_page,monkeypatch,remaining):
    import efospec.manual_recovery_report as selections
    project,root,product=epoch_page
    parent=root/'nightly/revision-1/reduction/run.json'
    original=json.loads(parent.read_text())
    original['review_counts_errors'] = [dict(raw='/raw/ambiguous.fits',
        object='Recovered', error='Original count extraction failed')]
    if remaining:
        original['errors'].append(dict(path='/raw/unresolved.fits',object='Still unresolved',
            code='background_support_required',error='Insufficient background'))
    save(parent,original)
    folder=root/'nightly/revision-1/QC/recovery'
    recovered=dict(results=[dict(original['results'][0],raw='/raw/ambiguous.fits',object='Recovered')],errors=[],skipped=[])
    save(folder/'run.json',recovered)
    monkeypatch.setattr(selections,'selected_manual_recoveries',lambda run:[(folder,recovered)])
    build_epoch_page('2026-10-28',project)
    html=(root/'index.html').read_text()
    issues=html.split('id="issues"')[1].split('</section>')[0]
    assert ('<summary>Original nightly failures and diagnostic evidence</summary>' in issues) is (not remaining)
    if remaining:assert 'Still unresolved' in issues


def test_summary_counts_manual_recovery_once_and_separates_standards():
    from efospec.epoch_report import reduction_summary
    science=dict(raw='science',role='science')
    standard=dict(raw='standard',role='standard_candidate')
    run=dict(results=[standard],errors=[dict(path='science')],review_counts=[science,dict(standard,raw='review-standard')])
    text=reduction_summary(run,[('manual',dict(results=[science]))],dict(results=[science]))
    assert text=='1 science spectra (1 manually recovered) · 1 standard spectra · 1 standards need review'
    assert 'failed' not in text and 'provisional' not in text


def test_manual_flux_recovery_uses_sorted_regular_cards_with_local_warning(epoch_page, monkeypatch):
    import efospec.manual_recovery_report as selections
    project, root, _ = epoch_page
    parent = root/'nightly/revision-1/reduction/run.json'
    original = json.loads(parent.read_text())
    folder = root/'nightly/revision-1/QC/recovery'
    recovered = dict(method='native_raw_calibration_manual_recovery', validation_policy='full-spectrum',
        results=[dict(original['results'][0], raw='/raw/ambiguous.fits', object='AT recovered')],
        errors=[], skipped=[])
    save(folder/'run.json', recovered)
    monkeypatch.setattr(selections, 'selected_manual_recoveries', lambda run: [(folder, recovered)])
    build_epoch_page('2026-10-28', project)
    html = (root/'index.html').read_text()
    spectra = html.split('<section class="target" id="spectra">')[1].split('</section>')[0]
    assert spectra.index('AT recovered') < spectra.index('SN &lt;test&gt;')
    card = spectra.split('id="manual-0-spectrum-0"')[1].split('</article>')[0]
    assert 'qc-status-bad' in card
    assert 'absolute flux and host subtraction remain unvalidated' in card
    assert 'full-spectrum' in card
    assert 'Checked manual recovery' not in spectra


@pytest.mark.parametrize('status', ['EXPERIMENTAL', 'PROVISIONAL'])
def test_flux_warning_is_visible_without_relabelling_wavelengths(epoch_page, status):
    from efospec.epoch_report import EpochPage
    _, root, _ = epoch_page
    run = root/'nightly/revision-1/reduction'
    manifest = json.loads((run/'run.json').read_text())
    result = manifest['results'][0]
    result.update(status=status, flux_warning='Cross-standard scale differs by a factor of 1.77.')
    page = EpochPage(root)
    rendered = page.spectra(run, manifest)
    assert 'Cross-standard scale differs by a factor of 1.77.' in rendered
    assert 'qc-status-bad' in rendered
    assert 'Provisional: wavelength unvalidated' not in rendered


def test_automatic_background_recovery_is_visible_beside_spectrum(epoch_page):
    from efospec.epoch_report import EpochPage
    _,root,product=epoch_page
    folder=root/'nightly/revision-1/reduction'
    run=json.loads((folder/'run.json').read_text())
    run['results'][0]['processing']={'background_fit':{'automatic_recovery':{'status':'recovered'}}}
    html=EpochPage(root).spectra(folder,run)
    assert 'Automatic background recovery; review required' in html
    assert 'qc-status-bad' in html
    assert 'bounded two-sided polynomial retry succeeded' in html


def test_unvalidated_response_standard_is_visible_without_an_existing_warning_list(epoch_page):
    from efospec.epoch_report import EpochPage
    _,root,_=epoch_page
    folder=root/'nightly/revision-1/reduction'
    run=json.loads((folder/'run.json').read_text())
    result=run['results'][0]
    result.update(role='science',sensitivity={'standard_wavelength_status':{
        'status':'unvalidated','applied_shift_angstrom':None}})
    html=EpochPage(root).spectra(folder,run)
    assert 'Response standard wavelength unvalidated' in html
    assert 'response standard retains unvalidated arc wavelengths' in html
    assert 'qc-status-bad' in html
    assert 'Provisional: wavelength unvalidated' not in html


def test_plot_views_group_and_filter_offline_without_losing_links(epoch_page, monkeypatch):
    from playwright.sync_api import sync_playwright
    from efospec import redshift_report
    project, root, product = epoch_page
    revision = root/'nightly/revision-1'
    packet = revision/'QC/ambiguous'
    save(packet/'review.json', dict(object='Ambiguous', raw_name='ambiguous.fits', candidates=[]))
    for label in ('profiles', 'acquisition-1'):
        Image.new('RGB', (40, 20), 'white').save(packet/f'FitQC_test_{label}.jpg')
    image = product.parent.parent/'style-preview/FitTrace_target.jpg'
    record = dict(object='SN <test>', raw='science.fits', record_path=str(revision/'night.json'),
                  figures={str(image): sha256(image)}, ned=dict(status='ok', candidate=None),
                  spectral=dict(status='no_host_lines'))
    monkeypatch.setattr(redshift_report, 'load_redshifts', lambda *a, **kw: {'science.fits': record})
    build_epoch_page(root.parent.name, project)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(offline=True)
        page.goto((root/'index-portable.html').as_uri())
        overview = page.get_by_role('tab', name='Reduction Overview')
        assert overview.get_attribute('aria-selected') == 'true'
        target = page.locator('.source-group').filter(has_text='SN <test>')
        assert target.locator('#spectrum-0').count() == 1
        assert target.locator('#redshift-science').count() == 1
        assert not target.locator('[data-view=acquisition]').count()
        overview.press('ArrowRight')
        assert page.get_by_role('tab', name='Extraction').get_attribute('aria-selected') == 'true'
        assert target.locator('img:visible').count() == 3
        assert not page.locator('#observations').is_visible()
        page.get_by_role('tab', name='Spectra', exact=True).click()
        assert target.locator('img:visible').count() == 1
        page.get_by_role('tab', name='Telluric checks').click()
        assert target.locator('.atmosphere-review').is_visible()
        page.get_by_role('tab', name='Downloads').click()
        assert page.locator('#download-spectra').is_visible()
        assert not page.locator('#spectra').is_visible()
        page.get_by_role('tab', name='Acquisition').click()
        assert page.locator('.source-name:visible').all_text_contents() == ['Ambiguous']
        assert page.locator('.source-group img:visible').count() == 1
        page.get_by_role('tab', name='QC', exact=True).click()
        assert target.locator('img:visible').count() == 2
        assert page.get_by_text('Spatial Profile and Trace Identification', exact=True).is_visible()
        page.set_viewport_size(dict(width=390, height=844))
        page.get_by_role('tab', name='2D host search').click()
        assert page.locator('.source-name:visible').all_text_contents() == ['SN <test>']
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        page.locator('#redshift-science .enlarge').click()
        page.keyboard.press('Escape')
        assert not page.locator('dialog').is_visible()
        page.evaluate("location.hash='spectrum-0'")
        page.wait_for_selector('#spectrum-0')
        assert overview.get_attribute('aria-selected') == 'true'
        assert page.locator('#spectrum-0 .qc-status-bad').is_visible()
        plain = browser.new_page(java_script_enabled=False, offline=True)
        plain.goto((root/'index.html').as_uri())
        assert plain.locator('#observations').is_visible()
        assert plain.locator('#redshift-science').is_visible()
        assert not plain.locator('.view-bar').is_visible()
        browser.close()
