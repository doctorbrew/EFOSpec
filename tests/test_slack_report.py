"""Slack sharing must copy chosen evidence without accepting or changing science."""
import json
from pathlib import Path

import pytest
from PIL import Image

from efospec.epoch_report import build_epoch_page
from efospec.inventory import sha256
from test_epoch_report import epoch_page, save


@pytest.fixture
def classified_night(epoch_page):
    project, root, product = epoch_page
    ascii_path = product.with_suffix('.asci')
    ascii_path.write_text('4000 1\n5000 2\n')
    campaign = root/'classifications/campaign-a'
    source = dict(object_id='SN <test>', spectrum_id='spec-1', path=str(ascii_path),
                  batch='2026-10-28', source_sha256=sha256(ascii_path),
                  reduction_manifest_sha256=sha256(product.parent.parent/'run.json'),
                  wavelength_validated=False, reduction_warning='Wavelength unvalidated.')
    candidate = dict(rank=1, class_label='Ia', phase_days=-7.0, redshift=0.031,
                     qualified=True, template='SN1991T')
    runner = dict(engine='ngsf', execution_id='a'*64, spectrum_id='spec-1',
                  object_id='SN <test>', mode='free', status='completed')
    attempt = campaign/'attempts'/runner['execution_id']/'trial-1'
    save(attempt/'record.json', dict(execution_id=runner['execution_id'], run=runner,
         status='completed', candidates=[candidate], artifacts={},
         staging={'source_sha256':source['source_sha256']}))
    save(attempt.parent/'current.json', {'trial':'trial-1'})
    figure = campaign/'figures'/('b'*64)
    figure.mkdir(parents=True)
    Image.new('RGB', (40, 30), (200, 30, 40)).save(figure/'master.jpg')
    master_hash = sha256(figure/'master.jpg')
    run = dict(runner, record_sha256=sha256(attempt/'record.json'), matches=[candidate],
               artifacts_sha256={}, figure=dict(status='ready', identity='b'*64,
               jpg='master.jpg', product_hashes={'jpg':master_hash}, browser_export=dict(
               schema='spectypus-panel-map/1', status='ready', dpi=300, width=40, height=30,
               jpg_sha256=master_hash, panels=[dict(rank=1, width=40, height=30,
               pieces=[dict(source=[0,0,40,30], at=[0,0])])])))
    evidence = dict(schema='spectypus-match-report/1', plan_id='plan', report_identity='report',
                    records=[dict(campaign=0, source=source, runs=[run])])
    save(campaign/'classification-report-evidence.json', evidence)
    save(campaign/'summary.json', dict(schema='spectypus-summary/1', plan_id='plan',
         report=dict(identity='report', evidence_sha256=sha256(campaign/'classification-report-evidence.json'))))
    return project, root, product, campaign, attempt


def payload(root):
    from html.parser import HTMLParser
    class Payload(HTMLParser):
        active = False
        content = ''
        def handle_starttag(self, tag, attrs):
            self.active = tag == 'script' and dict(attrs).get('id') == 'slack-data'
        def handle_data(self, data):
            if self.active:
                self.content += data
        def handle_endtag(self, tag):
            if tag == 'script':
                self.active = False
    parser = Payload()
    parser.feed((root/'index-portable.html').read_text())
    assert parser.content, 'Nightly report must include the Slack sharing payload'
    return json.loads(parser.content)


def test_current_matches_are_bound_to_displayed_spectrum_and_not_accepted(classified_night):
    project, root, product, campaign, _ = classified_night
    before = sha256(product)
    build_epoch_page('2026-10-28', project)
    data = payload(root)
    row = data['rows'][0]
    assert row['object'] == 'SN <test>'
    assert row['owner'] == '' and row['lcphase'] == ''
    option = row['engines']['ngsf'][0]
    assert 'Ia' in option['text'] and 'candidate' in option['text']
    assert 'z=0.031 (fit)' in option['text']
    assert 'Wavelength unvalidated' in row['warning']
    assert option['image'] in data['images']
    assert sha256(product) == before
    # A changed scientific input may never keep its old classification.
    product.with_suffix('.asci').write_text('4000 9\n5000 8\n')
    build_epoch_page('2026-10-28', project)
    assert not payload(root)['rows'][0]['engines']['ngsf']


