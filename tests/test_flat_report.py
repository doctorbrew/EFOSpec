from datetime import datetime, timezone
from playwright.sync_api import sync_playwright

from efospec.report_assets import report_names
from efospec.epoch_report import render_night
from test_epoch_report import epoch_page


def test_clock_names():
    stamp = datetime(2026, 12, 19, 13, 46, 56, 123456, tzinfo=timezone.utc)
    visible, archive = report_names(stamp, set())
    assert visible == 'NightlyLog_2026-12-19T13-46-56.html'
    assert archive == 'NightlyLog-2026-12-19T13-46-56.123456Z.html'
    assert report_names(stamp, {visible})[0].endswith('56.123456.html')
    assert report_names(stamp, {visible, archive})[1].endswith('56.123457Z.html')


def test_portable_only(epoch_page):
    project, root, product = epoch_page
    record = dict(night='2026-10-28', files={}, revision='revision-1', worker=str(project),
                  reduced_utc='2026-10-29T04:50:12Z', generated_utc='2026-12-19T13:46:56Z')
    content = render_night(record, {})
    assert b'report-assets/' not in content and b'2026-10-29T04:50:12Z' in content
    assert b'2026-12-19T13:46:56Z' in content and not (root/'index.html').exists()
    path = project/'copy.html'
    path.write_bytes(content)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        p = browser.new_page(offline=True)
        p.goto(path.as_uri())
        for width in (1440,390):
            p.set_viewport_size(dict(width=width,height=890))
            p.locator('#view-extraction').click()
            assert p.locator('.source-group img:visible').count() == 3
            assert p.evaluate('document.documentElement.scrollWidth <= innerWidth')
            with p.expect_download() as downloaded:
                p.locator('a[download="spectrum.fits"]').first.click()
            assert downloaded.value.path().read_bytes() == product.read_bytes()
        browser.close()


def test_inline_comparison(epoch_page,monkeypatch):
    project,root,_=epoch_page
    monkeypatch.setattr('efospec.iraf_report.comparison_section',lambda *args:'<p>Test comparison</p>')
    html=render_night(dict(night='2026-10-28',files={},revision='revision-1',worker=str(project),
                           reduced_utc='time',generated_utc='time'),{})
    assert b'Test comparison' in html and b'href="iraf-comparison.html"' not in html
    assert not (root/'iraf-comparison.html').exists()
