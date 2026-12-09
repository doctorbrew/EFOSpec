"""Compose the nightly report's selected spectrum panels without reducing data."""
import argparse
import base64
import hashlib
from html import escape
from html.parser import HTMLParser
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import textwrap


class SpectrumPanel(HTMLParser):
    """Read the first spectrum figure and warnings from one selected source card."""
    def __init__(self):
        super().__init__()
        self.title = []
        self.warnings = []
        self.image = None
        self.preview = None
        self.figure_count = 0
        self.in_figure = False
        self.in_heading = False
        self.in_warning = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'h3':
            self.in_heading = True
        if tag == 'p' and 'qc-status-bad' in attrs.get('class', '').split():
            self.in_warning = True
        if tag == 'figure':
            self.figure_count += 1
            self.in_figure = self.figure_count == 1
        if self.in_figure and tag == 'img':
            self.preview = attrs.get('src')
        if self.in_figure and tag == 'a' and 'download' in attrs:
            self.image = attrs.get('href')

    def handle_endtag(self, tag):
        if tag == 'h3': self.in_heading = False
        if tag == 'p': self.in_warning = False
        if tag == 'figure': self.in_figure = False

    def handle_data(self, value):
        if self.in_heading: self.title.append(value)
        if self.in_warning and self.figure_count == 0: self.warnings.append(value)


def selected_panels(entries):
    """Keep report ordering and missing-spectrum placeholders, including failures."""
    panels = []
    for _, html in sorted(entries, key=lambda item: item[0]):
        parser = SpectrumPanel()
        parser.feed(html)
        source = parser.image or parser.preview
        if source and not source.startswith('data:image/'):
            # Older download links may use the generic binary MIME type.
            if not source.startswith('data:application/octet-stream;base64,'):
                raise ValueError('collage requires embedded saved spectrum figures')
        panels.append(dict(title=''.join(parser.title), warnings=' '.join(dict.fromkeys(parser.warnings)),
                           image=source))
    return panels


def draw_collage(manifest_path):
    """Render saved raster panels with house typography; never read science arrays."""
    from PIL import Image
    from .figure_style import house_style, style, plain_tex
    import matplotlib.pyplot as plt
    import math

    payload = json.loads(Path(manifest_path).read_text())
    panels = payload['panels']
    if not panels:
        raise ValueError('no daily panels to plot')

    @house_style
    def draw():
        columns = min(3 if len(panels) > 6 else 2, len(panels))
        rows = math.ceil(len(panels) / columns)
        # Reserve enough physical space for complete warnings as well as images.
        wrapped = [textwrap.fill(p['warnings'], width=80) for p in panels]
        warning_lines = max((len(t.splitlines()) for t in wrapped), default=0)
        width, height = 13 * columns, rows * (7 + .25 * warning_lines)
        # Bound raster memory and keep the exported JPG below Pillow's safety limit.
        # Source axes are raster content; their original labelled scales are unchanged.
        scale = min(1., math.sqrt(65_000_000 / (width * height * 300 ** 2)))
        fig = plt.figure(figsize=(width * scale, height * scale))
        fig.suptitle(plain_tex('EFOSpec / Spectra collage / '+payload['night']), fontsize=22)
        grid = fig.add_gridspec(rows * 3, columns,
            height_ratios=[1.2, 6.8, .4 + .3 * warning_lines] * rows,
            left=.02, right=.98, bottom=.025, top=.97, hspace=.08, wspace=.10)
        for i, (panel, warning) in enumerate(zip(panels, wrapped)):
            row, col = divmod(i, columns)
            title_ax = fig.add_subplot(grid[row * 3, col])
            ax = fig.add_subplot(grid[row * 3 + 1, col])
            note_ax = fig.add_subplot(grid[row * 3 + 2, col])
            for item in (title_ax, ax, note_ax): item.set_axis_off()
            title_ax.text(.5, .3, plain_tex(textwrap.fill(panel['title'], width=48)),
                          ha='center', va='center', fontsize=20)
            if panel['image']:
                raw = base64.b64decode(panel['image'].split(',', 1)[1], validate=True)
                with Image.open(BytesIO(raw)) as im:
                    ax.imshow(im.convert('RGB'))
            else:
                ax.text(.5, .5, 'Spectrum unavailable', transform=ax.transAxes,
                        ha='center', va='center', fontsize=22)
            if warning:
                note_ax.text(.01, .98, plain_tex(warning),
                             color='xkcd:red', fontsize=10 if scale < 1 else 14, va='top')
        fig.text(.5, .005, 'Saved raster spectrum panels; original scales and warnings retained.',
                 ha='center', fontsize=16)
        try:
            style.savefig_light(fig, Path(manifest_path).with_suffix(''), dpi_pdf=300, dpi_jpg=300)
        finally:
            plt.close(fig)
    draw()


def render_daily_collage(page, revision, entries, *, plot_python=None):
    """Add an immutable, cached collage for exactly the selected report entries."""
    panels = selected_panels(entries)
    if not panels:
        return ''
    payload = dict(version=4, night=page.night, panels=panels,
                   source='Saved raster panels; no scientific reprocessing')
    serialized = json.dumps(payload, sort_keys=True)
    digest = hashlib.sha256(serialized.encode()).hexdigest()
    folder = Path(revision)/'collages'/digest
    manifest = folder/f'SpectraCollage_{page.night}.json'
    pdf, jpg = manifest.with_suffix('.pdf'), manifest.with_suffix('.jpg')
    try:
        if not (pdf.is_file() and jpg.is_file()):
            folder.mkdir(parents=True, exist_ok=True)
            manifest.write_text(serialized+'\n')
            env = dict(os.environ)
            env['PYTHONPATH'] = str(Path(__file__).resolve().parents[1]) + os.pathsep + env.get('PYTHONPATH', '')
            result = subprocess.run([plot_python or sys.executable, '-m',
                                     'efospec.nightly_collage', str(manifest)],
                                    capture_output=True, text=True, check=False, env=env)
            if result.returncode:
                raise RuntimeError(result.stderr.strip()[-2000:] or 'plot worker failed')
        if not (pdf.is_file() and jpg.is_file()):
            raise RuntimeError('plot worker did not produce both PDF and JPG')
    except (OSError, RuntimeError) as error:
        page.warnings.append('Daily spectrum collage unavailable: '+str(error))
        return '<p class="qc-status-bad">Daily spectrum collage unavailable; individual panels remain below.</p>'
    downloads = ' · '.join([page.download(pdf, 'Collage PDF'), page.download(jpg, 'Collage JPG (300 dpi)')])
    return ('<details class="daily-collage"><summary>All spectra from '+escape(page.night)
            +' — one collage</summary><p>'+downloads+'</p>'
            '<p class="caption">Composed from saved spectrum images with their original scales. '
            'Missing spectra and calibration warnings remain explicit; this is a raster composite.</p>'
            +page.figure(jpg, 'Daily spectrum collage / '+page.night, full_width=True)+'</details>')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    draw_collage(parser.parse_args().manifest)