def test_connected_spectypus_schema_and_report_refresh(classified_night, tmp_path):
    import shutil
    from efospec.slack_report import connect_campaign
    project, root, _, campaign, _ = classified_night
    external = tmp_path/'external-campaign'
    shutil.move(str(campaign), external)
    evidence_path = external/'classification-report-evidence.json'
    evidence = json.loads(evidence_path.read_text())
    source = evidence['records'][0]['source']
    source['staging'] = {'source_sha256': source.pop('source_sha256')}
    source['efosc_manifest_sha256'] = source.pop('reduction_manifest_sha256')
    save(evidence_path, evidence)
    report = external/'index.html'
    report.write_text('<!doctype html><title>Spectypus saved log</title>')
    summary = json.loads((external/'summary.json').read_text())
    summary['report'].update(sha256=sha256(report), evidence_sha256=sha256(evidence_path))
    save(external/'summary.json', summary)
    with pytest.raises(ValueError, match='requested observing night'):
        connect_campaign(root, '2026-10-29', external)
    connect_campaign(root, '2026-10-28', external)
    build_epoch_page('2026-10-28', project)
    data = payload(root)
    assert data['rows'][0]['engines']['ngsf']
    assert (root/data['reports'][0]['href']).read_bytes() == report.read_bytes()
    assert json.loads((root/'spectypus-refresh.json').read_text()) == data
    # Rebuilds reread the connected source, including a newer failed attempt.
    save(external/'attempts'/('a'*64)/'current.json', {'trial': 'failed-newer-attempt'})
    build_epoch_page('2026-10-28', project)
    assert not payload(root)['rows'][0]['engines']['ngsf']
    assert payload(root)['warnings']


@pytest.mark.parametrize('file_read_delay_ms', [0, 100])
def test_refresh_preserves_edits_rejects_other_reductions_and_clears_stale_choices(classified_night, tmp_path, file_read_delay_ms):
    from copy import deepcopy
    from playwright.sync_api import expect, sync_playwright
    project, root, _, _, _ = classified_night
    build_epoch_page('2026-10-28', project)
    data = payload(root)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        # Exercise imports whose asynchronous file read outlasts set_input_files.
        page.add_init_script('''{
            const readText = File.prototype.text;
            File.prototype.text = async function () {
                await new Promise(resolve => setTimeout(resolve, DELAY));
                return readText.call(this);
            };
        }'''.replace('DELAY', str(file_read_delay_ms)))
        page.goto((root/'index.html').as_uri())
        page.locator('#slack-objects details').evaluate_all('nodes => nodes.forEach(n => n.open = true)')
        page.get_by_label('Slack introduction', exact=True).fill('Keep this draft')
        page.get_by_label('Survey for SN <test>', exact=True).fill('ATLAS')
        page.get_by_label('Phase for SN <test>', exact=True).fill('rising')
        page.get_by_label('Type for SN <test>', exact=True).fill('SN (II?)')
        page.get_by_label('z for SN <test>', exact=True).fill('0.02756 (host)')
        page.get_by_role('button', name='Refresh Spectypus results', exact=True).click()
        page.wait_for_function("document.getElementById('spectypus-status').textContent.startsWith('Spectypus results refreshed')")
        upload = tmp_path/'refresh.json'
        invalid = deepcopy(data); invalid['binding'] = 'another-reduction'
        save(upload, invalid)
        page.locator('#spectypus-import').set_input_files(upload)
        page.wait_for_function("document.getElementById('spectypus-status').textContent.includes('another night or reduction')")
        assert page.get_by_label('NGSF match for SN <test>', exact=True).input_value() == '0'
        valid = deepcopy(data); valid['rows'][0]['engines']['ngsf'][0].update(text='Updated candidate', label='Updated candidate')
        save(upload, valid)
        page.locator('#spectypus-import').set_input_files(upload)
        page.wait_for_function("document.getElementById('spectypus-status').textContent.startsWith('Spectypus results refreshed')")
        assert page.get_by_label('NGSF match for SN <test>', exact=True).input_value() == '0'
        assert 'Updated candidate' in page.get_by_label('NGSF match for SN <test>', exact=True).locator('option').all_text_contents()[1]
        assert 'Updated candidate' not in page.get_by_label('Slack summary text', exact=True).input_value()
        valid['rows'][0]['engines']['ngsf'] = []
        save(upload, valid)
        page.locator('#spectypus-import').set_input_files(upload)
        expect(page.get_by_label('NGSF match for SN <test>', exact=True)).to_have_value('')
        text = page.get_by_label('Slack summary text', exact=True).input_value()
        assert all(value in text for value in ['Keep this draft', 'ATLAS', 'rising', 'SN (II?)', '0.02756 (host)'])
        browser.close()


