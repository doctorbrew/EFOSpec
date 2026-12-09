"""Saved object choices survive reductions without changing scientific products."""
import json

import pytest

from efospec.epoch_report import EpochPage, build_epoch_page
from efospec.fit_selection import context, load, render_selection
from efospec.inventory import sha256
from test_epoch_report import epoch_page, save


def saved_choices(root, objects, revision='review-1'):
    data = dict(context(root, '2026-10-28'), revision=revision, objects=objects)
    save(root/'spectypus-selection.json', data)
    return data


def test_report_includes_object_choices_and_preserves_spectra(epoch_page):
    project, root, product = epoch_page
    manifest = product.parent.parent/'run.json'
    run = json.loads(manifest.read_text())
    run['results'][0]['role'] = 'science'
    save(manifest, run)
    before = {p: sha256(p) for p in (product, manifest)}
    build_epoch_page('2026-10-28', project)
    html = (root/'index-portable.html').read_text()
    assert 'Spectypus fitting choices' in html
    assert 'data-fit-object="SN &lt;test&gt;"' in html
    assert 'aria-label="Fit SN &lt;test&gt; with Spectypus" checked' in html
    assert 'data-fit-save' in html and 'data-fit-load' in html
    assert not (root/'spectypus-selection.json').exists()  # rendering never accepts choices
    assert json.loads((root/'spectypus-selection-context.json').read_text()) == context(root, '2026-10-28')
    assert before == {p: sha256(p) for p in before}
    saved_choices(root, [dict(object_id='SN <test>', fit=False, reason='private')])
    build_epoch_page('2026-10-28', project)
    html = (root/'index-portable.html').read_text()
    assert 'aria-label="Fit SN &lt;test&gt; with Spectypus" checked' not in html
    assert 'value="private"' in html
    assert before == {p: sha256(p) for p in before}


def test_changed_reduction_keeps_skips_and_new_names_start_unchecked(epoch_page):
    _, root, _ = epoch_page
    saved = saved_choices(root, [dict(object_id='Private', fit=False, reason='private'),
                                dict(object_id='Public', fit=True),
                                dict(object_id='Absent', fit=False)])
    page = EpochPage(root)
    # Names are stable; paths, hashes and reduction revisions need not be.
    groups = [(root/'nightly/new/reduction', {'results': [
        dict(object=name, role='science') for name in ['Public', 'Private', 'New']]})]
    html = render_selection(page, groups)
    assert 'aria-label="Fit Public with Spectypus" checked' in html
    assert 'aria-label="Fit Private with Spectypus" checked' not in html
    assert 'aria-label="Fit New with Spectypus" checked' not in html
    assert load(root, page.night) == saved
    assert not (root/'nightly/new').exists()


@pytest.mark.parametrize('change', [dict(night='2026-10-29'), dict(root_id='wrong'),
                                  dict(objects=[dict(object_id='x', fit='false')]),
                                  dict(objects=[dict(object_id='x', fit=True)]*2)])
def test_invalid_selection_stops_report_instead_of_checking_everything(epoch_page, change):
    project, root, _ = epoch_page
    data = saved_choices(root, [])
    data.update(change)
    save(root/'spectypus-selection.json', data)
    with pytest.raises(ValueError, match='Spectypus fit selection'):
        build_epoch_page('2026-10-28', project)


def browser_report(epoch_page):
    project, root, product = epoch_page
    path = product.parent.parent/'run.json'
    run = json.loads(path.read_text())
    run['results'][0]['role'] = 'science'
    save(path, run)
    build_epoch_page('2026-10-28', project)
    return root


