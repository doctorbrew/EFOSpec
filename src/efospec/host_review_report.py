"""Hash-checked exploratory evidence, separate from the redshift table cells."""
from pathlib import Path
from html import escape
from .inventory import sha256


def load_review(page, record, revision):
    saved=record.get('host_review')
    if not saved:return None
    path=Path(saved['path']).resolve();revision=Path(revision).resolve()
    if not path.is_relative_to(revision) or sha256(path)!=saved['sha256']:
        raise ValueError('host review changed or outside its evidence revision')
    review=page.read(path)
    expected={record[k]:record[k+'_sha256'] for k in ('raw','product','images')}
    if (review.get('schema_version')!=1 or review.get('accepted_redshift') is not None
            or review.get('object')!=record['object'] or review.get('raw')!=record['raw']
            or review.get('inputs')!=expected):
        raise ValueError('host review identity or measurement contract changed')
    evidence=dict(review['figures']);evidence[review['arrays']]=review['arrays_sha256']
    for name,digest in evidence.items():
        artifact=Path(name).resolve()
        if not artifact.is_relative_to(path.parent) or sha256(artifact)!=digest:
            raise ValueError('host review artifact changed or outside its evidence revision')
    return review


def review_section(page,record):
    review=record.get('_host_review')
    if review is None:return ''
    content='<div class="host-review"><h4>Deeper host-line review</h4>'
    content+='<p class="qc-status-bad">Exploratory only · host and redshift unconfirmed · local S/N excludes search trials.</p>'
    if review['resolution_fwhm_angstrom'] is None:
        content+='<p class="qc-status-bad">No configured search resolution: four-pixel smoothing for visual review only. No line fits were attempted.</p>'
    content+='<p class="caption">Aperture ±10 px · checks ±6 and ±20 px · vacuum Å · topocentric z</p>'
    if review['hypotheses']:
        for h in review['hypotheses']:
            content+=f'<p><strong>Tentative z ≈ {h["z_hypothesis"]:.4f}</strong>: '+escape(', '.join(g['group'] for g in h['groups']))+'.</p>'
            content+='<p class="qc-status-bad">'+escape(' '.join(h['warnings']))+'</p>'
    else:
        content+='<p>No consistent line pair in the centred aperture.</p>' if review['resolution_fwhm_angstrom'] is not None else '<p>Peaks are retained for inspection without assigning line identities.</p>'
    offsets = review.get('offset_review', {})
    if offsets.get('strips'):
        content += '<h5>Off-trace emission</h5>'
        content += ('<p>Strips of radius 3 pixels centred at offsets of 6 to 30 pixels on both sides. '
                    'Overlapping signals can come from the same gas. No host identification.</p>')
        found = False
        for strip in offsets['strips']:
            for system in strip['hypotheses']:
                groups = ', '.join(g['group'] for g in system['groups'])
                content += (f'<p>Offset {strip["offset_pixels"]:+d} px · tentative z ≈ '
                            f'{system["z_hypothesis"]:.4f} · {escape(groups)}</p>')
                found = True
        if not found:
            content += '<p>No qualifying off-trace pair. Single peaks and atmospheric overlaps are in Weak-line checks.</p>'
        missing = [str(s['offset_pixels']) for s in offsets['strips'] if s['status']=='insufficient_data']
        if missing:
            content += '<p class="qc-status-bad">Insufficient data at offsets '+escape(', '.join(missing))+' px.</p>'
    if review.get('rejected_hypotheses'):
        content+='<p>Spatially inconsistent matches rejected.</p>'
    if review['status']=='insufficient_data':
        content+='<p class="qc-status-bad">Insufficient complete-aperture data for the deeper review.</p>'
    if review['features']:
        content+='<table><thead><tr><th>Peak (Å)</th><th>Local template S/N</th><th>Terrestrial overlap</th></tr></thead><tbody>'
        for feature in review['features'][:8]:
            content+=f'<tr><td>{feature["wave_vacuum_angstrom"]:.1f}</td><td>{feature["template_snr"]:.1f}</td><td>'+('Excluded from pair fitting' if feature['terrestrial_overlap'] else 'No core overlap; inspect residuals')+'</td></tr>'
        content+='</tbody></table>'
    links=[page.download(Path(record['host_review']['path']),'Weak-line checks'),page.download(Path(review['arrays']),'Review counts')]
    links.extend(page.download(Path(p),'Review figure PDF') for p in review['figures'] if p.endswith('.pdf'))
    content+='<p>'+' · '.join(links)+'</p>'
    for p in review['figures']:
        if p.endswith('.jpg'):content+=page.figure(Path(p),record['object']+' / exploratory host-line review',full_width=True)
    return content+'</div>'