def test_hosted_refresh_fetches_snapshot_without_reloading_drafts(classified_night):
    from playwright.sync_api import sync_playwright
    project, root, _, _, _ = classified_night
    build_epoch_page('2026-10-28', project)
    data = payload(root)
    calls = []
    fail = False
    def serve(route):
        calls.append(route.request.url)
        if '/spectypus-refresh.json?' in route.request.url:
            route.fulfill(status=503 if fail else 200, json=data)
        else:
            route.fulfill(content_type='text/html', body=(root/'index-portable.html').read_text())
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.route('https://night.example/**', serve)
        page.goto('https://night.example/2026-10-28/')
        page.locator('#slack-objects details').evaluate_all('nodes => nodes.forEach(n => n.open = true)')
        page.locator('#astronote-text').fill('My edited AstroNote')
        data['rows'][0]['engines']['ngsf'][0].update(text='Refreshed saved candidate', label='Refreshed saved candidate')
        button = page.get_by_role('button', name='Refresh Spectypus results', exact=True)
        button.click()
        page.wait_for_function("document.getElementById('spectypus-status').textContent.startsWith('Spectypus results refreshed')")
        assert 'Refreshed saved candidate' in page.get_by_label('NGSF match for SN <test>', exact=True).locator('option').all_text_contents()[1]
        assert 'Refreshed saved candidate' not in page.locator('#slack-text').input_value()
        assert page.locator('#astronote-text').input_value() == 'My edited AstroNote'
        assert len(calls) == 2 and 'spectypus-refresh.json?t=' in calls[-1]
        fail = True
        button.click()
        page.wait_for_function("document.getElementById('spectypus-status').textContent.includes('HTTP 503')")
        assert 'Refreshed saved candidate' in page.get_by_label('NGSF match for SN <test>', exact=True).locator('option').all_text_contents()[1]
        assert 'Refreshed saved candidate' not in page.locator('#slack-text').input_value()
        assert page.locator('#astronote-text').input_value() == 'My edited AstroNote'
        browser.close()


@pytest.mark.parametrize('changed', ['attempt', 'figure', 'evidence'])
def test_changed_classification_evidence_never_becomes_a_shareable_match(classified_night, changed):
    project, root, _, campaign, attempt = classified_night
    if changed == 'attempt':
        save(attempt.parent/'current.json', {'trial':'newer-failed-attempt'})
    elif changed == 'figure':
        (campaign/'figures'/('b'*64)/'master.jpg').write_bytes(b'changed plot')
    else:
        (campaign/'classification-report-evidence.json').write_text('{}')
    build_epoch_page('2026-10-28', project)
    data = payload(root)
    assert data['warnings']
    assert not data['images']
    if changed != 'figure':
        assert not data['rows'][0]['engines']['ngsf']


def test_unqualified_match_is_not_promoted_and_multiple_configs_require_choice(classified_night, tmp_path):
    from copy import deepcopy
    from playwright.sync_api import sync_playwright
    project, root, _, campaign, attempt = classified_night
    evidence_path = campaign/'classification-report-evidence.json'
    evidence = json.loads(evidence_path.read_text())
    run = evidence['records'][0]['runs'][0]
    second = deepcopy(run)
    second['execution_id'] = 'c'*64
    second['mode'] = 'fixed'
    second['status'] = 'no_good_match'
    second['matches'][0]['qualified'] = False
    native = json.loads((attempt/'record.json').read_text())
    native.update(execution_id='c'*64, status='no_good_match', candidates=second['matches'])
    native['run'].update(execution_id='c'*64, mode='fixed')
    other = campaign/'attempts'/('c'*64)/'trial-1'
    save(other/'record.json', native)
    save(other.parent/'current.json', {'trial':'trial-1'})
    second['record_sha256'] = sha256(other/'record.json')
    evidence['records'][0]['runs'].append(second)
    save(evidence_path, evidence)
    summary = json.loads((campaign/'summary.json').read_text())
    summary['report']['evidence_sha256'] = sha256(evidence_path)
    save(campaign/'summary.json', summary)
    build_epoch_page('2026-10-28', project)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.goto((root/'index.html').as_uri())
        page.locator('#slack-objects details').evaluate_all('nodes => nodes.forEach(n => n.open = true)')
        selection = page.get_by_label('NGSF match for SN <test>', exact=True)
        assert selection.input_value() == ''
        assert 'Unclear' in page.get_by_label('Slack summary text', exact=True).input_value()
        selection.select_option('1')
        assert 'no acceptable match' not in page.get_by_label('Slack summary text', exact=True).input_value()
        assert page.get_by_role('button', name='Copy NGSF image for SN <test>', exact=True).is_disabled()
        selection.select_option('2')
        text = page.get_by_label('Slack summary text', exact=True).input_value()
        assert '[below threshold]' in selection.locator('option:checked').inner_text()
        assert '[below threshold]' not in text and 'Unclear' in text
        assert '(host)' not in text
        page.evaluate('''() => {
            Object.defineProperty(navigator, 'clipboard', {value: undefined, configurable: true});
            document.execCommand = () => false;
        }''')
        page.get_by_role('button', name='Copy Slack summary', exact=True).click()
        assert 'press ⌘C or Ctrl+C' in page.locator('#slack-status').inner_text()
        page.get_by_role('button', name='Copy NGSF image for SN <test>', exact=True).click()
        assert 'Image not copied' in page.locator('#slack-status').inner_text()
        assert 'Download PNG' in page.locator('#slack-status').inner_text()
        browser.close()


