"""Cross-language checks of the actual offline exporter against PESSTOWISE TGZs."""
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

import numpy as np
import pytest
from astropy.io import fits

from efospec.delivery import digest
from efospec.delivery_report import render_delivery
from efospec.epoch_report import EpochPage
from efospec.wiserep import DEFAULT_OBSERVERS, DEFAULT_REDUCERS
from efospec.wiserep_tar import validate_tar
from test_wiserep import reviewed


@pytest.fixture
def delivery_page(reviewed):
    manifest, rows = reviewed
    root = manifest.parent
    revision = root / 'nightly/revision-1'
    products = revision / 'reduction/products'
    products.mkdir(parents=True)
    frames, results = [], []
    for row in rows:
        source = root / row['product']
        shutil.copyfile(source, products / source.name)
        raw = row['object'] + '.fits'
        frames.append(dict(path=raw, role='science', metadata={'OBJECT': row['object']}))
        results.append(dict(raw=raw, object=row['object'], product=str(products / source.name)))
    frames.append(dict(path='standard.fits', role='standard_candidate', metadata={'OBJECT': 'Standard'}))
    results.append(dict(raw='standard.fits', object='Standard', product=str(products / rows[0]['product'])))
    (revision / 'observing-log.json').write_text(json.dumps({'frames': frames}))
    page = EpochPage(root); page.night = '2026-11-10'
    html = render_delivery(page, revision, dict(results=results))
    payload = json.loads(re.search(r'id="delivery-payload">(.*?)</script>', html, re.S)[1])
    return root, payload, html, rows


def node_export(root, payload, attribution, choices=None):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is required to test the standalone browser JavaScript')
    config = root / 'browser-payload.json'; config.write_text(json.dumps(payload))
    settings = root / 'browser-settings.json'
    choices = choices or {g['id']: ('private' if g['object'].endswith('private') else 'public') for g in payload['groups']}
    settings.write_text(json.dumps(dict(choices=choices, attribution=attribution)))
    script = Path(__file__).parents[1] / 'src/efospec/web/delivery.js'
    harness = root / 'run-export.cjs'
    harness.write_text('''const fs = require('fs');
eval(fs.readFileSync(process.argv[2], 'utf8'));
const config = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const settings = JSON.parse(fs.readFileSync(process.argv[4], 'utf8'));
try {
 const results = EFOSpecDelivery.build(config, settings.choices, settings.attribution, new Date('2026-11-18T14:03:00Z'));
 for (const result of results) fs.writeFileSync(process.argv[5] + '/' + result.name, result.bytes);
 console.log(JSON.stringify(results.map(r => ({name:r.name,count:r.count}))));
} catch (error) {console.error(error.message); process.exit(2);}
''')
    return subprocess.run([node, str(harness), str(script), str(config), str(settings), str(root)], capture_output=True, text=True)


def attribution():
    return dict(observers="Observer O'Neil, " + ', '.join('Observer ' + str(i) for i in range(12)),
                reducers='Test Reducer', date='2026-11-12', group='Test source group',
                privateGroups=("Group O'Neil, " + 'Restricted group ' * 8).strip(),
                embargo='2027-11-18T00:00:00', reviewed=True)


