"""Read-only nightly reports assembled from one epoch's saved evidence."""
import argparse
import base64
from collections import Counter
from datetime import date
from html import escape
import json
import math
from io import BytesIO
from pathlib import Path
from .paths import efospec_root
from .trace_geometry import central_alternative

from .inventory import sha256
from .naming import source_order
from .report import CSS
from .spectral_review import diagnostics, centroid
from .plot_views import plot_attrs, view_bar, asset
from .review_handoff import failure_reason, recovery_advice, review_url, review_command


def _text(value):
    return escape(str(value))


def _unvalidated(status):
    return any(word in str(status).lower() for word in
               ('fail', 'unvalidated', 'unsupported', 'unavailable', 'missing', 'unknown'))


def _table(headings, rows):
    return ('<div class="table-wrap"><table><thead><tr>'
            + ''.join('<th>'+_text(h)+'</th>' for h in headings)
            + '</tr></thead><tbody>'
            + ''.join('<tr>'+''.join('<td>'+str(c)+'</td>' for c in row)+'</tr>' for row in rows)
            + '</tbody></table></div>')


class EpochPage:
    def __init__(self, root):
        self.root = root.resolve()
        self.night = self.root.parent.name if self.root.name in ("efospec", "efosc") else self.root.name
        self.warnings = []
        self.images = 0

    def read(self, path):
        if not path.exists():
            return {}
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError) as exc:
            self.warnings.append(f'{path.name}: {exc}')
            return {}

    def data(self, path, mime):
        # Embed only this date's saved artifacts, including relocated products.
        path.resolve().relative_to(self.root)
        return 'data:'+mime+';base64,'+base64.b64encode(path.read_bytes()).decode('ascii')

    def download(self, path, label, *, filename=None):
        if not path.is_file():
            return ''
        mime = {'.json':'application/json', '.csv':'text/csv', '.asci':'text/plain',
                '.log':'text/plain', '.pdf':'application/pdf', '.html':'text/html'}.get(path.suffix, 'application/octet-stream')
        return f'<a download="{_text(filename or path.name)}" href="{self.data(path, mime)}">{_text(label)}</a>'

    def wavelength_summary(self, row, product):
        from .wavelength_review import verified_files
        check = row.get('oxygen_review')
        if not check:
            return ''
        sky = row.get('sky_flexure', {}).get('applied_shift_angstrom')
        fields = ['Sky unshifted' if sky is None else f'Sky applied {sky:+.2f} Å']
        for band in check['bands']:
            label = 'O₂ '+band['band'][-1]
            if 'delta_angstrom' in band:
                fields.append(f"{label} residual {band['delta_angstrom']:+.2f} ± {band['sigma_angstrom']:.2f} Å")
            else:
                fields.append(label+' unavailable')
        if not check['bands']:
            fields.append('O₂ unavailable')
        prefix = Path(product).stem
        for path, _ in verified_files(row, product):
            label = ('O₂ measurements' if path.suffix == '.json' else
                     f"Trial only {check['trial']['delta_angstrom']:+.2f} Å (FITS)")
            fields.append(self.download(path, label, filename=prefix+'_'+path.name))
        return '<p class="caption">'+' · '.join(fields)+'</p>'

    def figure(self, path, title, *, full_width=False, aspect_ratio=None):
        if not path or not path.is_file():
            return self.empty_figure(title,'figure unavailable')
        self.images += 1
        # Small web previews retain the existing figure layout and styling.
        # Publication PDF/JPG files are read-only and remain at full resolution.
        from PIL import Image
        path.resolve().relative_to(self.root)
        with Image.open(path) as source:
            preview = source.convert('RGB')
            preview.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            encoded = BytesIO()
            preview.save(encoded, format='JPEG', quality=85, optimize=True)
        url = 'data:image/jpeg;base64,'+base64.b64encode(encoded.getvalue()).decode('ascii')
        css_class = 'plot full-width' if full_width else 'plot'
        button_class = 'enlarge fixed-ratio' if aspect_ratio is not None else 'enlarge'
        sizing = f' style="aspect-ratio:{aspect_ratio:g}"' if aspect_ratio is not None else ''
        return (f'<figure class="{css_class}"><figcaption>{_text(title)}</figcaption>'
                f'<button class="{button_class}"{sizing} type="button" aria-label="Enlarge {_text(title)}">'
                f'<img loading="lazy" width="{preview.width}" height="{preview.height}" src="{url}" alt="{_text(title)}"></button>'
                + self.download(path, "Save figure").replace(
                    '<a ', '<a class="save-figure" data-inline-download ', 1) + "</figure>")

    def empty_figure(self, title, reason):
        return ('<figure class="plot"><figcaption>'+_text(title)+'</figcaption>'
                '<div class="placeholder">'+_text(reason)+'</div></figure>')

    def lightcurve(self, target):
        from .lightcurves import panel
        return panel(self, target)

    def failure_cards(self, run_dir, item, title):
        from .failure_profiles import load_failure_profile
        saved=load_failure_profile(run_dir,item.get('path',''))
        folder,preview=saved if saved else (None,{})
        cards=[self.empty_figure(title+' / Extracted spectrum','No extracted spectrum')]
        for kind,label in [('traces','2D spectrum before and after sky subtraction'),('profiles','Spatial profile before subtraction')]:
            cards.append(self.figure(folder/(kind+'.png') if folder else None,title+' / '+label))
        caption='<p class="caption">'+_text(preview['caption'])+'</p>' if preview.get('caption') else ''
        return '<div class="plots">'+''.join(cards)+'</div>'+caption

    def failure_notice(self, run_dir, item):
        from .review_handoff import issue_updates
        update=next((u for u in issue_updates(run_dir) if u['raw']==item.get('path')),None)
        raw = Path(item.get('path', '')).name
        launch = (f'<button type="button" class="review-launch" data-review-url="{_text(review_url(run_dir, raw))}">Open in EFOSpec GUI</button>'
                  if raw else '')
        log = self.download(Path(item['traceback']), 'Error log') if item.get('traceback') else ''
        current=('<p class="qc-status-bad"><strong>Latest retry:</strong> '+_text(update['summary'])+'</p>'
                 if update else '')
        return (current+'<p class="qc-status-bad">'+('Original attempt — ' if update else '')+_text(item.get('code', 'Reduction failed'))
                +': '+_text(failure_reason(item))+'</p>'
                +'<p>'+ ' · '.join(filter(None, [launch, log]))+'</p>'
                +('<details class="review-help"><summary>Review steps</summary><p class="launch-status" role="status"></p>'
                   '<ul><li>'+_text(recovery_advice(item))+'</li><li>Run on the reduction computer</li></ul><pre>'
                   +_text(review_command(run_dir, raw))+'</pre></details>' if raw else ''))

    def exposure_time(self, result, frames):
        raw = Path(result.get('raw', result.get('path', ''))).name
        seconds = result.get('exptime_s', frames.get(raw, {}).get('metadata', {}).get('EXPTIME'))
        try:
            seconds = float(seconds)
            if not math.isfinite(seconds) or seconds < 0:return ''
        except (ValueError, TypeError):return ''
        return f' · {seconds:g} s'

    def spectra(self, run_dir, run, *, id_prefix='spectrum', entries=False, original_run=None):
        def numbered(group):
            records = run.get(group, [])
            if original_run is None:
                return enumerate(records)
            return ((i, record) for i, record in enumerate(original_run.get(group, []))
                    if record in records)
        from .telluric_products import selected_pairs,overlay_record,status_text
        pairs=selected_pairs(run_dir)
        records = [self.read(p) for p in sorted((run_dir/'style-preview').glob('FitSpectrum_*.json'))]
        frames = {Path(f['path']).name: f for f in self.read(run_dir.parent/'observing-log.json').get('frames', [])}
        sections = []; section_order = []
        for i, result in sorted(numbered('results'), key=lambda item: source_order(item[1])):
            product = run_dir/'products'/Path(result.get('product', '')).name
            digest = sha256(product) if product.is_file() else None
            matches = [r for r in records if digest and any(
                Path(p).name == product.name and h == digest for p, h in r.get('input_sha256', {}).items())]
            record = matches[-1] if matches else {}
            outputs = [run_dir/'style-preview'/Path(p).name for p in record.get('outputs', [])]
            pair=pairs.get(product.name);telluric_notice=''
            if pair:
                overlay=overlay_record(pair)
                if overlay:
                    record=overlay;outputs=[Path(p) for p in overlay['outputs']]
                else:
                    telluric_notice='<p class="qc-status-bad">Before/after telluric plot has not been generated.</p>'
                telluric_notice+='<p class="qc-status-bad">'+_text(status_text(pair))+'</p>'
                telluric_notice+='<p class="caption">Both reductions use the same flux scale. Shaded atmospheric regions are withheld from the corrected product.</p>'
            title = ' · '.join(filter(None, [result.get('object', 'Unknown'), result.get('grism'), result.get('slit')]))
            title += self.exposure_time(result, frames)
            cards = []
            for prefix, name in [('FitSpectrum_', 'Spectrum'), ('FitTrace_', '2D spectrum before and after sky subtraction'), ('FitSpatialProfile_', 'Spatial profile')]:
                figure_paths = [p for p in outputs if p.name.startswith(prefix)]
                if prefix == 'FitSpectrum_' and not pair and product.is_file():
                    from .report_display import display_figures
                    figure_paths = [Path(p) for p in display_figures(self,'spectrum',product,
                        {str(p):None for p in figure_paths})]
                images = [p for p in figure_paths if p.suffix == '.jpg']
                cards.append(self.figure(images[0] if len(images) == 1 else None, title+' / '+name))
            downloads = ' · '.join(filter(None, [self.download(product, 'FITS'), self.download(product.with_suffix('.asci'), 'ASCII')]))
            if pair:
                downloads=' · '.join(self.download(Path(pair[key]),label,
                    filename=Path(pair[key]).stem+suffix+Path(pair[key]).suffix)
                    for key,label,suffix in [('uncorrected_product','Before telluric FITS','_before_telluric'),
                        ('uncorrected_ascii','Before telluric ASCII','_before_telluric'),
                        ('product','After telluric FITS','_after_telluric'),('ascii','After telluric ASCII','_after_telluric')])
            notes, issues = [], []
            if run.get('slit_trace'):
                pixel = result['target']['median_trace_trimmed_pixel']
                issues.append(f"Reviewed {run['slit_trace']} extraction at trimmed pixel {pixel:.1f}. Residual galaxy light possible")
                notes.append('The original extraction is preserved in the earlier nightly log.')
            recovery = result.get('processing', {}).get('background_fit', {}).get('automatic_recovery')
            if recovery:
                issues.append('Automatic background recovery; review required')
                notes.append(recovery.get('warning', 'Default background fitting failed; a bounded two-sided polynomial retry succeeded. Source identity, host subtraction and absolute flux remain unvalidated.'))
            if run.get('method') == 'native_raw_calibration_manual_recovery':
                issues.append('Manual background recovery; absolute flux and host subtraction remain unvalidated')
                notes.append('Explicit two-sided background refitted on native pixels; original attempts remain in the archive.')
                if run.get('validation_policy') == 'full-spectrum':
                    notes.append('Wavelength acceptance: full-spectrum sky correlation and regional checks; 6363 Angstrom is not independently certified.')
                elif run.get('validation_policy') == 'two-anchor':
                    notes.append('Wavelength acceptance: 5577/6300 anchors; 6363 Angstrom is diagnostic only.')
            if result.get('date_obs'):
                notes.append(str(result['date_obs'])+' UTC')
            target = result.get('target', {})
            visual = target.get('identity', {}).get('method') == 'operator_visual'
            if visual:
                notes.append('C'+str(target['identity']['candidate'])+' identified visually by operator')
            elif target.get('association') not in {'historical_aperture', 'operator_selected'}:
                notes.append('Target identity unverified: the extracted trace has not been independently matched to the named target.')
                issues.append('Target identity unverified')
                alternative = central_alternative(target)
                if alternative:
                    issues.append(alternative)
            aperture_review = target.get('aperture_review', {})
            if aperture_review.get('status') == 'operator_confirmed':
                notes.append(str(aperture_review['candidate'])+' aperture confirmed by operator')
            if result.get('status') == 'PROVISIONAL':
                warning = result.get('flux_warning') or 'Provisional: wavelength unvalidated'
                issues.append(warning)
                notes.append(warning)
                if result.get('interpretation'):
                    notes.append(result['interpretation'])
            elif result.get('flux_warning'):
                issues.append('Flux calibration warning')
                notes.append(result['flux_warning'])
            standard_wave=result.get('sensitivity',{}).get('standard_wavelength_status',{})
            if (result.get('role')=='science' and standard_wave.get('status')=='unvalidated'
                    and not standard_wave.get('warnings')):
                issues.append('Response standard wavelength unvalidated')
                notes.append('Response standard wavelength warning: the response standard retains unvalidated arc wavelengths; no sky correction was applied.')
            for prefix, warnings in [
                    ('Wavelength warning', result.get('sky_flexure', {}).get('warnings', [])),
                    ('Response standard wavelength warning', result.get('sensitivity', {}).get(
                        'standard_wavelength_status', {}).get('warnings', []) if result.get('role') == 'science' else [])]:
                if warnings:
                    issues.append(prefix+'s')
                notes.extend(prefix+': '+warning['message'] for warning in warnings)
            log = ('<details class="reduction-log"><summary>Reduction Log</summary><ul>'
                   + ''.join('<li>'+_text(note)+'</li>' for note in dict.fromkeys(notes))
                   + '</ul></details>') if notes else ''
            notice = ('<p class="qc-status-bad">'+_text('; '.join(issues))+
                      '. See Reduction Log.</p>') if issues else ''
            section_order.append(source_order(result))
            sections.append(f'<article class="exposure" {plot_attrs(result.get("object", "Unknown"), "extraction")} id="{_text(id_prefix)}-{i}"><h3>{_text(title)}</h3>'
                f'<p class="caption">{downloads}</p>'
                +self.wavelength_summary(result, product)+notice+log+telluric_notice+
                diagnostics(self, result.get('object', ''), product)+
                ''.join(self.failure_notice(run_dir,e) for e in run.get('errors',[]) if e.get('path')==result.get('raw'))+
                f'<div class="plots">{"".join(cards)}</div>'+self.lightcurve(result.get("object", ""))+'</article>')
        for i, result in numbered('review_counts'):
            for path,digest in result['product_sha256'].items():
                if sha256(Path(path))!=digest:raise ValueError('review counts changed')
            plots=Path(result['product']).parent.parent/'plots'
            title=' · '.join(filter(None, [result['object'], result['setup']['grism'], result['setup'].get('filter'), result['setup'].get('slit'), 'Review counts']))
            title += self.exposure_time(result, frames)
            links=' · '.join([self.download(Path(result['product']),'Counts FITS'),self.download(Path(result['ascii']),'Counts ASCII')])
            section_order.append(source_order(result))
            pending=result.get('pending_checks', ['Wavelength validation failed; unshifted arc wavelengths, no flux calibration.'])
            if run.get('method') == 'native_raw_calibration_manual_recovery':
                pending = ['Manual background refit · wavelength unresolved · no flux or telluric calibration', *pending]
            from .review_handoff import failures, counts_delivery_status
            handoff=next((item for item in failures(run) if item.get('path')==result['raw']), None)
            sections.append(f'<article class="exposure" {plot_attrs(result.get("object", "Unknown"), "extraction")} id="{_text(id_prefix)}-counts-{i}"><h3>'+_text(title)+'</h3>'
                '<p class="qc-status-bad">'+_text(counts_delivery_status(result,run))+'.</p>'
                + ('<details class="qc-unvalidated"><summary>Pending checks</summary><ul>'
                   + ''.join('<li class="qc-status-bad">'+_text(check)+'</li>' for check in pending)+'</ul></details>' if pending else '')
                +(self.failure_notice(run_dir,handoff) if handoff else '')
                +self.wavelength_summary(result, Path(result['product']))
                +'<p>'+links+'</p><div class="plots">'+''.join(self.figure(plots/(kind+'.png'),title+' / '+kind)
                    for kind in ('counts','traces','profiles'))+'</div>'+self.lightcurve(result.get('object',''))+'</article>')
        for group in ('errors', 'skipped'):
            for i, item in sorted(numbered(group), key=lambda pair: source_order(pair[1])):
                if item.get('path') in {r.get('raw') for r in run.get('results',[])+run.get('review_counts',[])}:
                    continue  # The actual extracted spectrum and its failure notice are already above.
                if any(previous.get('path')==item.get('path') for previous in (original_run or run).get(group,[])[:i]):continue
                setup = item.get('setup', {})
                title = ' · '.join(filter(None, [item.get('object', 'Unknown'), setup.get('grism'),
                                                setup.get('filter'), setup.get('slit')]))
                title += self.exposure_time(item, frames)
                section_order.append(source_order(item))
                sections.append(f'<article class="exposure" {plot_attrs(item.get("object", "Unknown"), "extraction")} id="{_text(id_prefix)}-{group}-{i}">'
                    f'<h3>{_text(title)}</h3>'+self.failure_notice(run_dir, item)
                    +self.failure_cards(run_dir,item,title)+self.lightcurve(item.get('object',''))
                    +'<p class="caption">'+_text(Path(item.get('path', '')).name)+'</p></article>')
        ordered=sorted(zip(section_order, sections), key=lambda pair: pair[0])
        if entries:return ordered
        return ''.join(html for _, html in ordered) or '<p>No spectra recorded in this revision.</p>'

    def observations(self, revision, run, provisional=None, redshifts=None, manuals=(), retained=()):
        outcomes = {}
        for j, (_, saved) in enumerate(retained):
            for group in ('results', 'review_counts', 'errors', 'skipped'):
                for i, result in enumerate(saved.get(group, [])):
                    raw = Path(result.get('raw', result.get('path', ''))).name
                    if raw in outcomes:
                        continue
                    kind = 'counts' if group == 'review_counts' else group
                    suffix = f'-{i}' if group == 'results' else f'-{kind}-{i}'
                    label = {'results': 'Spectrum', 'errors': 'Failed', 'skipped': 'Unsupported'}.get(group)
                    if group == 'review_counts':
                        from .review_handoff import counts_delivery_status
                        label = counts_delivery_status(result, saved)
                    if result.get('status') == 'PROVISIONAL':
                        label = ('Provisional flux; off-night standard' if result.get('flux_policy') == 'provisional_offnight_standard'
                                 else 'Provisional flux; wavelength unvalidated')
                    css = ' class="qc-status-bad"' if group != 'results' or result.get('status') == 'PROVISIONAL' else ''
                    outcomes[raw] = f'<a{css} href="#retained-{j}-spectrum{suffix}">{_text(label)} ↓</a>'
        for group, label in [('results', 'Spectrum'), ('errors', 'Failed'), ('skipped', 'Unsupported')]:
            for i, result in enumerate(run.get(group, [])):
                raw = Path(result.get('raw', result.get('path', ''))).name
                if group!='results' and raw in outcomes:continue
                reason = {'sky_flexure_unreliable':'Sky-line check', 'source_selection_required':'Choose source',
                          'background_support_required':'Review background',
                          'native_calibration_not_implemented':'Calibration route unavailable',
                          'unsupported_setup':'Unsupported setup'}.get(result.get('code'), label)
                outcomes[raw] = f'<a href="#spectrum-{i}">Spectrum ↓</a>' if group == 'results' else f'<a class="qc-status-bad" href="#spectrum-{group}-{i}">{_text(reason)} ↓</a>'
        for standard in run.get('standards', []):
            raw = Path(standard['frame']['path']).name
            outcomes.setdefault(raw, 'Standard counts; response unvalidated')
        for i,result in enumerate(run.get('review_counts',[])):
            raw = Path(result['raw']).name
            from .review_handoff import counts_delivery_status
            label=counts_delivery_status(result,run)
            outcomes[raw] = f'<a class="qc-status-bad" href="#spectrum-counts-{i}">{_text(label)} ↓</a>'
        for i,result in enumerate((provisional or {}).get('results',[])):
            outcomes[Path(result['raw']).name]=f'<a class="qc-status-bad" href="#rescue-spectrum-{i}">Provisional flux; wavelength unvalidated ↓</a>'
        for j,(_,manual) in enumerate(manuals):
            for i,result in enumerate(manual['results']):
                raw=Path(result['raw']).name
                if manual.get('slit_trace'):
                    outcomes[raw]=f'<a href="#manual-{j}-spectrum-{i}">Reviewed {_text(manual["slit_trace"])} spectrum ↓</a>'
                    continue
                if manual.get('method') == 'backup_offnight_flux':
                    outcomes[raw]=f'<a class="qc-status-bad" href="#backup-{j}-spectrum-{i}">Provisional flux; off-night standard ↓</a>'
                    continue
                outcomes[raw]=f'<a href="#manual-{j}-spectrum-{i}">Manual flux recovery (review) ↓</a><br>Original attempt: '+outcomes.get(raw,'')
            for i,result in enumerate(manual.get('review_counts',[])):
                raw=Path(result['raw']).name
                outcomes[raw]=f'<a class="qc-status-bad" href="#manual-{j}-spectrum-counts-{i}">New review counts; wavelength unresolved ↓</a><br>Original attempt: '+outcomes.get(raw,'')
        rows = []
        for frame in sorted(self.read(revision/'observing-log.json').get('frames', []), key=source_order):
            if frame.get('role') not in {'science', 'standard_candidate'} or 'duplicate_of' in frame:
                continue
            h, setup = frame['metadata'], frame['setup']
            raw = Path(frame['path']).name
            start = str(h.get('DATE-OBS', '')).replace('T', ' ')
            try:
                seconds = round(float(h.get('EXPTIME') or 0))
            except (ValueError, TypeError, OverflowError):
                seconds = h.get('EXPTIME', 'Unknown')
            from .redshift_report import redshift_cells
            cells=redshift_cells((redshifts or {}).get(raw),standard=frame['role']=='standard_candidate',
                                 previous_revision=raw in getattr(self,'previous_redshift_raws',set()))
            if frame['role']!='standard_candidate':
                from .typing_report import record_raw, ned_cell
                annotation=next((r for r in getattr(self,'typing_annotations',{}).values() if record_raw(r)==raw),None)
                if annotation:
                    catalogue_value=ned_cell(annotation)
                    if catalogue_value is not None:cells[0]=catalogue_value
            target = _text(h.get('OBJECT', ''))
            rows.append([target, _text(start),
                'Standard' if frame['role'] == 'standard_candidate' else 'Science',
                _text(setup.get('grism', ''))+' / '+_text(setup.get('filter', '')),
                _text(setup.get('slit', '')), _text(seconds),
                outcomes.get(raw, 'No saved reduction'),*cells])
        note = {
            'not_run':'Host search not run.',
            'partial_current':'Host results cover unchanged exposures only. Recovered spectra need a new line search.',
            'previous_revision':'Host measurements from the earlier reduction are excluded.'
        }.get(getattr(self,'redshift_status',None), '')
        return (_table(['Target', 'UTC start', 'Role', 'Setup', 'Slit', 'Seconds', 'Result', 'z (NED)', 'z (Host Emission)'], rows)
                + ('<p class="caption">'+_text(note)+'</p>' if note else ''))

    def problems(self, run, run_dir=None):
        from .review_handoff import failures
        groups = {}
        for item in failures(run):
            code = item.get('code', 'unknown')
            groups.setdefault(code, []).append(item)
        rows = []
        for code, items in groups.items():
            names = Counter(x.get('object', 'Unknown') for x in sorted(items, key=source_order))
            targets = ', '.join(k+(f' ×{v}' if v > 1 else '') for k, v in names.items())
            detail = {'sky_flexure_unreliable':'Sky lines did not pass the flexure checks.',
                'source_selection_required':'Multiple traces; target selection needs review.',
                'background_support_required':'Insufficient clean two-sided background; inspect the saved trace geometry.',
                'wavelength_validation_failed':'Science sky-line validation failed; any review counts retain unshifted arc wavelengths.',
                'unsupported_setup':'The selected reduction route does not support the recorded setup.'}.get(code, items[0].get('reason', items[0].get('error', code)))
            rows.append([_text(code), len(items), _text(targets), _text(detail)])
        content=_table(['Issue', 'Exposures', 'Targets', 'Meaning'], rows) if rows else '<p>No recorded reduction failures.</p>'
        if run_dir is not None:
            from .review_handoff import issue_updates
            updates=issue_updates(run_dir)
            if updates:
                latest=''.join('<p class="qc-status-bad"><strong>'+_text(u['object'])+
                    ' — latest retry:</strong> '+_text(u['summary'])+'</p>' for u in updates)
                content=latest+'<h3>Original nightly attempts</h3>'+content
        if run_dir is not None:
            if run.get('flux_calibration') == 'same-night':
                from .sky_quality import explained_sky_failure
                for item in run.get('errors', []):
                    content+='<p class="qc-status-bad">'+_text(item.get('object','Exposure')+': '+explained_sky_failure(item))+'</p>'
                    if item.get('traceback'):
                        content += '<p>'+self.download(Path(item['traceback']),
                            str(item.get('object','Exposure'))+' failure log')+'</p>'
                    if item.get('diagnostics',{}).get('review_file'):
                        content+='<p>'+self.download(Path(item['diagnostics']['review_file']),'Sky-line measurements')+'</p>'
                for item in run.get('review_counts_errors',[]):
                    content+='<p class="qc-status-bad">'+_text(item['object']+' review extraction: '+item['error'])+'</p>'
                content += '<p>'+self.download(run_dir/'run.json','Response and extraction details')+'</p>'
            content+=self.wavelength_checks(run_dir)
            readiness=run_dir/'setup-checks.json'
            if readiness.exists():
                content+='<p>'+self.download(readiness,'Calibration checks')+'</p>'
        return content

    def wavelength_checks(self, run_dir):
        content=''
        records=[(path,self.read(path)) for path in (run_dir/'checks').glob('*/check.json')]
        for path,check in sorted(records,key=lambda item:source_order({
                'object':item[1].get('metadata',{}).get('object',''), 'path':str(item[0])})):
            title=check.get('metadata',{}).get('object',path.parent.name)+' / '+path.parent.name
            status=check.get('status','unknown')
            line=check.get('line_check',{})
            reason=', '.join(line.get('failed_gates',[])) or (
                'Anchor checks passed' if status=='passed' else 'Wavelength correction is not validated')
            if status=='passed' and 'held_out_6363_pass' in line and line['held_out_6363_pass'] is not True:
                status='anchors passed; 6363 check unvalidated'
            comparison=check.get('correlation',{})
            description=('PypeIt correlation: '+str(comparison.get('status','not recorded'))
                +'; comparison only, not an applied correction.')
            css=' class="qc-unvalidated"' if _unvalidated(status) else ''
            content+='<details'+css+'><summary>'+_text(title)+' — '+_text(status)+'</summary>'
            content+='<p>'+_text(reason)+'. '+_text(description)+'</p>'
            content+=self.figure(path.parent/'wavelength.png',title+' / wavelength checks')
            content+='<p>'+self.download(path,'Fit measurements')+'</p></details>'
        return content

    def qc(self, revision, run, retained=()):
        packets = {}
        # Current QC wins; retained original packets supply reviewed experiments.
        for folder in [self.root/'QC', revision/'QC']:
            for path in sorted(folder.glob('*/review.json')):
                review = self.read(path)
                if review.get('raw_name'):
                    packets[review['raw_name']] = (path.parent, review)
        current = {Path(e.get('path', '')).name for e in run.get('errors', [])}
        current.update(Path(r['raw']).name for r in run.get('results', []) if r.get('target',{}).get('reviewed_source'))
        host_status = self.read(revision/'host-review.json')
        host_notice = ''
        if host_status.get('status') in {'partial', 'failed'}:
            host_notice = '<details class="qc-unvalidated"><summary>Host and redshift analysis incomplete</summary><p>'
            host_notice += _text(' · '.join(host_status.get('errors', [])).replace(str(self.root)+'/', '')) + '</p></details>'
        sections, backgrounds = [], []
        for raw, (folder, review) in sorted(packets.items(), key=lambda item: source_order(item[1][1])):
            if raw not in current:
                continue
            title = review.get('object', raw)
            historical = Path(review.get('parent_run', '')).resolve() != (revision/'reduction').resolve()
            geometry = 'Historical candidate IDs · earlier reduction' if historical else 'Current candidate IDs'
            original = self.root/'QC'/Path(raw).stem
            cards, acquisitions = [], []
            for suffix, label in [('science', '2D Spectrum'), ('traces', 'Sky-subtracted 2D spectrum'),
                                  ('profiles', 'Spatial Profile and Trace Identification'),
                                  ('acquisition-1', 'Acquisition 1'), ('acquisition-2', 'Acquisition 2')]:
                matches = sorted(folder.glob(f'FitQC_*_{suffix}.jpg'))
                display=self.read(self.root/'QC/acquisition-display-current.json') if suffix.startswith('acquisition-') else {}
                replacement=display.get('figures',{}).get(raw,{}).get(suffix)
                if replacement and display.get('parent_manifest_sha256')==sha256(revision/'reduction/run.json'):
                    image=Path(replacement['path']);image.resolve().relative_to(self.root.resolve())
                    if sha256(image)!=replacement['sha256']:raise ValueError('Acquisition display changed')
                    matches=[image]
                if matches:
                    ratio = 5/3 if suffix in ('science','traces') else None
                    group = acquisitions if suffix.startswith('acquisition-') else cards
                    group.append(self.figure(matches[0], title+' / '+label,
                                             full_width=suffix=='profiles', aspect_ratio=ratio))
            candidates = ', '.join(f'C{c.get("number", i+1)}: x={c.get("anchor_raw_x", c.get("raw_spatial_pixel", 0)):.2f}'
                                   for i, c in enumerate(review.get('candidates', [])))
            profile_info = self.read(folder/'profile-display.json')
            summed = profile_info.get('profile_statistic', '').startswith('sum ')
            notes = []
            if candidates:
                notes.append('Raw detector pixels · '+candidates)
            if profile_info.get('layout') == 'three wavelength panels; before subtraction only':
                notes.append('Three equal air-wavelength intervals. Sums before subtraction with saved sky model where available.')
            else:
                notes.append('Summed electrons after sky subtraction.' if summed else
                             'Median electrons including sky. No fitted background.')
                if profile_info.get('background_source'):
                    notes.append('Earlier two-sided PypeIt fit for profiles only.')
                if profile_info.get('profile_background_x_limits'):
                    notes.append('Profiles stop at the fitted limits. Markers may lie outside them.')
                notes.append('Q2 and Q3 span the middle two quarters along y. See legend for raw rows.')
            sections.append((source_order(review), f'<article class="exposure" {plot_attrs(title, "qc")}><h3>{_text(title)}</h3>'
                f'<p class="caption">{_text(raw)} · {geometry} · Identity {_text(review.get("identity", "unverified").lower())}</p>'
                '<details><summary>Trace and profile details</summary><ul>'
                + ''.join('<li>'+_text(note)+'</li>' for note in notes) + '</ul>'
                + self.download(folder/'profile-display.json', 'Profile settings') + '</details>'
                + f'<div class="qc-plots">{"".join(cards)}</div></article>'))
            # An explicit current review supersedes old candidate drawings.
            # Keep historical evidence accessible without presenting its rejected
            # markers as the current source geometry.
            error=next((e for e in run.get('errors', []) if Path(e.get('path','')).name==raw),None)
            if error:
                from .failure_profiles import load_failure_profile
                selected=load_failure_profile(revision/'reduction',error['path'])
                if selected and selected[1].get('selection'):
                    selected_folder,display=selected
                    current_profile=(f'<article class="exposure" {plot_attrs(title, "qc")}><h3>{_text(title)}</h3>'
                        '<p class="caption">Current reviewed aperture geometry.</p>'
                        '<div class="qc-plots">'+self.figure(selected_folder/'profiles.png',
                            title+' / Reviewed spatial profile',full_width=True)+'</div>'
                        '<p class="caption">'+_text(display.get('caption',''))+'</p></article>')
                    order,older=sections[-1]
                    sections[-1]=(order,current_profile+'<details><summary>Earlier candidate diagnostics (superseded)</summary>'
                                  +older+'</details>')
            if acquisitions:
                sections.append((source_order(review),
                    f'<article class="exposure" {plot_attrs(title, "acquisition")}><h3>{_text(title)} / Acquisition</h3>'
                    f'<p class="caption">{_text(raw)} · {geometry}</p>'+
                    centroid(self, title)+f'<div class="qc-plots">{"".join(acquisitions)}</div></article>'))
            # Discover saved polynomial experiments; never invent a global C3 recipe.
            rows, background_cards, experiments = [], [], {}
            for path in sorted(set(original.glob('*/background.json')) | set(folder.glob('*/background.json'))):
                result, recipe = self.read(path), self.read(path.parent/'recipe.json')
                if not recipe or recipe.get('input_sha256', {}).get('raw') != review.get('input_sha256', {}).get('raw'):
                    continue
                key = json.dumps([recipe.get('objects'), recipe.get('sky')], sort_keys=True)
                # Named later revisions supersede an identical recipe; retain other choices.
                experiments[key] = (path, result, recipe)
            for path, result, recipe in experiments.values():
                obj = recipe['objects'][0];sky = recipe['sky']
                bands = ', '.join(f'[{a:g}, {b:g})' for a, b in sky.get('include', []))
                rows.append([_text(obj['label']), f'{obj["spat"]:.2f}', _text(sky.get('degree')),
                    _text(bands), f'{100*result.get("valid_spectrum_fraction", 0):.1f}%'])
                if sky.get('degree') == 2:
                    for image in path.parent.glob('FitQC_*_polynomial-background.jpg'):
                        background_cards.append(self.figure(image, title+' / Quadratic background'))
            if rows:
                for image in original.glob('FitQC_*background-order.jpg'):
                    background_cards.insert(0, self.figure(image, title+' / Polynomial order comparison'))
                backgrounds.append(f'<article class="exposure" {plot_attrs(title, "qc")}><h3>{_text(title)}</h3>'
                    '<p class="note">Provisional source selection for this exposure only. Background-subtracted counts; no flux calibration or verified host separation.</p>'
                    + _table(['Candidate', 'Raw x', 'Degree', 'Background x bands', 'Valid spectrum'], rows)
                    + '<div class="qc-plots">'+''.join(background_cards)+'</div></article>')
        from .catalogue_report import catalogue_qc
        sections.extend(catalogue_qc(self, run, retained))
        from .spectral_checks_report import cosmic_check_cards
        host_notice += cosmic_check_cards(self, run, retained)
        from .report_evidence import background_evidence
        return (host_notice+self.trace_geometry_review(revision)+''.join(html for _, html in sorted(sections, key=lambda item:item[0])) or '<p>No potential-host or redshift evidence is available for this revision.</p>',
                background_evidence(run)+''.join(backgrounds)+self.local_background_checks(revision,run))

    def trace_geometry_review(self, revision):
        """Render an explicitly selected, hash-bound diagnostic revision."""
        pointer=self.read(self.root/'QC/trace-geometry-current.json')
        if not pointer or not pointer.get('enabled', False):return ''
        manifest=revision/'reduction/run.json'
        if pointer.get('parent_manifest_sha256')!=sha256(manifest):return ''
        directory=(self.root/pointer['directory']).resolve()
        directory.relative_to(self.root.resolve())
        audit=directory/'audit.json'
        if not audit.is_file() or sha256(audit)!=pointer.get('audit_sha256'):
            self.warnings.append('Trace geometry review changed; not displayed')
            return ''
        sections=[]
        for target in self.read(audit):
            name=target['object'];folder=directory/name;rows=[];cards=[]
            for candidate in target['candidates']:
                check=candidate['calibrated_pixel_check']
                rows.append([f'C{candidate["candidate"]}',f'{candidate["raw_x"]:.2f}',
                    f'{check["positive_bins"]} / {len(check["bins"])}',
                    'Persistent local peak; identity unverified' if check['accepted'] else 'Not supported as a persistent trace'])
            for filename,digest in target.get('figures',{}).items():
                image=folder/filename
                if image.is_file() and sha256(image)==digest:
                    cards.append(self.figure(image,name+' / '+filename.removesuffix('.jpg').split('_')[-1]))
                else:self.warnings.append(name+': trace review figure changed')
            sections.append(f'<article class="exposure" {plot_attrs(name, "qc")}><h3>'+_text(name)+' / Trace geometry review</h3>'
                '<ul class="caption"><li>Historical IDs and 4 px FWHM.</li>'
                '<li>Local contrast S/N ≥3 in at least three of six spectral sections.</li>'
                '<li>Identity and slit centring unverified.</li></ul>'
                +_table(['Historical candidate','Raw x','Positive sections','Evidence'],rows)
                +'<p class="caption">C1 solid · C2 dashed · C3 dash-dot</p>'
                +'<div class="qc-plots">'+''.join(cards)+'</div></article>')
            error=next((e for e in self.read(manifest).get('errors',[]) if e.get('object')==name),None)
            if error:
                from .failure_profiles import load_failure_profile
                selected=load_failure_profile(revision/'reduction',error['path'])
                if selected and selected[1].get('selection'):
                    sections[-1]='<details><summary>'+_text(name)+' / Earlier trace geometry checks</summary>'+sections[-1]+'</details>'
        return ''.join(sections)

    def local_background_checks(self, revision, run):
        """Keep geometry-only checks separate from extraction/identity claims."""
        manifest=revision/'reduction/run.json'
        if not manifest.is_file():return ''
        digest=sha256(manifest)
        raw_hashes={Path(r.get('raw',r.get('path',''))).name:
                    r.get('raw_sha256',r.get('diagnostics',{}).get('raw_sha256'))
                    for r in run.get('results',[])+run.get('errors',[])}
        sections=[];seen=set()
        for path in sorted((self.root/'QC').glob('local-background-*/local-background.json'),reverse=True):
            record=self.read(path)
            if record.get('night')!=self.night or record.get('parent_manifest_sha256')!=digest:continue
            for target in record.get('targets',[]):
                expected_raw=raw_hashes.get(target.get('raw_name'))
                if not expected_raw or target.get('input_sha256',{}).get('raw')!=expected_raw:continue
                if target['raw_name'] in seen:continue
                seen.add(target['raw_name'])
                name=target['object'];directory=path.parent/name
                directory.resolve().relative_to(self.root)
                rows=[]
                for case in target.get('cases',[]):
                    bands=', '.join(f'[{a}, {b})' for a,b in case.get('midrow_bands',[])) or 'Unavailable'
                    status=(('Fits expanded window' if case.get('expanded_window') else 'Fits saved window') if case['status']=='geometry_pass' else 'Insufficient two-sided space')
                    rows.append([f'C{case["candidate"]}',f'{case["raw_x"]:.2f}',case.get('selection',{}).get('actual_width_spatial_pixels',case['width_pixels']),
                                 _text(bands),status])
                figures=[];extractions=[];downloads=[]
                for case in target.get('cases',[]):
                    for trial in case.get('extractions',[]):
                        if trial['status']=='extracted_unverified':
                            result=trial['results'][0];fit=result['processing']['background_fit']
                            extractions.append([f'C{case["candidate"]}',trial['degree'],'Extracted · identity unverified',
                                f'{100*result["valid_flux_fraction"]:.1f}%',str(fit['minimum_side_samples'])])
                            recipe_path=path.parent/trial['recipe'];trial_dir=recipe_path.with_suffix('')
                            sidecar=self.read(trial_dir/'qa/local-background-figure.json')
                            saved=list((trial_dir/'native').glob('*_images.npz'))
                            if len(saved)==1 and sidecar.get('images_sha256')==sha256(saved[0]):
                                for filename,digest_image in sidecar.get('figures',{}).items():
                                    image=trial_dir/'qa'/Path(filename).name
                                    if image.is_file() and sha256(image)==digest_image:
                                        figures.append(self.figure(image,f'{name} / C{case["candidate"]}, degree {trial["degree"]}'))
                            product=trial_dir/'products'/Path(result['product']).name
                            downloads.append(self.download(product,f'C{case["candidate"]} degree {trial["degree"]} FITS'))
                        else:
                            extractions.append([f'C{case["candidate"]}',trial['degree'],_text(trial.get('error','Failed')),'—','—'])
                for filename,expected in target.get('figures',{}).items():
                    image=directory/Path(filename).name
                    if not image.is_file() or sha256(image)!=expected:
                        self.warnings.append(f'{name}: local-background figure is missing or changed')
                        continue
                    figures.append(self.figure(image,name+' / Local background geometry'))
                note=('Geometry checks only; test widths are spatial pixels. No new extraction or default change.'
                      if record.get('mode')=='geometry_preflight' else
                      'PypeIt extraction trials; source identities remain unverified. See trial record for failures.')
                sections.append(f'<article class="exposure" {plot_attrs(name, "qc")}><h3>{_text(name)} · Bounded background</h3>'
                    f'<p class="note">{note} Neighbour exclusions use the saved candidates and requested source guard.</p>'
                    +_table(['Candidate','Raw x','Pixels per side','Bands at middle row','Geometry'],rows)
                    +(_table(['Candidate','Degree','Extraction','Valid flux bins','Minimum accepted / side'],extractions) if extractions else '')
                    +'<div class="qc-plots">'+''.join(figures)+'</div>'
                    +'<p>'+' · '.join(filter(None,downloads+[self.download(path,'Trial record')]))+'</p></article>')
        return ''.join(sections)

    def calibrations(self, revision=None):
        rows, seen = [], set()
        paths=sorted((self.root/'calibrations').glob('*/run.json'))
        selected=self.read(revision/'night.json').get('native_calibrations') if revision else None
        if selected:
            selected_path=Path(selected).resolve()/'run.json'
            paths=[selected_path]+[p for p in paths if p.resolve()!=selected_path]
        for path in paths:
            for group in self.read(path).get('groups', []):
                if not group.get('id') or not group.get('setup'):
                    continue
                if group['id'] in seen:
                    continue
                seen.add(group['id']);s = group.get('setup', {})
                wave = group.get('wave_qa', [])
                rms = ', '.join(f'{w["held_out_rms_pixel"]:.3f}' for w in wave if 'held_out_rms_pixel' in w)
                status=group.get('status','unknown').replace('_',' ')
                if any(w.get('independent_science_validation') is False for w in wave):
                    status += '; science unvalidated'
                label=_text(status)
                if _unvalidated(status):label='<span class="qc-status-bad">'+label+'</span>'
                rows.append([_text(s.get('grism', '')), _text(s.get('filter', '')), _text(s.get('slit', '')),
                             label, rms or '—'])
        validations = sorted((self.root/'archive/native-validation').glob('*/validation.json'))
        note = ''
        if validations:
            v = self.read(validations[-1]);counts = Counter(x.get('status', 'unknown') for x in v.get('results', []))
            note = '<p class="caption">Latest retained native diagnostic: '+_text(', '.join(f'{n} {k.replace("_", " ")}' for k, n in counts.items()))
            note += f'; {len(v.get("errors", []))} failed checks in the earlier run.</p>'
        historical = (_table(['Grism', 'Filter', 'Slit', 'Recorded status', 'Held-out RMS (px)'], rows)+note
                      if rows else '<p>No retained native calibration groups.</p>')
        if not revision:
            return historical
        run = self.read(revision/'reduction/run.json')
        if run.get('flux_calibration') != 'same-night':
            return historical
        from .report_evidence import calibration_overview, response_status
        responses = []
        for entry in run.get('standards', []):
            frame, fit = entry['frame'], entry['fit']
            setup = frame['setup']; response = fit.get('response')
            download = 'No fitted response'
            if response:
                path = Path(response['path'])
                if sha256(path) != response['sha256']:
                    raise ValueError('daily response changed since reduction')
                download = self.download(path, 'Response FITS')
            responses.append([_text(frame['metadata']['OBJECT']), _text(frame['metadata']['DATE-OBS']),
                _text(setup['grism']+' / '+setup['filter']+' / '+setup['slit']),
                response_status(fit), download])
        associations = [[_text(r['object']), _text(r['sensitivity'].get('standard_name','')),
                         _text(Path(r['sensitivity']['standard_raw']).name)] for r in run.get('results', [])]
        current = calibration_overview(run)
        from .telluric_products import selected_pairs,status_text
        pairs=selected_pairs(revision/'reduction')
        if pairs:
            current+='<h3>Paired telluric reductions</h3><p>The response scope below describes the original reduction. '
            current+='The Spectra section also retains separate atmospheric corrections with both downloads and overlaid curves.</p>'
            current+=_table(['Transient','Corrected bands','Transfer status'],[
                [_text(r['object']),_text(', '.join(pairs[Path(r['product']).name]['bands'])),
                 '<span class="qc-status-bad">'+_text(status_text(pairs[Path(r['product']).name]))+'</span>']
                for r in sorted(run['results'],key=source_order) if Path(r['product']).name in pairs])
            current+='<p>'+self.download(Path(next(iter(pairs.values()))['manifest']),'Telluric fits and transfer checks')+'</p>'
        current += (_table(['Standard','UTC start','Setup','Status','Download'],responses)
                    if responses else '<p>No contemporary response was built; see failed exposures.</p>')
        current += _table(['Spectrum','Reference standard','Observed standard exposure'], associations)
        current += ('<p>'+str(len(run.get('held_out',[])))+' held-out exposure transfers · '
                    +str(len(run.get('held_out_errors',[])))+' failed</p>')
        transfers=[]
        for check in run.get('held_out',[]):
            setup=check['setup'];ratio=check.get('median_ratio')
            bands='; '.join(f'{b["band_air_angstrom"][0]}–{b["band_air_angstrom"][1]} Å: {b["median_ratio"]:.3f}'
                           for b in check.get('continuum_bands',[]) if b.get('median_ratio') is not None)
            transfers.append([_text(setup['grism']+' / '+setup['filter']+' / '+setup['slit']),
                _text(Path(check['training_raw']).name),_text(Path(check['raw']).name),
                'Unavailable' if ratio is None else f'{ratio:.3f}',_text(bands)])
        if transfers:
            current+='<h3>Independent-exposure response checks</h3><p>Recovered / reference flux · internal repeatability only</p>'
            current+=_table(['Setup','Response exposure','Test exposure','Median ratio','Continuum bands'],transfers)
        return current+historical

    def archive(self, revision):
        paths=[p for p in (self.root/'nightly').glob('*/reduction/run.json')
               if p.parent.parent != revision and (p.parent/'products').is_dir()
               and not (p.parent.parent/'retained-dependency.json').exists()]
        rows = []
        for path in sorted(paths):
            run = self.read(path)
            if not any(k in run for k in ['results', 'errors', 'skipped']):
                continue
            label=(str(path.parent.relative_to(self.root)) if path.is_relative_to(self.root)
                   else 'Retained legacy layout: '+str(path.parent.relative_to(self.root.parent)))
            rows.append([_text(label), len(run.get('results', [])),
                         len(run.get('errors', [])), len(run.get('skipped', []))])
        return _table(['Retained reduction', 'Spectra', 'Failed', 'Unsupported'], rows) if rows else '<p>No earlier reductions.</p>'

    def archive_folders_and_logs(self, revision):
        current = revision.relative_to(self.root)
        content = '<p>Latest reduction · <code>'+_text(str(current))+'</code></p>'
        downloads = [self.download(p, p.name) for p in sorted((revision/'logs').glob('*.log'))]
        content += '<details><summary>Download logs</summary>'
        content += ('<ul>'+''.join('<li>'+d+'</li>' for d in downloads if d)+'</ul>'
                    if any(downloads) else '<p>No saved logs.</p>')
        content += '</details>'
        if getattr(self, 'documentation_root', None) is not None:
            from .manual_report import reduction_manuals
            content += reduction_manuals(self, revision, self.documentation_root)
        return content