def test_offline_download_load_and_regenerated_report(epoch_page):
    from playwright.sync_api import expect, sync_playwright
    root = browser_report(epoch_page)
    before = sha256(epoch_page[2])
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={'width': 1440, 'height': 1000}, offline=True)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto((root/'index-portable.html').as_uri())
        page.locator('#spectypus-fitting > summary').click()
        page.locator('[data-fit-object]').uncheck()
        page.locator('[data-fit-reason]').fill('private')
        expect(page.locator('[data-fit-status]')).to_contain_text('Unsaved')
        page.evaluate('window.showDirectoryPicker = undefined')
        with page.expect_download() as downloaded:
            page.locator('[data-fit-save]').click()
        assert downloaded.value.suggested_filename == 'spectypus-selection.json'
        downloaded.value.save_as(root/'spectypus-selection.json')
        value = load(root, '2026-10-28')
        assert value['objects'] == [dict(object_id='SN <test>', fit=False, reason='private')]
        expect(page.locator('[data-fit-status]')).to_contain_text('not yet applied')
        # Loading restores the actual file, without accepting unrelated nights.
        page.locator('[data-fit-object]').check()
        page.locator('[data-fit-file]').set_input_files(root/'spectypus-selection.json')
        expect(page.locator('[data-fit-object]')).not_to_be_checked()
        wrong = root/'wrong.json'
        save(wrong, dict(value, night='2026-10-29'))
        page.locator('[data-fit-file]').set_input_files(wrong)
        expect(page.locator('[data-fit-status]')).to_contain_text('Not loaded')
        expect(page.locator('[data-fit-object]')).not_to_be_checked()
        for width in (1440, 390):
            page.set_viewport_size({'width': width, 'height': 1000})
            expect(page.locator('[data-fit-save]')).to_be_visible()
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert errors == []
        browser.close()
    build_epoch_page('2026-10-28', epoch_page[0])
    html = (root/'index-portable.html').read_text()
    assert 'aria-label="Fit SN &lt;test&gt; with Spectypus" checked' not in html
    assert sha256(epoch_page[2]) == before


def test_folder_save_history_cancellation_and_stale_page_guard(epoch_page):
    from playwright.sync_api import expect, sync_playwright
    root = browser_report(epoch_page)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(offline=True)
        page.goto((root/'index-portable.html').as_uri())
        page.locator('#spectypus-fitting > summary').click()
        # Exercise shipped JS against a folder API double. Native OS permission
        # dialogs are outside this automated test; downloads are tested above.
        page.evaluate('''() => {
          const initial = JSON.parse(document.getElementById('fit-selection-data').textContent);
          window.files = {'spectypus-selection-context.json': JSON.stringify(initial.context)};
          function directory(prefix = '') { return {
            async getFileHandle(name, options = {}) {
              const key = prefix + name;
              if (!(key in files) && !options.create) throw new DOMException('missing', 'NotFoundError');
              return {
                async getFile() { return {text: async () => files[key]}; },
                async createWritable() { let pending; return {
                  async write(value) { pending = value; },
                  async close() { files[key] = pending; }, async abort() {}
                }; }
              };
            },
            async getDirectoryHandle(name) { return directory(prefix + name + '/'); }
          }; }
          window.pickerMode = 'save';
          window.showDirectoryPicker = async () => {
            if (pickerMode === 'cancel') throw new DOMException('cancelled', 'AbortError');
            return directory();
          };
        }''')
        page.locator('[data-fit-object]').uncheck()
        page.locator('[data-fit-reason]').fill('private')
        page.evaluate("pickerMode = 'cancel'")
        page.locator('[data-fit-save]').click()
        expect(page.locator('[data-fit-status]')).to_contain_text('cancelled')
        assert not page.evaluate("'spectypus-selection.json' in files")
        page.evaluate("pickerMode = 'save'")
        page.locator('[data-fit-save]').click()
        expect(page.locator('[data-fit-status]')).to_contain_text('Saved for the next')
        first = page.evaluate("JSON.parse(files['spectypus-selection.json'])")
        assert first['objects'][0]['fit'] is False
        assert page.evaluate("Object.keys(files).filter(k => k.startsWith('spectypus-selection-revisions/')).length") == 1
        page.locator('[data-fit-object]').check()
        page.locator('[data-fit-save]').click()
        expect(page.locator('[data-fit-status]')).to_contain_text('Saved for the next')
        second = page.evaluate("JSON.parse(files['spectypus-selection.json'])")
        assert second['previous_revision'] == first['revision'] and second['objects'][0]['fit'] is True
        assert page.evaluate("Object.keys(files).filter(k => k.startsWith('spectypus-selection-revisions/')).length") == 2
        # A stale page must not overwrite a newer on-disk exclusion.
        page.evaluate('''() => {
          const current = JSON.parse(files['spectypus-selection.json']);
          current.revision = 'another-review'; current.objects[0].fit = false;
          files['spectypus-selection.json'] = JSON.stringify(current);
        }''')
        page.locator('[data-fit-save]').click()
        expect(page.locator('[data-fit-status]')).to_contain_text('Choices changed on disk')
        assert page.evaluate("JSON.parse(files['spectypus-selection.json']).objects[0].fit") is False
        # Folder identity is checked before any write.
        page.evaluate("files['spectypus-selection-context.json'] = '{}'")
        page.locator('[data-fit-save]').click()
        expect(page.locator('[data-fit-status]')).to_contain_text('Choose the EFOSpec nightly folder')
        browser.close()


