"""Read-only, hash-checked redshift evidence for the dated observing log."""
from html import escape
from pathlib import Path
import math
from .plot_views import plot_attrs
from .inventory import sha256
from .field_catalogues import redshift_label
from .paths import file_hashes_match


def evidence_inside_night(path, root):
    path=Path(path).resolve();root=Path(root).resolve()
    if path.is_relative_to(root/'QC'):return True
    relative=path.relative_to(root) if path.is_relative_to(root) else None
    return bool(relative and len(relative.parts)>=4 and relative.parts[0]=='nightly' and relative.parts[2]=='QC')


def load_redshifts(page, parent, rescue=None, *, manuals=()):
    page.redshift_status='not_run'
    page.previous_redshift_raws=set()
    path=page.root/'QC/redshift-current.json'
    if not path.exists():return {}
    pointer=page.read(path);manifest_path=(page.root/pointer['path']).resolve()
    if not evidence_inside_night(manifest_path,page.root) or pointer['night']!=page.night:
        raise ValueError('invalid redshift pointer')
    if sha256(manifest_path)!=pointer['sha256']:raise ValueError('redshift manifest changed')
    manifest=page.read(manifest_path)
    expected={str(parent/'run.json'):sha256(parent/'run.json')}
    if rescue:expected[str(rescue/'run.json')]=sha256(rescue/'run.json')
    for manual in manuals:expected[str(manual/'run.json')]=sha256(manual/'run.json')
    if manifest['night']!=page.night or not file_hashes_match(manifest['parent_run_sha256'], expected):
        page.redshift_status='previous_revision'
        page.previous_redshift_raws={Path(item['raw']).name for item in manifest.get('results',[]) if item.get('raw')}
        # Adding a selected recovery does not invalidate evidence for the other
        # exposures. Reuse only when EVERY original parent is still unchanged;
        # exclude all exposures attempted by the newly selected runs, including
        # failures and catalogue-only records for formerly failed reductions.
        saved={Path(p).resolve():h for p,h in manifest['parent_run_sha256'].items()}
        current={Path(p).resolve():h for p,h in expected.items()}
        if (manifest['night']==page.night and manifest.get('status')=='complete'
                and saved and saved.items() <= current.items()):
            superseded=set()
            for path in current.keys()-saved.keys():
                run=page.read(path)
                for group in ('results','review_counts','errors','skipped'):
                    superseded.update(Path(raw).resolve() for row in run.get(group,[])
                                      if (raw:=row.get('raw',row.get('path'))))
            selected={item['raw'] for item in manifest.get('results',[])
                      if Path(item['raw']).resolve() not in superseded}
            records=_read_redshift_records(page,manifest_path,manifest,selected)
            if records:
                page.redshift_status='partial_current'
                page.previous_redshift_raws-=records.keys()
                return records
        return {}
    page.redshift_status='current'
    records = _read_redshift_records(page, manifest_path, manifest)
    replaced, seen = set(), {manifest_path}
    while manifest.get('previous'):
        replaced.update(manifest['raw_names'])
        previous = manifest['previous']
        path = (page.root/previous['path']).resolve()
        if path in seen or not evidence_inside_night(path,page.root) or sha256(path)!=previous['sha256']:
            raise ValueError('Invalid earlier host evidence')
        seen.add(path)
        manifest = page.read(path)
        if (manifest['night'] != page.night or manifest['status'] != 'complete'
                or not file_hashes_match(manifest['parent_run_sha256'],expected)):
            raise ValueError('Wrong parent for earlier host evidence')
        selected = {row['raw'] for row in manifest['results'] if Path(row['raw']).name not in replaced}
        records.update(_read_redshift_records(page,path,manifest,selected))
    return records