SCRIPT = """
document.querySelectorAll('.review-launch').forEach(button => button.addEventListener('click', () => {
  const help = button.closest('.exposure').querySelector('.review-help');
  help.open = true;
  help.querySelector('.launch-status').textContent = 'Desktop launch requested. If no window appears, use the command below.';
  // Keep the log in place even when the embedding viewer rejects custom protocols.
  let bridge = document.getElementById('desktop-launch-bridge');
  if (!bridge) {
    bridge = document.createElement('iframe'); bridge.id = 'desktop-launch-bridge';
    bridge.hidden = true; bridge.title = 'Desktop application launch'; document.body.appendChild(bridge);
  }
  bridge.src = button.dataset.reviewUrl;
}));
const dialog = document.querySelector('dialog');
document.querySelectorAll('.enlarge').forEach(button => button.addEventListener('click', () => {
  const source = button.querySelector('img');
  dialog.querySelector('img').src = source.src;
  dialog.querySelector('img').alt = source.alt;
  const saved = button.closest("figure").querySelector("a[download]");
  dialog.querySelector(".figure-download").replaceChildren(saved.cloneNode(true));
  dialog.showModal();
}));
dialog.querySelector('button').addEventListener('click', () => dialog.close());
dialog.addEventListener('click', event => { if(event.target === dialog) dialog.close(); });
"""