def test_optional_redshift_details_preserve_precision_without_asserting_measurement(epoch_page):
    from playwright.sync_api import expect, sync_playwright
    # This is a synthetic ASCII input, not a measured astronomical spectrum.
    spectrum = epoch_page[2].with_suffix('.asci')
    spectrum.write_text('4000 1\n5000 2\n')
    root = browser_report(epoch_page)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(offline=True)
        page.goto((root/'index-portable.html').as_uri())
        page.locator('#spectypus-fitting > summary').click()
        page.evaluate('window.showDirectoryPicker = undefined')
        page.locator('[data-fit-z]').fill('0.023456789')
        page.locator('[data-fit-z-kind]').select_option('host_catalogue')
        expect(page.locator('[data-fit-z-host]')).to_be_visible()
        page.locator('[data-fit-z-source]').fill('NED catalogue record for the reviewed host')
        page.locator('[data-fit-z-host]').fill('Test host')
        page.get_by_text('Measurement details', exact=True).click()
        page.locator('[data-fit-z-uncertainty]').fill('0.000123')
        page.locator('[data-fit-z-frame]').fill('heliocentric')
        page.locator('[data-fit-z-method]').fill('Spectroscopic catalogue redshift')
        with page.expect_download() as downloaded:
            page.locator('[data-fit-save]').click()
        downloaded.value.save_as(root/'spectypus-selection.json')
        record = load(root, '2026-10-28')
        assert record['schema'] == 'efospec-spectypus-selection/2'
        fixed = record['objects'][0]['fixed_redshift']
        assert fixed['value'] == .023456789 and fixed['kind'] == 'user_input' and fixed['source_kind'] == 'host_catalogue'
        assert fixed['host_name'] == 'Test host' and fixed.get('host_confirmed') is not True
        assert fixed['uncertainty'] == .000123 and fixed['reference_frame'] == 'heliocentric'
        assert fixed['spectra'][0]['source_sha256'] == sha256(spectrum)
        page.locator('[data-fit-file]').set_input_files(root/'spectypus-selection.json')
        expect(page.locator('[data-fit-status]')).to_contain_text('Loaded saved choices')
        # A chosen fit parameter remains editable without measurement approval.
        page.locator('[data-fit-z]').fill('0.04')
        with page.expect_download() as downloaded:
            page.locator('[data-fit-save]').click()
        downloaded.value.save_as(root/'spectypus-selection.json')
        spectrum.write_text('4000 4\n5000 5\n')
        build_epoch_page('2026-10-28', epoch_page[0])
        page.reload()
        page.locator('#spectypus-fitting').evaluate('node => node.open = true')
        expect(page.locator('[data-fit-z]')).to_have_value('0.04')
        assert page.locator('[data-fit-z-confirm]').count() == 0
        for width in (1440, 390):
            page.set_viewport_size({'width': width, 'height': 1000})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        browser.close()


