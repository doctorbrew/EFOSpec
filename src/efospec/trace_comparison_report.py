"""Read-only display of hash-checked, provisional trace comparisons."""
import json
from pathlib import Path
from html import escape
from .inventory import sha256


def _line_evidence(r):
    evidence=r.get('line_evidence')
    if not evidence:return ''
    text=(f'<p class="qc-status-bad">Conditional Hα identification: z = '
          f'{evidence["z_halpha_hypothesis"]:.5f} (topocentric; spectrum-only hypothesis, '
          'not an accepted host redshift). No catalogue prior was used.</p>')
    if r.get('primary_redshift_status')=='no_reliable_line_system':
        text+='<p>The primary redshift search withheld an estimate: it requires three independent '
        text+='unmasked line groups. Hα+[N II] is one group; each sulfur doublet is also one group.</p>'
    text+='<table><thead><tr><th>Line group</th><th>Fit S/N</th><th>Evidence</th></tr></thead><tbody>'
    for group in evidence['groups']:
        fit=group.get('fit');snr='—' if fit is None else f'{fit["snr"]:.1f}'
        label=group['group'].replace('Halpha_NII','Hα + [N II]').replace('SII','[S II]')
        reason=group['reason']
        if group['supplemental_only']:
            reason+='; displayed fit is contaminated, supplemental evidence only'
        text+=f'<tr><td>{escape(label)}</td><td>{snr}</td><td>{escape(reason)}</td></tr>'
    return text+'</tbody></table>'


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
        a,b=r['fits'];lo,_,hi=r['width_difference_noise_interval_kms']
        ranges=' / '.join(f'[{a}, {b})' for a,b in r['apertures_raw_half_open'])
        sky=' / '.join(f'[{a}, {b})' for a,b in r['sky_bands_raw_half_open'])
        card='<article class="exposure"><h3>'+escape(name)+' / Trace and nearby-host comparison</h3>'
        card+='<p class="qc-status-bad">Provisional comparison; '+escape(r['selection'])+'. '
        card+='Not a validated broad-component detection or source classification.</p>'
        if not r.get('wavelength_validated',True):
            card+='<p class="qc-status-bad">Wavelength calibration is unvalidated; line identity and widths have additional uncertainty.</p>'
        card+=_line_evidence(r)
        card+='<p>Equal-width raw spatial apertures (transient / nearby region): '+escape(ranges)+'. '
        card+='Sky bands: '+escape(sky)+'. All intervals are half-open.</p>'
        card+=f'<p>Observed fitted widths: {a["observed_fwhm_kms"]:.0f} ± {a["sigma_fwhm_kms"]:.0f} and '
        card+=f'{b["observed_fwhm_kms"]:.0f} ± {b["sigma_fwhm_kms"]:.0f} km/s. '
        card+=f'Width difference: {r["width_difference_kms"]:.0f} km/s; approximate noise-trial 16–84% interval '
        card+=f'[{lo:.0f}, {hi:.0f}] km/s. '
        card+=('The noise interval includes zero; no convincing width excess in this comparison. '
               if lo<=0<=hi else 'The interval excludes zero under this noise model; aperture and background systematics still require review. ')
        shifts=[s['widths_kms'][0]-s['widths_kms'][1] for s in r['aperture_sensitivity'] if 'widths_kms' in s]
        if shifts:card+=f'Shifting both apertures by ±2 pixels gives differences {", ".join(f"{v:.0f}" for v in shifts)} km/s. '
        card+='Full background covariance, seeing and instrumental systematics remain uncalibrated.</p>'
        card+=page.figure(path.parent/'paired-trace.png',name+' / Trace and nearby-region comparison',full_width=True)
        card+='<p class="caption">Dotted lines: expected [N II] 6548, Hα, [N II] 6584 positions at the conditional redshift. Blue: transient position plus local host. Red: nearby region. '
        card+='The three panels show the 2D apertures, spatial profile and paired spectra. Markers do not establish three independent detections; labels use rest-air names on an observed-wavelength axis.</p>'
        links=[link]
        links.extend(page.download(p,'Figure PDF') for p in path.parent.glob('*.pdf'))
        links.extend(page.download(path.parent/(label+'.npz'),title) for label,title in
                     (('transient','Transient aperture data'),('nearby_host','Nearby-region data')))
        card+='<p>'+' · '.join(links)+'</p></article>'
        cards.append(card)
    if skips:
        cards.append('<details><summary>Host comparison checks: skipped or failed</summary><ul>'+''.join(skips)+'</ul></details>')
    return ''.join(cards)