EPOCH_CSS = """
    main{max-width:1480px}.tabs{display:flex;flex-wrap:wrap;gap:8px;margin:20px 0}.tabs a{padding:7px 12px;border:1px solid var(--line);border-radius:5px;text-decoration:none;background:var(--panel)}
    .target>h2{margin-bottom:18px}.exposure{margin:24px 0 32px}.exposure~.exposure{border-top:1px solid #bcc5b8;padding-top:28px}
    .review-launch{font:inherit;color:var(--forest);background:var(--panel);border:1px solid var(--line);border-radius:5px;padding:7px 12px;cursor:pointer}.review-help pre{white-space:pre-wrap;overflow-wrap:anywhere}.qc-plots{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
    #archive code{overflow-wrap:anywhere}
    .host-review table{table-layout:fixed;white-space:normal}.host-review th,.host-review td{overflow-wrap:anywhere;padding:8px}
    .qc-plots>.full-width{grid-column:1 / -1}
    .enlarge{display:block;padding:0;border:0;background:transparent;width:100%;cursor:zoom-in}.enlarge:focus-visible{outline:3px solid var(--forest)}
    .enlarge.fixed-ratio{background:white}.enlarge.fixed-ratio img{width:100%;height:100%;object-fit:contain}
    .save-figure{display:inline-flex;align-items:center;margin:12px 14px 14px;padding:8px 14px;border:1px solid var(--forest);border-radius:8px;background:var(--panel);color:var(--forest);font:inherit;line-height:1.3;text-decoration:none}
    .save-figure:hover{background:#eef0e8}.save-figure:focus-visible{outline:3px solid var(--forest);outline-offset:3px}
    .plots .plot-image{aspect-ratio:auto}td{white-space:normal}dialog{max-width:95vw;max-height:95vh;padding:10px;border:1px solid var(--line);border-radius:8px}dialog img{display:block;max-width:100%;height:auto}dialog button{position:sticky;top:0;padding:10px 18px;cursor:pointer}dialog::backdrop{background:#172c43bb}
    @media(max-width:800px){.plots{grid-template-columns:1fr;overflow:visible}.qc-plots{grid-template-columns:1fr}.plot{min-width:0}h1{font-size:30px}.intro{display:block}}
    """