@pytest.mark.parametrize('use_defaults', [False, True])
def test_browser_tars_match_reference_and_preserve_science(delivery_page, use_defaults):
    root, config, html, rows = delivery_page
    assert len(config['groups']) == 2
    assert 'Standard' not in html
    assert 'selected' not in re.search(r'<select.*?</select>', html, re.S)[0]
    for name in ('delivery-group', 'delivery-private-groups'):
        assert re.search(fr'name="{name}"[^>]+value="ePESSTO\+"', html)
    before = {r['product']: digest(root / r['product']) for r in rows}
    names = attribution()
    if use_defaults:
        for field in ('observers', 'reducers'):
            names[field] = re.search(fr'name="delivery-{field}"[^>]+value="([^"]+)"', html)[1]
        assert names['observers'] == DEFAULT_OBSERVERS
        assert names['reducers'] == DEFAULT_REDUCERS
    names['types'] = {g['id']: 'Host' if g['object'].endswith('private') else 'Object' for g in config['groups']}
    completed = node_export(root, config, names)
    assert completed.returncode == 0, completed.stderr
    assert len(json.loads(completed.stdout)) == 2
    preamble = (Path(__file__).parent / 'fixtures/pesstowise-upload-preamble.txt').read_bytes()
    for access in ('public', 'private'):
        archive = root / f'pessto_20261118_14_03_Rapid_upload_{access}.tgz'
        assert validate_tar(archive)['spectra'] == 1
        with tarfile.open(archive) as tar:
            table = tar.extractfile('pessto_20261118_14_03_Rapid_upload.txt').read()
            assert table.startswith(preamble)
            row = table.decode().splitlines()[2].split('\t')
            assert row[6] == names['observers'] and row[9] == names['reducers']
            assert row[10] == names['date'] and row[26:] == ['NULL', 'NULL']
            assert row[12] == ('Host' if access == 'private' else 'Object')
            with fits.open(io.BytesIO(tar.extractfile(row[2]).read()), checksum=True) as hdus:
                assert len(hdus) == 1
                assert hdus[0].verify_checksum() == hdus[0].verify_datasum() == 1
                np.testing.assert_array_equal(hdus[0].data, fits.getdata(root / row[2]))
                h = hdus[0].header
                assert h['OBSERVER'] == names['observers']
                assert h['REDUCER'] == names['reducers'] and h['DATE-RED'] == names['date']
                assert h['PESSTO ACCESS'] == access
                assert h['WISEREP SPECTRUM TYPE'] == row[12]
                if access == 'private':
                    assert h['WISEREP ASSOCIATED GROUPS'] == names['privateGroups']
                    assert h['WISEREP PROPRIETARY UNTIL'] == names['embargo']
                else:
                    assert 'WISEREP ASSOCIATED GROUPS' not in h
                    assert b'Restricted group' not in table
            assert len(tar.getmembers()) == 3
    assert all(digest(root / p) == value for p, value in before.items())


def test_offline_delivery_defaults_reset_and_download(delivery_page):
    from playwright.sync_api import sync_playwright
    root, config, html, _ = delivery_page
    standalone = root / 'delivery.html'
    standalone.write_text('<!doctype html><meta charset="utf-8">' + html)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(offline=True, accept_downloads=True)
        page = context.new_page()
        page.goto(standalone.as_uri())
        observers = page.get_by_label('Observer names', exact=True)
        reducers = page.get_by_label('Reducer names', exact=True)
        assert observers.input_value() == DEFAULT_OBSERVERS
        assert reducers.input_value() == DEFAULT_REDUCERS
        observers.fill('Different observer')
        reducers.fill('Different reducer')
        page.get_by_role('button', name='Reset delivery defaults').click()
        assert observers.input_value() == DEFAULT_OBSERVERS
        assert reducers.input_value() == DEFAULT_REDUCERS
        for group in config['groups']:
            access = 'private' if group['object'].endswith('private') else 'public'
            page.get_by_label('Access for ' + group['object'], exact=True).select_option(access)
        page.get_by_label('Reduction date (UTC)', exact=True).fill('2026-11-12')
        page.get_by_label('Private embargo ends (UTC)', exact=True).fill('2099-01-01T00:00')
        page.locator('[name="delivery-reviewed"]').check()
        page.get_by_role('button', name='Prepare public / private tarballs').click()
        for access in ('public', 'private'):
            with page.expect_download() as downloaded:
                page.get_by_role('link', name=f'Download {access} TGZ (1 spectra)', exact=True).click()
            archive = Path(downloaded.value.path())
            assert validate_tar(archive)['spectra'] == 1
            with tarfile.open(archive) as tar:
                member = next(m for m in tar if m.name.endswith('.fits'))
                with fits.open(io.BytesIO(tar.extractfile(member).read()), checksum=True) as hdus:
                    assert hdus[0].header['OBSERVER'] == DEFAULT_OBSERVERS
                    assert hdus[0].header['REDUCER'] == DEFAULT_REDUCERS
                    assert hdus[0].verify_checksum() == hdus[0].verify_datasum() == 1
        page.get_by_role('button', name='Reset delivery defaults').click()
        assert page.locator('#delivery-downloads a').count() == 0
        assert page.get_by_label('Reduction date (UTC)', exact=True).input_value() == ''
        assert not page.locator('[name="delivery-reviewed"]').is_checked()
        assert all(page.get_by_label('Access for ' + g['object'], exact=True).input_value() == ''
                   for g in config['groups'])
        context.close()
        browser.close()


