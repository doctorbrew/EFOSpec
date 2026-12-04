"""Read-only display of hash-checked, provisional trace comparisons."""
import json
from pathlib import Path
from html import escape
from .inventory import sha256


def _comparison_summary(r):
    from .epoch_report import _table
    a, b = r['fits']; lo, _, hi = r['width_difference_noise_interval_kms']
    rows = [('Status', 'Provisional; automatic regions, not user-reviewed. No validated broad component or classification.')]
    evidence = r.get('line_evidence')
    if evidence:
        rows.append(('Conditional Hα', f'z = {evidence["z_halpha_hypothesis"]:.5f} topocentric; spectrum-only hypothesis, not an accepted host redshift. No catalogue prior.'))
        groups = []
        for g in evidence['groups']:
            name = g['group'].replace('Halpha_NII', 'Hα+[N II]').replace('SII', '[S II]')
            fit = g.get('fit')
            snr = '—' if fit is None else f'{fit["snr"]:.1f}'
            status = ('contaminated, supplemental only' if g['supplemental_only'] else
                      'outside coverage' if fit is None else
                      'passes line gate' if g.get('primary_detected') else 'below gate / fit-bound constrained')
            groups.append(f'{name}: {snr} ({status})')
        rows.append(('Line S/N', '; '.join(groups)))
    if r.get('primary_redshift_status') == 'no_reliable_line_system':
        rows.append(('Primary search', 'No accepted estimate: requires 3 independent unmasked groups; Hα+[N II] counts as one.'))
    ranges = ' / '.join(f'[{a}, {b})' for a,b in r['apertures_raw_half_open'])
    sky = ' / '.join(f'[{a}, {b})' for a,b in r['sky_bands_raw_half_open'])
    rows.append(('Raw pixel regions', f'Transient / nearby: {ranges}; sky: {sky}. Half-open intervals.'))
    rows.append(('Observed FWHM', f'{a["observed_fwhm_kms"]:.0f} ± {a["sigma_fwhm_kms"]:.0f} / '
                 f'{b["observed_fwhm_kms"]:.0f} ± {b["sigma_fwhm_kms"]:.0f} km/s (transient / nearby).'))
    conclusion = ('Includes zero; no convincing width excess.' if lo <= 0 <= hi else
                  'Excludes zero under this noise model; systematics require review.')
    rows.append(('Width difference', f'{r["width_difference_kms"]:.0f} km/s; noise-trial 16–84% interval [{lo:.0f}, {hi:.0f}] km/s. {conclusion}'))
    shifts = [s['widths_kms'][0]-s['widths_kms'][1] for s in r['aperture_sensitivity'] if 'widths_kms' in s]
    shift_text = ('Aperture shifts −2 / +2 pixels: '+', '.join(f'{v:.0f}' for v in shifts)+' km/s. ') if shifts else ''
    rows.append(('Limitations', shift_text+'Full background covariance, seeing and instrumental systematics uncalibrated.'))
    if not r.get('wavelength_validated', True):
        rows.append(('Wavelength warning', 'Unvalidated calibration; line identity and widths have additional uncertainty.'))
    return _table(['Evidence', 'Summary'], [[escape(k), escape(v)] for k,v in rows])


def trace_comparison_cards(page, *, source=None):
    candidates={}
    paths=list((page.root/'diagnostics').glob('alet-trace-comparison-*/result.json'))
    paths+=list((page.root/'diagnostics').glob('host-comparison-*/result.json'))
    for path in sorted(paths,key=lambda p:p.parent.name.rsplit('-',1)[-1]):
        if (path.parent/'SUPERSEDED.txt').exists():continue
        record=json.loads(path.read_text())
        if record.get('night')!=page.night:continue
        if source is not None and record['raw']!=source['raw']:continue
        candidates[record['raw']]=(path,record)
    cards=[];skips=[]
    from .naming import source_order
    for path,r in sorted(candidates.values(),key=lambda item:source_order(item[1])):
        name=r['object']
        if source is not None or hasattr(page,'redshift_records'):
            selected=source if source is not None else page.redshift_records.get(Path(r['raw']).name)
            if not selected or any(r.get(k)!=selected.get(k) for k in ('images','images_sha256')):
                continue
            if r.get('product') and (r['product']!=selected.get('product') or
                                    r['product_sha256']!=selected.get('product_sha256')):
                continue
        try:
            keys=('raw','images','product') if 'product' in r else ('raw','images')
            if any(sha256(Path(r[k]))!=r[k+'_sha256'] for k in keys):
                raise ValueError('input changed')
            for relative,digest in r.get('artifact_sha256',{}).items():
                artifact=(path.parent/relative).resolve()
                if not artifact.is_relative_to(path.parent.resolve()) or sha256(artifact)!=digest:
                    raise ValueError('saved artifact changed')
        except (OSError,ValueError):
            cards.append('<p class="qc-status-bad">'+escape(name)+': saved comparison inputs or artifacts changed; evidence not displayed.</p>')
            continue
        link=page.download(path,'Download comparison evidence')
        if r['status'] not in ('provisional_comparison','exploratory_trace_comparison'):
            message=escape(name+' / '+r['status'].replace('_',' ')+': '+r.get('reason',''))
            skips.append('<li class="qc-status-bad">'+message+' · '+link+'</li>')
            continue
        from .report_display import display_figures
        original = {str(path.parent/name): digest for name,digest in r.get('artifact_sha256',{}).items()
                    if Path(name).suffix in ('.png','.jpg','.pdf')}
        figures = display_figures(page, 'comparison', path, original)
        preview = next((Path(p) for p in figures if p.endswith('.png')), path.parent/'paired-trace.png')
        card='<article class="exposure"><h3>'+escape(name)+' / Trace and nearby-region comparison</h3>'
        card+='<p class="qc-status-bad">Provisional comparison; automatic regions require review.</p>'
        card+=page.figure(preview,name+' / Trace and nearby-region comparison',full_width=True)
        card+='<p class="caption">2D apertures and sky bands; paired spectra and saved fits. '
        card+='Blue: transient position plus local host; red: nearby region. Dotted markers show conditional [N II]–Hα–[N II] positions, not three independent detections.</p>'
        card+=_comparison_summary(r)
        links=[link]
        links.extend(page.download(Path(p),'Figure PDF') for p in figures if p.endswith('.pdf'))
        links.extend(page.download(path.parent/(label+'.npz'),title) for label,title in
                     (('transient','Transient aperture data'),('nearby_host','Nearby-region data')))
        card+='<p>'+' · '.join(links)+'</p></article>'
        cards.append(card)
    if skips:
        cards.append('<details><summary>Host comparison checks: skipped or failed</summary><ul>'+''.join(skips)+'</ul></details>')
    return ''.join(cards)