def test_slack_copy_and_image_download_follow_selected_match_offline(classified_night, tmp_path):
    from playwright.sync_api import sync_playwright
    project, root, product, _, _ = classified_night
    before = sha256(product)
    build_epoch_page('2026-10-28', project)
    standalone = tmp_path/'standalone.html'
    standalone.write_bytes((root/'index-portable.html').read_bytes())
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(offline=True, permissions=['clipboard-read', 'clipboard-write'])
        page = context.new_page()
        page.goto(standalone.as_uri())
        page.locator('#slack-objects details').evaluate_all('nodes => nodes.forEach(n => n.open = true)')
        page.get_by_label('Slack introduction', exact=True).fill('Tonight’s candidates — ideas welcome!')
        page.get_by_label('Survey for SN <test>', exact=True).fill('ATLAS')
        page.get_by_label('Phase for SN <test>', exact=True).fill('pre peak')
        page.get_by_label('Type for SN <test>', exact=True).fill('Ia')
        page.get_by_label('z for SN <test>', exact=True).fill('0.031 (NGSF)')
        page.get_by_role('button', name='Copy Slack summary', exact=True).click()
        page.wait_for_function("document.getElementById('slack-status').textContent === 'Slack summary copied.'")
        text = page.evaluate('navigator.clipboard.readText()')
        assert 'Tonight’s candidates' in text and 'ATLAS' in text and 'pre peak' in text
        assert 'Ia' in text and '0.031 (NGSF)' in text
        assert '(-7d)' not in text and '[candidate]' not in text
        assert 'Wavelength unvalidated' not in text and text.endswith('```')
        assert 'Name' in text and 'Survey' in text and 'owner' not in text
        assert str(root) not in text
        with page.expect_download() as downloading:
            page.get_by_role('button', name='Download NGSF PNG for SN <test>', exact=True).click()
        download = downloading.value
        assert download.suggested_filename.endswith('_NGSF_free_r1.png')
        with Image.open(download.path()) as image:
            assert image.size == (40,30)
            assert image.getpixel((10,10))[:3] == (200,30,39)
        page.get_by_role('button', name='Copy NGSF image for SN <test>', exact=True).click()
        page.wait_for_function("document.getElementById('slack-status').textContent.includes('Image copied')")
        types = page.evaluate('async () => (await navigator.clipboard.read())[0].types')
        assert 'image/png' in types
        page.set_viewport_size({'width':390,'height':844})
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        context.close()
        browser.close()
    assert sha256(product) == before