def reduction_summary(run, manuals=(), rescue=None):
    """Count current exposure products, without recounting superseded attempts."""
    products={r.get('raw',str(i)):r for i,r in enumerate(run.get('results',[]))}
    recovered=set()
    for _,manual in manuals:
        for row in manual.get('results',[]):
            products[row['raw']]=row;recovered.add(row['raw'])
    provisional=set()
    for row in (rescue or {}).get('results',[]):
        if row['raw'] not in products:
            products[row['raw']]=row;provisional.add(row['raw'])
    science=sum(r.get('role')=='science' for r in products.values())
    standards=sum(r.get('role')=='standard_candidate' for r in products.values())
    parts=[]
    if science:
        label=f'{science} science spectra'
        count=sum(products[k].get('role')=='science' for k in recovered)
        if count:label+=f' ({count} manually recovered)'
        parts.append(label)
    if standards:parts.append(f'{standards} standard spectra')
    if not parts:parts.append(f'{len(products)} spectra')
    counts={r['raw']:r for source in [run]+[m for _,m in manuals]
            for r in source.get('review_counts',[]) if r['raw'] not in products}
    standard_review=sum(r.get('role')=='standard_candidate' for r in counts.values())
    if standard_review:parts.append(f'{standard_review} standards need review')
    other_review=len(counts)-standard_review
    if other_review:parts.append(f'{other_review} count spectra need review')
    failed={e.get('path') for e in run.get('errors',[]) if e.get('path') not in products and e.get('path') not in counts}
    if failed:parts.append(f'{len(failed)} failed exposures')
    provisional.update(k for k,r in products.items() if r.get('status')=='PROVISIONAL')
    if provisional:parts.append(f'{len(provisional)} provisional spectra')
    if run.get('skipped'):parts.append(f"{len(run['skipped'])} unsupported exposures")
    return ' · '.join(parts)