def test_zero_redshift_and_blank_redshift_downloads(epoch_page):
    from playwright.sync_api import expect, sync_playwright
    epoch_page[2].with_suffix('.asci').write_text('4000 1\n5000 2\n')
    root = browser_report(epoch_page)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(offline=True)
        page.goto((root/'index-portable.html').as_uri())
        page.locator('#spectypus-fitting > summary').click()
        page.evaluate('window.showDirectoryPicker = undefined')
        page.locator('[data-fit-z]').fill('0')
        page.locator('[data-fit-z-kind]').select_option('narrow_lines')
        page.locator('[data-fit-z-source]').fill('Synthetic line measurement')
        with page.expect_download() as downloaded:
            page.locator('[data-fit-save]').click()
        downloaded.value.save_as(root/'spectypus-selection.json')
        assert load(root, '2026-10-28')['objects'][0]['fixed_redshift']['value'] == 0
        page.locator('[data-fit-file]').set_input_files(root/'spectypus-selection.json')
        expect(page.locator('[data-fit-status]')).to_contain_text('Loaded saved choices')
        page.locator('[data-fit-z]').fill('')
        with page.expect_download() as downloaded:
            page.locator('[data-fit-save]').click()
        downloaded.value.save_as(root/'spectypus-selection.json')
        assert 'fixed_redshift' not in load(root, '2026-10-28')['objects'][0]
        browser.close()


def test_folder_manual_redshift_can_be_saved_after_spectrum_changes(epoch_page):
    from playwright.sync_api import expect, sync_playwright
    spectrum = epoch_page[2].with_suffix('.asci')
    spectrum.write_text('4000 1\n5000 2\n')
    root = browser_report(epoch_page)
    manifest = spectrum.parent.parent/'run.json'
    files = {path.relative_to(root).as_posix(): path.read_text()
             for path in (spectrum, manifest, root/'spectypus-selection-context.json')}
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(offline=True)
        page.goto((root/'index-portable.html').as_uri())
        page.locator('#spectypus-fitting > summary').click()
        page.evaluate('''files => {
          window.files = files;
          function directory(prefix = '') { return {
            async getFileHandle(name, options = {}) {
              const key = prefix + name;
              if (!(key in files) && !options.create) throw new DOMException('missing', 'NotFoundError');
              return {
                async getFile() { return {text: async () => files[key],
                  arrayBuffer: async () => new TextEncoder().encode(files[key]).buffer}; },
                async createWritable() { let pending; return {
                  async write(value) { pending = value; }, async close() { files[key] = pending; }, async abort() {}
                }; }
              };
            },
            async getDirectoryHandle(name) { return directory(prefix + name + '/'); }
          }; }
          window.showDirectoryPicker = async () => directory();
        }''', files)
        page.locator('[data-fit-z]').fill('0.035')
        page.locator('[data-fit-z-kind]').select_option('narrow_lines')
        page.locator('[data-fit-z-source]').fill('Test line record')
        page.locator('[data-fit-reviewer]').fill('Observer')
        page.locator('[data-fit-save]').click()
        expect(page.locator('[data-fit-status]')).to_contain_text('Saved for the next')
        saved = page.evaluate("JSON.parse(files['spectypus-selection.json'])")
        assert saved['objects'][0]['fixed_redshift']['value'] == .035
        page.evaluate("path => { files[path] += 'changed'; }", spectrum.relative_to(root).as_posix())
        page.locator('[data-fit-save]').click()
        expect(page.locator('[data-fit-status]')).to_contain_text('Saved for the next')
        assert page.evaluate("JSON.parse(files['spectypus-selection.json']).objects[0].fixed_redshift.value") == .035
        browser.close()


def test_entering_z_alone_saves_without_provenance_or_confirmation(epoch_page):
    from playwright.sync_api import sync_playwright
    epoch_page[2].with_suffix('.asci').write_text('4000 1\n5000 2\n')
    root = browser_report(epoch_page)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(offline=True)
        page.goto((root/'index-portable.html').as_uri())
        page.locator('#spectypus-fitting > summary').click()
        page.evaluate('window.showDirectoryPicker = undefined')
        page.locator('[data-fit-z]').fill('0.035')
        with page.expect_download(timeout=3000) as downloaded:
            page.locator('[data-fit-save]').click()
        downloaded.value.save_as(root/'spectypus-selection.json')
        selected = load(root, '2026-10-28')['objects'][0]['fixed_redshift']
        assert selected['value'] == .035 and selected['kind'] == 'user_input'
        assert selected.get('confirmed') is not True
        browser.close()