def test_local_completion_populates_already_open_log(classified_night, tmp_path):
    import shutil
    from efospec.spectypus_sync import refresh
    from playwright.sync_api import sync_playwright
    project, root, product, campaign, _ = classified_night
    external = tmp_path/'saved-spectypus'
    shutil.move(str(campaign), external)
    build_epoch_page('2026-10-28', project)
    initial = (root/'index.html').read_bytes()
    scientific_hash = sha256(product)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.goto((root/'index.html').as_uri())
        page.locator('#slack-objects details').evaluate_all('nodes => nodes.forEach(n => n.open = true)')
        page.locator('#astronote-text').fill('My draft survives')
        assert 'Unclear' in page.locator('#slack-text').input_value()
        assert refresh(root, external)['status'] == 'updated'
        assert (root/'index.html').read_bytes() == initial
        page.get_by_role('button', name='Refresh Spectypus results', exact=True).click()
        page.wait_for_function("document.getElementById('spectypus-status').textContent.startsWith('Spectypus results refreshed')")
        assert page.get_by_label('NGSF match for SN <test>', exact=True).input_value() == '0'
        assert 'Ia (-7d)' in page.get_by_label('NGSF match for SN <test>', exact=True).locator('option').all_text_contents()[1]
        assert 'Ia (-7d)' not in page.locator('#slack-text').input_value()
        assert page.locator('#astronote-text').input_value() == 'My draft survives'
        assert sha256(product) == scientific_hash
        product.with_suffix('.asci').write_text('4000 8\n5000 9\n')
        with pytest.raises(ValueError, match='displayed spectra changed'):
            refresh(root, external)
        browser.close()


def test_combined_nightly_campaign_supersedes_preserved_split_campaigns(classified_night):
    import shutil
    project, root, product, campaign, _ = classified_night
    combined=root/'classifications'
    for child in campaign.iterdir():
        if child.is_dir():shutil.copytree(child,combined/child.name)
        else:shutil.copy2(child,combined/child.name)
    save(combined/'sources.json', {'campaigns':[str(campaign)]})
    before=sha256(product)
    build_epoch_page('2026-10-28',project)
    options=payload(root)['rows'][0]['engines']['ngsf']
    assert len(options)==1 and options[0]['run'].startswith('classifications:')
    assert campaign.is_dir() and sha256(product)==before


def test_reviewed_summary_is_bound_to_spectra_and_kept_out_of_classification(classified_night):
    project, root, product, _, _ = classified_night
    build_epoch_page('2026-10-28', project)
    original=payload(root)
    path=root/'classifications/slack-summary.json'
    save(path,dict(night='2026-10-28',binding=original['binding'],objects={'SN <test>':dict(
        summary_type='SN (II?)',summary_z='0.02756 (host)',lcphase='Post-peak?',include=True)}))
    before=sha256(product)
    build_epoch_page('2026-10-28', project)
    data=payload(root)
    assert data['rows'][0]['summary_type']=='SN (II?)'
    assert data['rows'][0]['engines']==original['rows'][0]['engines']
    assert sha256(product)==before
    saved=json.loads(path.read_text());saved['binding']='old-selection';save(path,saved)
    build_epoch_page('2026-10-28', project)
    data=payload(root)
    assert 'summary_type' not in data['rows'][0]
    assert any('another spectrum selection' in w for w in data['warnings'])


def test_summary_columns_align_and_inclusion_survives_refresh(classified_night):
    from playwright.sync_api import sync_playwright
    project, root, _, _, _=classified_night
    build_epoch_page('2026-10-28', project)
    with sync_playwright() as pw:
        browser=pw.chromium.launch();page=browser.new_page()
        page.goto((root/'index.html').as_uri())
        page.get_by_label('Type for SN <test>',exact=True).fill('SN II (provisional)')
        page.get_by_label('z for SN <test>',exact=True).fill('0.02756 (host)')
        page.get_by_label('Phase for SN <test>',exact=True).fill('Post-peak?')
        page.get_by_label('Survey for SN <test>',exact=True).fill('GOTO')
        text=page.locator('#slack-text').input_value()
        assert text.startswith('ePESSTO+ 2026-10-28 Summary!\n\n```\n')
        lines=text.splitlines();header,row=lines[3:5]
        for heading,value in [('Type','SN II'),('z','0.02756'),('Phase','Post-peak?'),('Survey','GOTO')]:
            assert header.index(heading)==row.index(value)
        assert lines[-1]=='```' and len(lines)==6
        page.get_by_label('Include SN <test> in summary',exact=True).uncheck()
        assert 'SN <test>' not in page.locator('#slack-text').input_value()
        page.get_by_role('button',name='Refresh Spectypus results',exact=True).click()
        page.wait_for_function("document.getElementById('spectypus-status').textContent.startsWith('Spectypus results refreshed')")
        assert not page.get_by_label('Include SN <test> in summary',exact=True).is_checked()
        assert page.get_by_label('Type for SN <test>',exact=True).input_value()=='SN II (provisional)'
        browser.close()
