"""Presentation metadata for the nightly log. No science associations are inferred here."""
from html import escape
from pathlib import Path


def plot_attrs(target, kind):
    """Keep the original object identifier, independent of headings and filenames."""
    return f'data-source="{escape(str(target), quote=True)}" data-view="{kind}"'


def view_bar():
    views = [('overview', 'Reduction Overview'), ('extraction', 'Extraction'),
             ('spectra', 'Spectra'), ('acquisition', 'Acquisition'),
             ('atmosphere', 'Telluric checks'), ('host', 'Host lines · 2D host search'),
             ('qc', 'QC'), ('lightcurve', 'Light curves'), ('downloads', 'Downloads')]
    buttons = ''.join(
        f'<button type="button" role="tab" id="view-{key}" data-mode="{key}" '
        f'aria-controls="night-content">{label}</button>' for key, label in views)
    return ('<div class="view-bar" hidden><div role="tablist" aria-label="Plot views">'
            + buttons + '</div><select aria-label="Jump to target"></select></div>')


def asset(name):
    return (Path(__file__).parent / 'web' / ('plot-views.' + name)).read_text()