def _read_redshift_records(page, manifest_path, manifest, selected_raws=None):
    records={}
    for item in manifest['results']:
        if selected_raws is not None and item.get('raw') not in selected_raws:
            continue
        path=Path(item['path'])
        if not path.resolve().is_relative_to(manifest_path.parent):raise ValueError('redshift record outside its evidence revision')
        if sha256(path)!=item['sha256']:raise ValueError('redshift record changed')
        record=page.read(path)
        catalogue_only=record.get('evidence_kind')=='catalogue_only'
        unsupported=record.get('evidence_kind')=='unsupported_setup'
        if catalogue_only and (record['spectral']['status']!='reduction_unavailable' or record['spectral'].get('z') is not None or record['spectral'].get('z_heliocentric') is not None or record['figures']):
            raise ValueError('catalogue-only evidence cannot claim a spectral measurement')
        if unsupported and (record['spectral']['status']!='unsupported_setup' or record['spectral'].get('z') is not None or record['spectral'].get('z_heliocentric') is not None or record['spectral'].get('solutions') or record['figures']):
            raise ValueError('unsupported setup cannot claim a spectral measurement')
        inputs=('raw',) if catalogue_only else ('raw','product','images') if unsupported else ('raw','product','images','diagnostic_arrays')
        for key in inputs:
            if sha256(Path(record[key]))!=record[key+'_sha256']:raise ValueError('redshift input or evidence changed: '+key)
        for figure,digest in record['figures'].items():
            if sha256(Path(figure))!=digest:raise ValueError('redshift figure changed')
        for array,digest in record.get('aperture_diagnostics',{}).items():
            if not Path(array).resolve().is_relative_to(manifest_path.parent) or sha256(Path(array))!=digest:
                raise ValueError('redshift aperture diagnostic changed or outside its evidence revision')
        if sha256(Path(record['ned']['query_file']))!=record['ned']['query_sha256']:raise ValueError('NED query record changed')
        from .host_review_report import load_review
        record['_host_review']=load_review(page,record,manifest_path.parent)
        record['record_path']=str(path)
        records[Path(record['raw']).name]=record
    return records


def retained_redshifts(page, retained, current):
    """Restore evidence only for the exact unchanged products retained in the log."""
    records = dict(current)
    for folder, run in retained:
        selected = {row.get('raw', row.get('path')): row
                    for group in ('results', 'review_counts', 'errors', 'skipped')
                    for row in run.get(group, [])
                    if Path(row.get('raw', row.get('path', ''))).name not in records}
        if not selected:
            continue
        expected = {str(folder/'run.json'): sha256(folder/'run.json')}
        candidates = sorted((folder.parent/'QC').glob('redshifts-*/redshifts.json'), reverse=True)
        for path in candidates:
            manifest = page.read(path)
            if (manifest.get('night') != page.night or manifest.get('status') != 'complete'
                    or not file_hashes_match(manifest.get('parent_run_sha256', {}), expected)):
                continue
            saved = _read_redshift_records(page, path, manifest, selected)
            for key, record in saved.items():
                row = selected[record['raw']]
                if record.get('evidence_kind') == 'catalogue_only':
                    if row.get('product'):
                        continue
                elif any(Path(record[k]).resolve() != Path(row.get(k, '')).resolve()
                         for k in ('product', 'images')):
                    continue
                record['retained_from'] = str(folder)
                records[key] = record
            break
    return records


