"""Read-only display of hash-checked, provisional trace comparisons."""
import json
from pathlib import Path
from html import escape
from .inventory import sha256


def _comparison_summary(r):
    from .epoch_report import _table
    a, b = r['fits']; lo, _, hi = r['width_difference_noise_interval_kms']
    def bullets(items):
        return '<ul>'+''.join('<li>'+escape(item)+'</li>' for item in items)+'</ul>'
    rows = []
    evidence = r.get('line_evidence')
    if evidence:
        rows.append(('Conditional Hα', f'z = {evidence["z_halpha_hypothesis"]:.5f} (topocentric); 2D spectrum-based.'))
        groups = []
        labels = {'Halpha_NII': 'Hα + [N II]', 'OIII': '[O III] 4959, 5007',
                  'Hbeta': 'Hβ', 'SII': '[S II] 6716, 6731',
                  'Hgamma': 'Hγ', 'OII': '[O II] 3726, 3729'}
        order = {name: i for i, name in enumerate(labels)}
        for g in sorted(evidence['groups'], key=lambda g: order.get(g['group'], len(order))):
            name = labels.get(g['group'], g['group'])
            fit = g.get('fit')
            snr = '—' if fit is None else f'{fit["snr"]:.1f}'
            status = ('outside coverage' if fit is None else
                      'sky/telluric contamination' if g['supplemental_only'] else
                      '' if g.get('primary_detected') else 'weakly constrained')
            groups.append(f'{name}: {snr}'+(f' ({status})' if status else ''))
        rows.append(('Line SNR', bullets(groups)))
    rows.append(('Observed FWHM', bullets([
        f'{a["observed_fwhm_kms"]:.0f} ± {a["sigma_fwhm_kms"]:.0f} km/s (transient)',
        f'{b["observed_fwhm_kms"]:.0f} ± {b["sigma_fwhm_kms"]:.0f} km/s (nearby)'])))
    # The saved percentiles support a roughly 1-sigma comparison, not a
    # calibrated 3-sigma tail probability or a Gaussian significance estimate.
    conclusion = ('Consistent within ≈1σ.' if lo <= 0 <= hi else
                  'Zero is outside the 68% interval; significance is not quantified.')
    rows.append(('Width difference', f'{r["width_difference_kms"]:.0f} km/s; 68% interval [{lo:.0f}, {hi:.0f}] km/s. {conclusion}'))
    if not r.get('wavelength_validated', True):
        rows.append(('Wavelength warning', 'The wavelength calibration still needs checking.'))
    return _table(['Measurement', 'Result'], [[escape(k), v if k in ('Line SNR', 'Observed FWHM') else escape(v)] for k,v in rows])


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
        card+='<p class="qc-status-bad"><strong>No concrete broad Hα component inferred.</strong></p>'
        card+=page.figure(preview,name+' / Trace and nearby-region comparison',full_width=True)
        card+='<p class="caption">Blue: transient position; red: nearby region. '
        card+='Dotted lines mark [N II] and Hα.</p>'
        card+=_comparison_summary(r)
        links=[link]
        links.extend(page.download(Path(p),'Figure PDF') for p in figures if p.endswith('.pdf'))
        links.extend(page.download(Path(p),'Comparison JPG') for p in figures if p.endswith('.jpg'))
        links.extend(page.download(path.parent/(label+'.npz'),title) for label,title in
                     (('transient','Transient aperture data'),('nearby_host','Nearby-region data')))
        card+='<p>'+' · '.join(links)+'</p></article>'
        cards.append(card)
    if skips:
        cards.append('<details><summary>Host comparison checks: skipped or failed</summary><ul>'+''.join(skips)+'</ul></details>')
    return ''.join(cards)
