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
    content+='<p class="qc-status-bad">This exploratory review assigns no accepted redshift or confirmed host association. Local S/N values do not include the multiple-search false-positive probability.</p>'
    if review['resolution_fwhm_angstrom'] is None:
        content+='<p class="qc-status-bad">No configured search resolution: four-pixel smoothing for visual review only. No line fits were attempted.</p>'
    content+='<p>Fixed ±10-pixel trace aperture, checked against ±6 and ±20 pixels using the same sky estimate. Wavelengths below are observed vacuum Å; any tentative z is topocentric. The delivered spectrum is unchanged.</p>'
    if review['hypotheses']:
        for h in review['hypotheses']:
            content+=f'<p><strong>Tentative z ≈ {h["z_hypothesis"]:.4f}</strong>: '+escape(', '.join(g['group'] for g in h['groups']))+'.</p>'
            content+='<p class="qc-status-bad">'+escape(' '.join(h['warnings']))+'</p>'
    else:
        content+='<p>No supported exploratory pair was established; this does not demonstrate that host light is absent.</p>' if review['resolution_fwhm_angstrom'] is not None else '<p>Peaks are retained for inspection without assigning line identities.</p>'
    if review.get('rejected_hypotheses'):
        content+='<p>Spatially inconsistent spectral matches were rejected; their fits and rejection reasons remain in the downloadable evidence.</p>'
    if review['status']=='insufficient_data':
        content+='<p class="qc-status-bad">Insufficient complete-aperture data for the deeper review.</p>'
    if review['features']:
        content+='<table><thead><tr><th>Peak (Å)</th><th>Local template S/N</th><th>Terrestrial overlap</th></tr></thead><tbody>'
        for feature in review['features'][:8]:
            content+=f'<tr><td>{feature["wave_vacuum_angstrom"]:.1f}</td><td>{feature["template_snr"]:.1f}</td><td>'+('Excluded from pair fitting' if feature['terrestrial_overlap'] else 'No core overlap; inspect residuals')+'</td></tr>'
        content+='</tbody></table>'
    links=[page.download(Path(record['host_review']['path']),'Weak-line evidence and aperture checks'),page.download(Path(review['arrays']),'Review count arrays')]
    links.extend(page.download(Path(p),'Review figure PDF') for p in review['figures'] if p.endswith('.pdf'))
    content+='<p>'+' · '.join(links)+'</p>'
    for p in review['figures']:
        if p.endswith('.jpg'):content+=page.figure(Path(p),record['object']+' / exploratory host-line review',full_width=True)
    return content+'</div>'