def redshift_cells(record, *, standard=False, previous_revision=False):
    if standard:return ['—','—']
    if not record:
        if previous_revision:return ['Previous revision','Previous revision']
        return ['Not queried','Not measured']
    ned=record['ned'];candidate=ned.get('candidate');spectral=record['spectral']
    if candidate:
        value=redshift_label(candidate).replace('(phot)','(photometric)').replace('(spec)','(spectroscopic)')
        ned_text=(value+'; '+candidate['name']+f"; {candidate['separation_arcsec']:.1f} arcsec; candidate host")
    else:ned_text='Query unavailable' if ned['status']=='unavailable' else 'No galaxy within 30 arcsec'
    z=spectral.get('z_heliocentric');z_error=spectral.get('z_heliocentric_error')
    if record.get('slit_review'):
        review = record['slit_review']
        text = f"≈ {review['z']:.4f} (tentative, topocentric)"
        if review['atmospheric_overlap']:
            text = f"≈ {review['z']:.3f} (tentative, topocentric, atmospheric overlap)"
    elif z is not None and math.isfinite(z):
        detail='provisional wavelength' if not spectral['wavelength_validated'] else 'line-system candidate'
        if spectral.get('method')=='halpha_nii_complex':
            detail+='; Hα+[N II] complex, provisional'
        # A literal sign survives html.escape; an entity would be double-escaped.
        value=f'{z:.4f}'+(f' ± {z_error:.4f}' if z_error is not None and math.isfinite(z_error) else '')
        if spectral.get('method')=='halpha_nii_complex':
            value=f'{z:.5f}'+(f' ± {z_error:.5f}' if z_error is not None and math.isfinite(z_error) else '')
        text=f'{value} ({detail})'
    else:
        text={'reduction_unavailable':'Not measured: reduction failed','unsupported_setup':'Not measured: unsupported setup','no_host_lines':'No Host Lines Found',
              'no_reliable_line_system':'Insufficient matching lines','insufficient_data':'Insufficient data',
              'spatially_inconsistent':'Spatial check failed','ambiguous':'Ambiguous line system'}.get(spectral['status'],'No estimate')
        review = record.get('_host_review') or {}
        strips = review.get('offset_review', {}).get('strips', [])
        if any(strip['hypotheses'] for strip in strips):
            if spectral['status'] in ('no_host_lines', 'no_reliable_line_system'):
                text = 'Tentative off-trace emission'
            else:
                text += ' · tentative off-trace emission'
    anchor='redshift-'+Path(record['raw']).stem
    return [escape(ned_text),f'<a href="#{escape(anchor)}">{escape(text)} ↓</a>']


def extraction_caption(record):
    """Explain the independent extraction and flag archived partial sums."""
    import numpy as np
    radius=20.;partial=total=0
    if record.get('diagnostic_arrays'):
        with np.load(record['diagnostic_arrays']) as a:
            radius=float(a['aperture_radius_pixels'])
            geometry=abs(np.arange(a['rectified_sky_subtracted'].shape[1])[None,:]-a['trace'][:,None])<=radius
            pixels=geometry&np.isfinite(a['rectified_sky_subtracted'])&np.isfinite(a['rectified_variance'])
            valid=np.asarray(a['valid'],bool)&np.isfinite(a['counts'])
            partial=int(np.sum(valid&(pixels.sum(axis=1)<geometry.sum(axis=1))))
            total=int(valid.sum())
    note=(f'<ul class="caption"><li>Host search · ±{radius:g} px · spatial-median sky per row · counts · vacuum Å.</li>'
          '<li>Independent extraction, not the delivered spectrum.</li></ul>')
    if partial:
        note+=(f'<p class="qc-status-bad">{partial} of {total} samples with incomplete apertures. '
               'Partial sums can create artificial dips.</p>')
    return note