@pytest.mark.parametrize('change,message', [
    ({'reviewed': False}, 'Confirm'), ({'observers': ''}, 'observer'),
    ({'observers': 'Bad\tName'}, 'tabs'), ({'reducers': 'René'}, 'ASCII'),
    ({'privateGroups': ''}, 'private associated'), ({'date': '2026-02-30'}, 'valid UTC'),
    ({'embargo': '2020-01-01T00:00:00'}, 'future UTC'),
    ({'embargo': '2027-02-30T00:00:00'}, 'future UTC'),
])
def test_browser_rejects_incomplete_delivery(delivery_page, change, message):
    root, config, _, _ = delivery_page
    settings = attribution(); settings.update(change)
    result = node_export(root, config, settings)
    assert result.returncode == 2 and message in result.stderr
    assert not list(root.glob('*.tgz'))


def test_browser_single_access_class_and_corrupt_payload(delivery_page):
    root, config, html, _ = delivery_page
    selected = {g['id']: 'public' for g in config['groups']}
    settings = attribution()
    settings.update(group=re.search(r'name="delivery-group"[^>]+value="([^"]+)"', html)[1],
                    privateGroups=re.search(r'name="delivery-private-groups"[^>]+value="([^"]+)"', html)[1],
                    embargo='')
    result = node_export(root, config, settings, selected)
    assert result.returncode == 0, result.stderr
    assert len(list(root.glob('*.tgz'))) == 1
    assert validate_tar(next(root.glob('*.tgz')))['spectra'] == 2
    with tarfile.open(next(root.glob('*.tgz'))) as tar:
        for member in tar:
            if member.name.endswith('.fits'):
                h = fits.getheader(io.BytesIO(tar.extractfile(member).read()))
                assert h['WISEREP SOURCE GROUP'] == 'ePESSTO+'
                assert 'WISEREP ASSOCIATED GROUPS' not in h
    # Embedded bytes must pass their original checksum before any header editing.
    import base64
    product = config['groups'][0]['products'][0]
    damaged = bytearray(base64.b64decode(product['fits_base64'])); damaged[-1] ^= 1
    product['fits_base64'] = base64.b64encode(damaged).decode()
    result = node_export(root, config, settings, selected)
    assert result.returncode == 2 and 'checksum failed' in result.stderr


