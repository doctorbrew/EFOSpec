"""Daily collages preserve exactly the report's selected evidence."""
import base64
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from efospec.nightly_collage import selected_panels, render_daily_collage, draw_collage
from efospec.epoch_report import EpochPage


def card(name='SN test', image=True):
    buffer = BytesIO()
    Image.new('RGB', (160, 90), 'white').save(buffer, format='JPEG')
    source = 'data:application/octet-stream;base64,'+base64.b64encode(buffer.getvalue()).decode()
    figure = '<a download="spectrum.jpg" href="'+source+'">Save</a>' if image else 'Spectrum unavailable'
    return ('<article><h3>'+name+'</h3><p class="qc-status-bad">Flux unvalidated</p>'
            '<figure>'+figure+'</figure><figure><img src="wrong-trace.png"></figure>'
            '<p class="qc-status-bad">Unrelated light-curve warning</p></article>')


def test_selection_keeps_order_warnings_and_failed_exposures():
    panels = selected_panels([((2,), card('SN later')), ((1,), card('AT earlier', False))])
    assert [p['title'] for p in panels] == ['AT earlier', 'SN later']
    assert panels[0]['image'] is None
    assert panels[1]['image'].startswith('data:application/octet-stream;')
    assert all(p['warnings'] == 'Flux unvalidated' for p in panels)


def test_cache_changes_when_selection_changes(tmp_path, monkeypatch):
    calls = []
    def worker(args, **kwargs):
        manifest = Path(args[-1]); calls.append(manifest)
        manifest.with_suffix('.pdf').write_bytes(b'PDF')
        Image.new('RGB', (160,90)).save(manifest.with_suffix('.jpg'))
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr('efospec.nightly_collage.subprocess.run', worker)
    root = tmp_path/'2026-12-08'/'efospec'; root.mkdir(parents=True)
    page = EpochPage(root); revision = root/'nightly/revision'
    entries = [((1,), card())]
    html = render_daily_collage(page, revision, entries)
    original = calls[0].read_bytes()
    assert 'Collage PDF' in html and '2026-12-08' in html
    render_daily_collage(page, revision, entries)
    assert len(calls) == 1
    render_daily_collage(page, revision, [((1,), card(image=False))])
    assert len(calls) == 2 and calls[0] != calls[1]
    assert calls[0].read_bytes() == original


def test_worker_failure_is_visible(tmp_path, monkeypatch):
    monkeypatch.setattr('efospec.nightly_collage.subprocess.run', lambda *a, **k:
                        SimpleNamespace(returncode=1, stderr='LaTeX unavailable'))
    page = EpochPage(tmp_path)
    html = render_daily_collage(page, tmp_path/'revision', [((1,), card())])
    assert 'unavailable' in html and 'LaTeX unavailable' in page.warnings[0]
    assert render_daily_collage(page, tmp_path/'revision', []) == ''


def test_render_exports_pair_without_changing_sources(tmp_path):
    manifest = tmp_path/'SpectraCollage_2026-12-08.json'
    payload = dict(night='2026-12-08', panels=selected_panels([((1,), card('SN A_1')), ((2,), card(image=False))]))
    manifest.write_text(json.dumps(payload))
    before = manifest.read_bytes()
    draw_collage(manifest)
    assert manifest.with_suffix('.pdf').stat().st_size > 100
    with Image.open(manifest.with_suffix('.jpg')) as im:
        assert im.info['dpi'] == (300, 300)
    assert manifest.read_bytes() == before