def redshift_section(page, records, *, include_intro=True):
    if not records:return ''
    # The enclosing section already carries the heading.
    content='<p>NED and spectral estimates are independent. '
    content+='NED identifies the nearest catalogue galaxy within 30 arcsec of the telescope pointing; the host association is unconfirmed. '
    content+='The primary spectral search requires three matching line groups and spatial consistency. A separate provisional route fits Hα+[N II] with a fixed 3:1 nitrogen ratio, significant [N II] evidence over Hα alone, and localized 2D emission, which may coincide with the transient trace. '
    content+='Both redshifts use the heliocentric frame. Provisional wavelengths have an unknown systematic error; no line system means no reliable estimate, not a redshift of zero.</p>'
    if not include_intro:content=''
    from .naming import source_order
    for record in sorted(records.values(),key=source_order):
        spectral=record['spectral'];cells=redshift_cells(record)
        title=record['object']+' / Host Emission Lines or Redshift from NED';anchor='redshift-'+Path(record['raw']).stem
        from .report_display import display_figures
        saved_figures=display_figures(page, 'redshift', record['record_path'], record['figures'])
        figures=[Path(p) for p in saved_figures if p.endswith('.jpg')]
        links=[page.download(Path(record['record_path']),'Measurements')]
        links.extend(page.download(Path(p),'Figure PDF') for p in saved_figures if p.endswith('.pdf'))
        links.extend(page.download(Path(p),'Line-profile diagnostics') for p in saved_figures if p.endswith('redshift-profiles.json'))
        links.extend(page.download(Path(p),'Aperture counts: '+Path(p).stem) for p in record.get('aperture_diagnostics',{}))
        content+=f'<div {plot_attrs(record["object"], "host")} data-raw="{escape(Path(record["raw"]).name)}">'
        from .host_review_report import review_section
        review = review_section(page,record)
        content+=f'<article class="exposure" id="{escape(anchor)}">'
        if review:
            content+='<div class="host-pair"><div class="host-primary">'
        content+=f'<h3>{escape(title)}</h3>'
        content+='<p>NED: '+cells[0]+'. Spectral: '+cells[1]+'.</p>'
        if record.get('slit_review'):
            slit = record['slit_review']
            content += '<p>'+escape(slit['description'])+'</p>'
            content += ('<p class="qc-status-bad">Provisional wavelength calibration. '
                        'Host association unconfirmed. Wavelengths are topocentric vacuum Å.</p>')
            links[0] = page.download(Path(record['record_path']), 'Off-trace measurements')
        elif figures:
            content+=extraction_caption(record)
        search=spectral.get('aperture_search',{})
        if len(search.get('trials',[]))>1:
            content+='<p class="caption">Unresolved at ±20 px. Retried at ±10 px with the same masks and thresholds. Host association unconfirmed.</p>'
        if spectral['status'] in {'reduction_unavailable','unsupported_setup'}:
            content+='<p class="qc-status-bad">Spectral search blocked: '+escape(spectral['reason'])+'.</p>'
        candidate=record['ned'].get('candidate')
        if candidate and candidate['metadata'].get('z') is not None and spectral.get('z_heliocentric') is not None:
            difference=abs(float(candidate['metadata']['z'])-spectral['z_heliocentric'])
            if difference>.005:
                content+='<p class="qc-status-bad">NED and spectral redshifts disagree. Check the host association.</p>'
        if spectral.get('method')=='halpha_nii_complex' and spectral.get('z') is not None:
            sol=spectral['solutions'][0];fit=sol['groups'][0]
            content+='<p class="qc-status-bad">Provisional Hα+[N II] complex redshift: one blended complex, not three independent line groups. '
            content+='The fit shares redshift and width and fixes [N II] 6584/6548 = 3. '
            content+=f'Hα S/N {fit["halpha_snr"]:.1f}; [N II] 6584 S/N {fit["nii6584_snr"]:.1f}; '
            content+=f'Δχ² versus Hα alone {fit["delta_chi2_over_halpha_only"]:.1f}. '
            content+=f'Formal uncertainty in topocentric z: {sol["z_stat_error"]:.2g}. '
            content+='This is conditional on the line identity and ratio; wavelength, background and model systematics are excluded.</p>'
        elif spectral.get('z') is not None:
            sol=spectral['solutions'][0]
            content+='<p>Matched groups: '+escape(', '.join(sol['consistent_groups']))
            content+=f" ({sol['number_of_groups']} independent narrow groups)."
            content+=f" Uncertainty in z: {sol.get('z_error',sol['z_stat_error']):.2g}"
            content+=f" (inverse-variance fit error {sol['z_stat_error']:.2g} with blend floors"
            if sol.get('z_scatter_error') is not None:
                content+=f"; group-to-group standard error {sol['z_scatter_error']:.2g}"
            content+='); the larger of the two is quoted. Excludes wavelength, background and resampling systematics.</p>'
        content+='<p>'+ ' · '.join(links)+'</p>'
        if spectral['status']!='unsupported_setup':
            content+=page.figure(figures[0] if figures else None,title,full_width=True)
        if record.get('centred_record'):
            centred = record['centred_record']
            content += '<details><summary>Original centred search</summary>'
            content += page.download(Path(centred['record_path']), 'Centred measurements')
            for name in centred['figures']:
                if name.endswith('.jpg'):
                    content += page.figure(Path(name),title+' / centred aperture',full_width=True)
            content += review_section(page,centred)+'</details>'
        if review:
            content+='</div>'+review+'</div>'
        from .host_origin_report import origin_section
        content+=origin_section(page,record)
        content+='</article>'
        from .near_trace_report import near_trace_card
        content+=near_trace_card(page,record)
        from .trace_comparison_report import trace_comparison_cards
        content+=trace_comparison_cards(page,source=record)+'</div>'
    return content