def render_night(record, files):
    """Render the verified selection once, before committing any observer files."""
    from .night_records import verify
    verify(record, files)
    return build_epoch_page(record['night'], record['worker'], worker=record)


def build_epoch_page(night, project_root='.', *, revision_dir=None, worker=None):
    """Rebuild presentation only; saved science products and recipes stay unchanged."""
    if date.fromisoformat(night).isoformat() != night:
        raise ValueError('observing date must be YYYY-MM-DD')
    if not worker and revision_dir is None and (Path(project_root)/'runs'/night/'QC/metadata/current.json').is_file():
        from .night_workflow import run_flat
        return run_flat(project_root,night,stage='report',options={})
    root = efospec_root(project_root, night)
    # Only an explicitly selected historical revision may use the old layout.
    # Default commands always read/write the efospec namespace.
    if revision_dir is not None:
        selected = Path(revision_dir).resolve()
        legacy = root.parent
        if any(selected.is_relative_to(legacy/sub) for sub in ('nightly', 'QC')):
            root = legacy
        elif selected.is_relative_to(legacy/'efosc'):
            root = legacy/'efosc'
    page = EpochPage(root)
    if worker:
        page.generation = worker.get('generation')
        page.science_selection = worker.get('science_selection',page.generation)
        page.withheld = worker.get('optional_failures',{})
    page.documentation_root = Path(project_root).resolve()
    if revision_dir is None:
        pointer = page.read(root/'nightly/current.json')
        revision = (root/'nightly'/pointer.get('revision', '')).resolve()
        if pointer.get('night') != night or revision.parent != root/'nightly':
            raise ValueError('invalid dated revision pointer')
        destination = root/'index.html'
    else:
        revision=Path(revision_dir).resolve()
        if not any(revision.is_relative_to(root/sub) for sub in ('nightly','QC')):
            raise ValueError('review revision must belong to this observing night')
        destination=revision/'index.html'
    state = page.read(revision/'night.json')
    if worker and revision.name != worker['revision']:
        raise ValueError('Worker selection changed before rendering')
    if state.get('night') != night:
        raise ValueError('workflow belongs to a different observing date')
    run = page.read(revision/'reduction/run.json')
    rescue=None;rescue_path=None
    pointer_path=root/'rescue/current.json'
    if pointer_path.exists():
        pointer=page.read(pointer_path);rescue_path=(root/pointer['path']).resolve()
        if not rescue_path.is_relative_to(root/'rescue') or pointer.get('night')!=night:
            raise ValueError('invalid provisional rescue pointer')
        if sha256(rescue_path/'run.json')!=pointer['run_sha256']:
            raise ValueError('provisional rescue manifest changed')
        candidate=page.read(rescue_path/'run.json')
        parent_manifest=revision/'reduction/run.json'
        if parent_manifest.is_file() and candidate.get('parent_sha256')==sha256(parent_manifest):
            if candidate.get('wavelength_policy')!='provisional_arc_only' or candidate.get('night')!=night:
                raise ValueError('invalid provisional rescue policy')
            from .rescue import rescue_candidates
            failures=rescue_candidates(run, include_pending_red=candidate.get('include_pending_red',False),
                                      include_standards=candidate.get('include_standards',False))
            for result in candidate['results']:
                if result.get('status')!='PROVISIONAL' or result['raw'] not in failures or result.get('wavelength_validated') is not False:
                    raise ValueError('rescue result cannot replace an accepted product')
                for path,digest in result['product_sha256'].items():
                    if sha256(Path(path))!=digest:raise ValueError('provisional product changed')
            rescue=candidate
    from .typing_report import records_for_run, HOST_CSS
    page.typing_run = revision/'reduction'
    page.typing_annotations = records_for_run(page.typing_run) if (page.typing_run/'typing-metadata.json').exists() else {}
    from .redshift_report import load_redshifts,retained_redshifts,redshift_section
    from .manual_recovery_report import selected_manual_recoveries
    manuals=selected_manual_recoveries(revision/'reduction')
    from .retained_reductions import retained_reductions, save_report_products
    retained=retained_reductions(page,revision,run)
    redshifts=load_redshifts(page,revision/'reduction',rescue_path if rescue else None,manuals=[p for p,_ in manuals])
    redshifts=retained_redshifts(page,retained,redshifts)
    for job in getattr(page,'withheld',{}):
        if job.startswith('host/'):
            redshifts.pop(job.split('/',1)[1],None)
    from .redshift_refinement import apply_refinements
    redshifts=apply_refinements(page,redshifts)
    from .slit_review_report import apply_slit_reviews
    run, reviewed, redshifts = apply_slit_reviews(revision, run, redshifts)
    manuals = [*manuals, *reviewed]
    page.redshift_records=redshifts
    qc_run = dict(run, results=run.get('results', []) + [r for _, m in reviewed for r in m['results']])
    qc, background = page.qc(revision, qc_run, retained)
    from .spectral_checks_report import spectral_check_cards
    diagnostic_runs=retained+manuals+([(rescue_path,rescue)] if rescue else [])
    qc += spectral_check_cards(page, run, diagnostic_runs)
    if rescue:
        audit=page.read(rescue_path/'verification.json')
        if audit and (audit.get('run_sha256')!=sha256(rescue_path/'run.json') or audit.get('status')!='passed'):
            raise ValueError('current rescue needs a matching product audit')
        geometry=[]
        for item in sorted(audit.get('spectra',[]),key=source_order):
            sides=item.get('background_gap_from_aperture_edge_pixels')
            if not sides:continue
            gaps=[f"{s['median_gap']:.1f} (range {s['minimum_gap']:.1f}–{s['maximum_gap']:.1f})" for s in sides]
            geometry.append([_text(item['object']),*gaps,item['background_minimum_side_samples']])
        if geometry:
            retained_background=background
            background='<h3>Provisional backgrounds</h3><ul class="caption">'
            background+='<li>Gap from aperture edge to nearest sampled pixel centre.</li>'
            background+='<li>Two-sided bands may include extended host light. Host separation unvalidated.</li></ul>'
            background+=_table(['Target','Left gap (pixels)','Right gap (pixels)','Minimum retained pixels per side'],geometry)
            background+='<p>'+page.download(rescue_path/'verification.json','Provisional product and background audit')+'</p>'
            background+='<h3>Other retained background diagnostics</h3>'+retained_background
    # Catalogue cards contain their exposure-bound line evidence.
    remaining={k:v for k,v in redshifts.items() if k not in getattr(page,'embedded_redshift_raws',set())}
    qc+=redshift_section(page,remaining,include_intro=False)
    titles = [('observations', 'Observing log'), ('spectra', 'Spectra'), ('issues', 'Issues'),
              ('qc', 'Potential Host and Redshift'), ('background', 'Background'), ('calibrations', 'Calibrations'),
              ('archive', 'Reduction Archive')]
    calibration_content=page.calibrations(revision)
    native=revision/'native-validation'
    if (native/'validation.json').exists():
        calibration_content+='<h3>Contemporary raw-calibration checks</h3><p>Native masters · archive-calibrated spectra unchanged.</p>'
        calibration_content+=page.download(native/'validation.json','Native validation record')
        calibration_content+=page.wavelength_checks(native)
    recovered={x['raw'] for _,m in manuals for x in m.get('results',[])}
    flux_available=recovered|{x['raw'] for x in (rescue or {}).get('results',[])}
    display_run=dict(run,errors=[x for x in run.get('errors',[]) if x.get('path') not in flux_available],
                     review_counts=[x for x in run.get('review_counts',[]) if x['raw'] not in flux_available])
    spectrum_entries=page.spectra(revision/'reduction',display_run,entries=True,original_run=run)
    spectra=''
    if flux_available:
        historical=dict(run,results=[],skipped=[],errors=[x for x in run.get('errors',[]) if x.get('path') in flux_available],
                        review_counts=[x for x in run.get('review_counts',[]) if x['raw'] in flux_available])
        spectra+='<details><summary>Superseded attempts and review counts</summary>'+page.spectra(revision/'reduction',historical,original_run=run)+'</details>'
    for j,(manual_path,manual_run) in enumerate(manuals):
        if manual_run.get('method') == 'backup_offnight_flux':
            spectrum_entries += page.spectra(manual_path,manual_run,
                id_prefix=f'backup-{j}-spectrum',entries=True)
            continue
        if manual_run.get('review_counts'):
            spectra+=page.spectra(manual_path,dict(manual_run,results=[]),id_prefix=f'manual-{j}-spectrum')
        spectrum_entries+=page.spectra(manual_path,dict(manual_run,review_counts=[]),
            id_prefix=f'manual-{j}-spectrum',entries=True)
    if rescue:
        # Use the ordinary source cards. Scientific status stays beside each
        # product; storage in a rescue directory does not define a page section.
        rescue_entries=page.spectra(rescue_path,rescue,id_prefix='rescue-spectrum',entries=True)
        if all(x['raw'] in recovered for x in rescue['results']):
            spectra+='<details><summary>Earlier flux products</summary>'+''.join(html for _,html in rescue_entries)+'</details>'
        else:spectrum_entries+=rescue_entries
    for j,(saved_path,saved_run) in enumerate(retained):
        spectrum_entries+=page.spectra(saved_path,saved_run,id_prefix=f'retained-{j}-spectrum',entries=True)
    spectra=''.join(html for _,html in sorted(spectrum_entries,key=lambda item:item[0]))+spectra
    from .nightly_collage import render_daily_collage
    spectra = render_daily_collage(page, revision, spectrum_entries,
                                   plot_python=state.get('plot_python')) + spectra
    issues=page.problems(run,revision/'reduction')
    if state.get('lightcurves', {}).get('error'):
        issues += '<p class="qc-status-bad">'+_text(state['lightcurves']['error'])+'</p>'
    if manuals:
        unresolved=(any(x.get('path') not in flux_available for x in run.get('errors',[]))
                    or run.get('skipped')
                    or any(x.get('raw',x.get('path')) not in flux_available
                           for x in run.get('review_counts_errors',[])))
        if not unresolved:
            issues='<details><summary>Original nightly failures and diagnostic evidence</summary>'+issues+'</details>'
    for saved_path,saved_run in retained:
        if saved_run.get('errors') or saved_run.get('skipped'):
            issues+='<h3>Unchanged earlier issues</h3>'+page.problems(saved_run,saved_path)
    content = [page.observations(revision, run, rescue, redshifts, manuals, retained), spectra, issues, qc,
               background, calibration_content, page.archive(revision)+page.archive_folders_and_logs(revision)]
    from .iraf_report import comparison_section, write_comparison_page
    iraf_page=EpochPage(root if revision_dir is None else revision)
    iraf_content=comparison_section(iraf_page,revision)
    page.warnings.extend(iraf_page.warnings)
    if iraf_content:
        if not worker:
            write_comparison_page(iraf_page,revision,iraf_content)
            iraf_content='<p><a href="iraf-comparison.html">Open IRAF comparison</a></p>'
        titles.insert(2,('iraf-comparison','IRAF comparison'))
        content.insert(2,iraf_content)
    from .delivery_report import render_delivery
    from .slack_report import render_slack
    sharing_groups = [*reversed(manuals), *([(rescue_path, rescue)] if rescue else []),
                      (revision/'reduction', run), *retained]
    from .fit_selection import render_selection
    content[0] += render_selection(page, sharing_groups)
    titles.append(('delivery', 'Science Products (for TNS uploads)'))
    content.append(render_delivery(page, revision, run, [*retained,*manuals])
                   + render_slack(page, revision, sharing_groups, output_dir=destination.parent))
    from .spectrum_download import render_spectrum_download
    download_content = render_spectrum_download(page, revision, sharing_groups, ''.join(content))
    titles.append(('download-spectra', 'Download spectra'))
    content.append(download_content)
    sections = ''.join(f'<section class="target" id="{anchor}"><h2>{title}</h2>{body}</section>'
                       for (anchor, title), body in zip(titles, content))
    summary_run=dict(run, **{key: run.get(key,[])+[row for _,saved in retained for row in saved.get(key,[])]
                            for key in ('results','review_counts','errors','skipped')})
    stats = reduction_summary(summary_run, manuals, rescue)
    if worker:
        stats += '<br>Reduced '+_text(worker['reduced_utc'])+' · Log '+_text(worker['generated_utc'])
        page.warnings.extend(worker.get('warnings', []))
    warning = '<p class="note">'+_text('; '.join(page.warnings))+'</p>' if page.warnings else ''
    scope = ('<p class="caption">Processed in this revision: '+_text(', '.join(state['targets']))
             +'. Unchanged earlier spectra remain in this log.</p>') if state.get('targets') else ''
    if revision_dir is not None:
        scope += '<p class="caption">Review of processing revision '+_text(revision.name)+'. The selected nightly reduction is unchanged.</p>'
    html = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Nightly LOG - NTT/EFOSC2 (ePESSTO+) · {night} · EFOSpec</title><style>{CSS}{EPOCH_CSS}{HOST_CSS}{asset('css')}</style></head><body><main>
