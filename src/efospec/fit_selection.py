"""Nightly object choices for future Spectypus runs; no scientific mutations."""
import hashlib
from html import escape
import json
from pathlib import Path
import re

from .naming import source_order
from .fit_redshift import redshift_cells, spectrum_bindings, validate_redshift

SCHEMA = 'efospec-spectypus-selection/1'
REDSHIFT_SCHEMA = 'efospec-spectypus-selection/2'
FILENAME = 'spectypus-selection.json'
CONTEXT_FILE = 'spectypus-selection-context.json'


def context(root, night):
    return dict(schema=SCHEMA, night=night,
                root_id=hashlib.sha256(str(Path(root).resolve()).encode()).hexdigest())


def validate(data, expected):
    if (not isinstance(data, dict) or not isinstance(data.get('schema'), str)
            or data['schema'] not in {SCHEMA, REDSHIFT_SCHEMA}
            or any(data.get(k) != v for k, v in expected.items() if k != 'schema')
            or not isinstance(data.get('revision'), str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', data['revision'])
            or not isinstance(data.get('objects'), list)):
        raise ValueError('Invalid or wrong-night Spectypus fit selection')
    seen = set()
    for row in data['objects']:
        if not isinstance(row, dict):
            raise ValueError('Invalid Spectypus fit selection object')
        name = row.get('object_id')
        if (not isinstance(name, str) or not name or name != name.strip() or name in seen
                or type(row.get('fit')) is not bool or not isinstance(row.get('reason', ''), str)):
            raise ValueError('Invalid or repeated Spectypus fit selection object')
        seen.add(name)
        if row.get('fixed_redshift') is not None:
            if data['schema'] != REDSHIFT_SCHEMA:
                raise ValueError('Redshift inputs require Spectypus selection schema 2')
            validate_redshift(row['fixed_redshift'])
    return data


def load(root, night):
    path = Path(root) / FILENAME
    return validate(json.loads(path.read_text()), context(root, night)) if path.exists() else None


def render_selection(page, groups):
    """Embed saved choices and register the nightly folder for the offline picker.

    The user explicitly requested metadata controls in the nightly HTML. They
    change only this separate selection file, never extraction or job execution.
    """
    expected = context(page.root, page.night)
    saved = load(page.root, page.night)
    marker = page.root / CONTEXT_FILE
    if marker.exists():
        if json.loads(marker.read_text()) != expected:
            raise ValueError('Spectypus selection folder identity changed')
    else:
        marker.write_text(json.dumps(expected, indent=2) + '\n')
    names = sorted({str(row['object']).strip() for _, run in groups
                    for row in run.get('results', [])
                    if row.get('role') == 'science' and str(row.get('object', '')).strip()},
                   key=lambda name: source_order({'object': name}))
    choices = {row['object_id']: row for row in (saved or {}).get('objects', [])}
    bindings = spectrum_bindings(page.root, groups)
    rows = []
    for index, name in enumerate(names):
        choice = choices.get(name, {'fit': saved is None, 'reason': ''})
        checked = ' checked' if choice['fit'] else ''
        rows.append(f'<tr><td data-label="Object"><label for="fit-object-{index}">{escape(name)}</label></td>'
                    f'<td data-label="Fit"><input id="fit-object-{index}" type="checkbox" data-fit-object="{escape(name, quote=True)}"'
                    f' aria-label="Fit {escape(name, quote=True)} with Spectypus"{checked}></td>'
                    + redshift_cells(name, index, choice, bindings.get(name, []))
                    + f'<td data-label="Skip reason"><input type="text" data-fit-reason="{escape(name, quote=True)}"'
                    f' aria-label="Skip reason for {escape(name, quote=True)}"'
                    f' value="{escape(choice.get("reason", ""), quote=True)}" placeholder="Optional, e.g. private"></td></tr>')
    data = dict(context=expected, saved=saved, objects=names, folder=str(page.root), bindings=bindings,
                redshift_schema=REDSHIFT_SCHEMA)
    payload = json.dumps(data).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    script = (Path(__file__).parent / 'web/fit-selection.js').read_text()
    status = ('Saved choices at report generation. Load saved choices if another page has updated them.' if saved else
              'No saved selection yet. All displayed science objects are initially selected.')
    return ('''<details class="fit-selection" id="spectypus-fitting"><summary>Spectypus fitting choices</summary>
<p>Check objects to fit on the next Spectypus run. Uncheck private or unwanted objects, then save.
Choices apply to every spectrum of the exact object name in this observing night and survive new reductions.
After the first save, new object names remain unchecked until selected.</p>
<p>Enter <strong>Redshift z</strong> to choose the value for fitting, then save. All source and measurement
details are optional. Your chosen z overrides other supplied redshifts and carries across reductions of this night.
Blank z uses existing metadata, or free-z when none is known. Run Spectypus with <code>--mode auto</code>
for fixed-z where a value is supplied. Saving never starts fits.</p>
<div class="table-wrap"><table><thead><tr><th>Object</th><th>Fit</th><th>Redshift z</th><th>Source / notes (optional)</th><th>Skip reason</th></tr></thead><tbody>'''
            + ''.join(rows) + '''</tbody></table></div>
<p><label>Your name (optional) <input type="text" data-fit-reviewer aria-label="Redshift reviewer" placeholder="Optional"></label></p>
<p><button type="button" data-fit-save>Save fitting choices</button>
<button type="button" data-fit-load>Load saved choices</button>
<input type="file" data-fit-file accept=".json,application/json" hidden></p>
<p data-fit-status role="status" aria-live="polite">''' + escape(status) + '''</p>
<p class="caption">Choose the nightly EFOSpec folder when saving. If folder saving is unavailable,
replace <code>spectypus-selection.json</code> in <code>''' + escape(str(page.root)) + '''</code>
with the downloaded file before running Spectypus. A download alone does not apply the choices.
These controls do not remove spectra from this reduction report or change sharing permissions.</p>
<noscript>JavaScript is required to edit and save fitting choices.</noscript></details>
<style>.fit-selection{margin:18px 0;padding:14px;border:1px solid var(--line);border-radius:8px}
.fit-selection summary{cursor:pointer;color:var(--forest)}.fit-selection input[type=checkbox]{width:20px;height:20px}
.fit-selection input[type=text],.fit-selection input[type=number],.fit-selection select{box-sizing:border-box;width:100%;min-width:100px;font:inherit}
.fit-selection td{vertical-align:top}.fit-selection label{display:block}.fit-selection .z-confirm{display:flex;align-items:center;gap:6px;margin-top:8px}
.fit-selection label input{margin-bottom:6px}.fit-selection small{display:block;color:#a52a2a}.fit-selection select{max-width:100%}
.fit-selection td:nth-child(3){width:20%}.fit-selection td:nth-child(4){width:35%}
.fit-selection button{font:inherit;padding:8px 12px;margin:4px;border:1px solid var(--forest);border-radius:6px;cursor:pointer}
.fit-selection :focus-visible{outline:3px solid var(--forest);outline-offset:3px}
.fit-selection [data-fit-status]{font-weight:600}.fit-selection code{overflow-wrap:anywhere}
@media(max-width:800px){.fit-selection thead{display:none}.fit-selection table,.fit-selection tbody,.fit-selection tr,.fit-selection td{display:block;width:100%!important;box-sizing:border-box}
.fit-selection tr{margin-bottom:14px;border:1px solid var(--line);border-radius:8px}.fit-selection td::before{content:attr(data-label);display:block;font-weight:600;margin-bottom:4px}}</style>
<script type="application/json" id="fit-selection-data">''' + payload + '</script><script>' + script + '</script>')