def test_reviewed_name_changes_export_identity_without_changing_science(delivery_page):
    from efospec.delivery_report import product_payload
    root, config, _, rows = delivery_page
    target = next(g for g in config['groups'] if g['object'] == 'AT2026public')
    source = root / rows[0]['product']
    # Existing historical identity and alternate target keywords must survive coherently.
    with fits.open(source, mode='update') as hdus:
        hdus[0].header['ORIGOBJ'] = 'Discovery alias'
        hdus[0].header['TARGET'] = target['object']
        hdus[0].header['HIERARCH ESO OBS TARG NAME'] = target['object']
        hdus[0].add_checksum()
    target['products'] = [product_payload(source, {'object': target['object']}, config['night'])]
    before = digest(source)
    settings = attribution()
    settings.update(names={target['id']: 'SN2026public'}, identityReviewer='Reviewer',
                    identityEvidence='Reviewed classification reference')
    result = node_export(root, config, settings, {target['id']: 'public'})
    assert result.returncode == 0, result.stderr
    archive = next(root.glob('*.tgz'))
    assert validate_tar(archive, strict=True)['spectra'] == 1
    with tarfile.open(archive) as tar:
        table = next(member for member in tar if member.name.endswith('.txt'))
        row = tar.extractfile(table).read().decode().splitlines()[2].split('\t')
        assert row[0] == row[22] == 'SN2026public'
        assert row[2] == source.name.replace('AT2026public', 'SN2026public')
        assert row[1] == Path(row[2]).with_suffix('.asci').name
        assert tar.extractfile(row[1]).read().decode() == target['products'][0]['ascii']
        with fits.open(io.BytesIO(tar.extractfile(row[2]).read()), checksum=True) as hdus:
            h = hdus[0].header
            assert h['OBJECT'] == h['TARGET'] == h['ESO OBS TARG NAME'] == 'SN2026public'
            assert h['ORIGOBJ'] == 'Discovery alias'
            assert h['EFOSPEC PREVIOUS OBJECT'] == 'AT2026public'
            assert h['EFOSPEC IDENTITY REVIEWER'] == 'Reviewer'
            assert h['EFOSPEC IDENTITY EVIDENCE'] == settings['identityEvidence']
            assert hdus[0].verify_checksum() == hdus[0].verify_datasum() == 1
            np.testing.assert_array_equal(hdus[0].data, fits.getdata(source))
    assert digest(source) == before


@pytest.mark.parametrize('changes,message', [
    ({'identityReviewer': ''}, 'name reviewer'),
    ({'identityEvidence': ''}, 'classification reference'),
    ({'names': {'0': 'SN2026different'}}, 'allowed AT/SN'),
])
def test_renamed_export_requires_review_and_same_designation(delivery_page, changes, message):
    root, config, _, _ = delivery_page
    target = config['groups'][0]
    settings = attribution()
    settings.update(names={target['id']: 'SN' + target['object'][2:]},
                    identityReviewer='Reviewer', identityEvidence='Classification review')
    settings.update(changes)
    result = node_export(root, config, settings, {target['id']: 'public'})
    assert result.returncode == 2 and message in result.stderr
    assert not list(root.glob('*.tgz'))


def test_offline_name_selection_persists_and_resets(delivery_page):
    from playwright.sync_api import sync_playwright
    root, config, html, _ = delivery_page
    standalone = root / 'names.html'
    standalone.write_text('<!doctype html><meta charset="utf-8">' + html)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context(offline=True)
        page = context.new_page()
        page.goto(standalone.as_uri())
        control = page.get_by_label('Source name for AT2026public', exact=True)
        assert control.input_value() == 'AT2026public'
        assert not page.get_by_label('Name reviewer', exact=True).is_visible()
        control.select_option('SN2026public')
        assert page.get_by_text('Reduced as AT2026public', exact=True).is_visible()
        page.get_by_label('Name reviewer', exact=True).fill('Reviewer')
        page.get_by_label('Classification reference or review note', exact=True).fill('Classification review')
        page.reload()
        assert control.input_value() == 'SN2026public'
        assert page.get_by_label('Name reviewer', exact=True).input_value() == 'Reviewer'
        assert page.get_by_label('Classification reference or review note', exact=True).input_value() == 'Classification review'
        assert page.get_by_label('Access for AT2026public', exact=True).input_value() == ''
        page.get_by_role('button', name='Reset delivery defaults').click()
        page.reload()
        assert control.input_value() == 'AT2026public'
        assert not page.get_by_label('Name reviewer', exact=True).is_visible()
        context.close()
        browser.close()