<header class="masthead"><span class="brand">Nightly LOG - NTT/EFOSC2 (ePESSTO+)</span><span class="eyebrow">EFOSC2 · {night}</span></header>
<div class="intro"><div><span class="eyebrow">Observing night</span><h1>{night}</h1></div><p>{stats}</p></div>
{view_bar()}
<div id="night-content">
{scope}
<nav class="tabs" aria-label="Report sections">{''.join(f'<a href="#{a}">{t}</a>' for a,t in titles)}</nav>
{warning}{sections}</div><footer>EFOSpec · {night}</footer></main>
<dialog aria-label="Enlarged figure"><button type="button">Close</button><span class="figure-download"></span><img alt=""></dialog><script>{SCRIPT}</script><script>{asset('js')}</script></body></html>'''
    from .report_assets import write_report_bundle
    if worker:
        save_report_products(page, revision, sharing_groups)
        worker.update(embedded_figures=page.images, warnings=page.warnings)
        return html.encode('utf-8')
    bundle=write_report_bundle(destination,html)
    save_report_products(page,revision,[*reversed(manuals),*([(rescue_path,rescue)] if rescue else []),
                                      (revision/'reduction',run),*retained])
    return dict(bundle,revision=revision.name,embedded_figures=page.images,warnings=page.warnings)


def build_filtered_page(run_dir):
    """A portable supplement using the nightly report's style and QC renderer."""
    root = Path(run_dir).resolve(); page = EpochPage(root)
    run = page.read(root/'run.json')
    if run.get('method') not in {'native_filtered_standard_extraction','native_red_counts_diagnostic',
                               'native_optical_counts_diagnostic','native_nightly_counts_diagnostic'} or run.get('status') == 'running':
        raise ValueError('counts report requires a completed separate native run')
    red=run['method']=='native_red_counts_diagnostic'
    purpose=('Nightly calibration review' if run['method']=='native_nightly_counts_diagnostic' else 'Red spectra' if red else 'Wavelength review counts' if
             run['method']=='native_optical_counts_diagnostic' else 'Filtered standards')
    roles={f['path']:f['role'] for f in page.read(root/'inputs.json').get('frames',[])}
    night = date.fromisoformat(run['night']).isoformat()
    rows, spectra, qc, backgrounds, calibrations = [], [], [], [], []
    for result in sorted(run['results'], key=lambda row: (row['object'].casefold(), row['date_obs'])):
        directory = Path(result['product']).parent.parent
        directory.resolve().relative_to(root)
        for filename, digest in result['product_sha256'].items():
            path = Path(filename); path.resolve().relative_to(root)
            if sha256(path) != digest: raise ValueError('filtered report product changed')
        plots = directory/'plots'
        drawing = page.read(plots/'plots.json')
        if drawing.get('product_sha256') != result['product_sha256']:
            raise ValueError('filtered figures do not match the extracted products')
        for name, digest in drawing['figures_sha256'].items():
            path = plots/name; path.resolve().relative_to(plots.resolve())
            if sha256(path) != digest: raise ValueError('filtered figure changed')
        title = _text(result['object']+' / '+result['date_obs'])
        flux = result['flux_response']
        if 'response' in flux and sha256(Path(flux['response']['path'])) != flux['response']['sha256']:
            raise ValueError('filtered response changed before reporting')
        rows.append([_text(result['object']), _text(result['date_obs']),
                     'Science' if roles.get(result['raw'])=='science' else 'Standard',
                     _text(result['setup']['grism']+' / '+result['setup']['filter']), _text(result['setup']['slit']),
                     _text(result.get('delivery_status','Counts extracted; flux unvalidated'))])
        links = [page.download(Path(result[key]), label) for key, label in
                 [('product','Counts FITS'), ('ascii','Counts ASCII'), ('native_spec1d','PypeIt spec1d')]]
        links += [page.download(p, p.suffix[1:].upper()+' figure') for p in sorted(plots.glob('FitQC_*_counts.*'))
                  if p.suffix in {'.pdf', '.jpg'}]
        spectra.append('<article class="exposure"><h3>'+title+'</h3><p>'+' · '.join(links)+'</p>'
            +page.figure(plots/'counts.png', result['object']+' / Extracted counts')+'</article>')
        pending=result.get('pending_checks',['Target identity unverified; exposure-specific flexure unmeasured.'])
        qc.append('<article class="exposure"><h3>'+title+'</h3>'
            '<p class="qc-status-bad">'+_text(' '.join(pending))+'</p>'
            '<div class="qc-plots">'+page.figure(plots/'science.png',result['object']+' / 2D Spectrum')
            +page.figure(plots/'traces.png',result['object']+' / Sky-subtracted 2D spectrum')
            +page.figure(plots/'profiles.png',result['object']+' / Spatial Profile and Trace Identification',full_width=True)
            +'</div></article>')
        bg = result['background']
        backgrounds.append([title, str(bg['spatial_degree']), str(bg['minimum_side_samples']),
                            f'{bg["reduced_chi2"]:.3f}', page.download(directory/'extraction.json','Fit details')])
        wave = result['wavelength']
        detail = (page.download(Path(flux['response']['path']), 'Experimental response FITS')
                  if 'response' in flux else _text(flux.get('error', 'No physical flux reference')))
        calibrations.append('<article class="exposure"><h3>'+title+'</h3><p>'
            +f'Arc RMS {wave["rms_pixel"]:.3f} pixel; held-out RMS {wave["held_out_rms_pixel"]:.3f} pixel. '
            +'Wavelength support: '+'–'.join(f'{x:.1f}' for x in wave['valid_wave_vacuum_angstrom'])
            +' vacuum Å.</p><p class="qc-status-bad">'+_text(flux['status'].replace('_',' '))
            +'; no independent flux validation.</p><p>'+detail+'</p></article>')
    issues = '<ul>'+''.join('<li>'+_text(s)+'</li>' for s in run['limitations'])+'</ul>'
    issues += ''.join('<p class="qc-status-bad">'+_text(e['object']+': '+e['error'])+'</p>' for e in run['errors'])
    titles = [('observations','Observing log'),('spectra','Spectra'),('issues','Issues'),('qc','Source QC'),
              ('background','Background'),('calibrations','Calibrations'),('archive','Archive'),('records','Run record')]
    bodies = [_table(['Source','UTC','Role','Setup','Slit','Outcome'],rows), ''.join(spectra), issues,
              ''.join(qc), _table(['Exposure','Spatial degree','Minimum samples per side','Reduced chi2','Details'],backgrounds),
              ''.join(calibrations), '<p>Earlier reductions and the main nightly report remain separate and unchanged.</p>',
              '<p>Native counts; no flux calibration. Each exposure records its wavelength checks.</p><p>'
              +page.download(root/'run.json','Run manifest')+' · '+page.download(root/'setup-checks.json','Setup checks')+'</p>']
    sections = ''.join(f'<section class="target" id="{a}"><h2>{t}</h2>{b}</section>'
                       for (a,t),b in zip(titles,bodies))
    html = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Nightly LOG - NTT/EFOSC2 (ePESSTO+) · {night} · {purpose}</title><style>{CSS}{EPOCH_CSS}</style></head><body><main>
<header class="masthead"><span class="brand">Nightly LOG - NTT/EFOSC2 (ePESSTO+)</span><span class="eyebrow">EFOSC2 · {night}</span></header>
<div class="intro"><div><span class="eyebrow">{purpose}</span><h1>{night}</h1></div><p>{len(run['results'])} extracted · {len(run['errors'])} failed</p></div>
<p class="qc-status-bad">Experimental counts. Review the remaining calibration checks for each exposure.</p>
<nav class="tabs" aria-label="Report sections">{''.join(f'<a href="#{a}">{t}</a>' for a,t in titles)}</nav>
{sections}<footer>EFOSpec · {night} · {purpose}</footer></main>
<dialog aria-label="Enlarged figure"><button type="button">Close</button><span class="figure-download"></span><img alt=""></dialog><script>{SCRIPT}</script></body></html>'''
    destination = root/'index.html'; destination.write_text(html)
    return destination


def main(argv=None):
    parser = argparse.ArgumentParser(description='Rebuild one portable epoch report from saved results')
    parser.add_argument('night')
    parser.add_argument('--project-root', default=str(Path(__file__).resolve().parents[2]))
    parser.add_argument('--revision', help='Render this saved dated revision beside its own files without changing the selected nightly log')
    parser.add_argument('--spectypus-campaign', action='append', default=[],
                        help='Connect a saved Spectypus campaign; reread it on subsequent report builds (no fits)')
    args = parser.parse_args(argv)
    if args.spectypus_campaign:
        if args.revision:
            parser.error('connect Spectypus campaigns to the current nightly log, without --revision')
        from .slack_report import connect_campaign
        date.fromisoformat(args.night)
        for campaign in args.spectypus_campaign:
            connect_campaign(efospec_root(args.project_root, args.night), args.night, campaign)
    print(json.dumps(build_epoch_page(args.night, args.project_root, revision_dir=args.revision), indent=2))


if __name__ == '__main__':
    main()
