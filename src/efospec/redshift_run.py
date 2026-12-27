"""One-night redshift evidence with independent NED and spectral measurements."""
from pathlib import Path
from .paths import efospec_root, file_hashes_match
from .native_sky import wavelength_accepted
import json
import warnings

import numpy as np
from astropy.io import fits
from astropy.coordinates import SkyCoord,EarthLocation
from astropy.time import Time
from astropy import units as u

from .inventory import sha256
from .native_calibration import save_json
from .host_redshift import extract_2d_line_spectrum,measure_redshift,spatial_line_check

LINE_SEARCH_FWHM = {'Gr11':18., 'Gr13':35.}


def ned_candidate(header,directory):
    from .field_catalogues import fetch_catalogue
    query=fetch_catalogue('NED',[float(header['RA']),float(header['DEC'])],.5,directory,timeout=20)
    centre=SkyCoord(header['RA']*u.deg,header['DEC']*u.deg,frame='fk5',equinox='J2000').icrs
    rows=[]
    for source in query['rows']:
        if not source['galaxy_candidate']:continue
        separation=float(centre.separation(SkyCoord(source['ra']*u.deg,source['dec']*u.deg)).arcsec)
        if separation<=30:rows.append(dict(source,separation_arcsec=separation))
    rows.sort(key=lambda r:r['separation_arcsec'])
    return dict(status=query['status'],candidate=rows[0] if rows else None,candidates=rows,
        association='nearest catalogue galaxy within 30 arcsec of header pointing; not a confirmed host',
        query_file=str(directory/'NED.json'),query_sha256=sha256(directory/'NED.json'),
        reference_frame='heliocentric',coordinate_basis='science header RA/DEC; no slit-to-sky registration')


def heliocentric(z,header,error=None):
    from astropy.utils import iers
    # PypeIt's wave module disables this global age guard on import.
    # Keep EFOSpec's correction bounded without changing the caller's config.
    max_age=iers.conf.auto_max_age
    if max_age is None:
        max_age=iers.conf.__class__.auto_max_age.defaultvalue
    coord=SkyCoord(header['RA']*u.deg,header['DEC']*u.deg,frame='fk5',equinox='J2000').icrs
    location=EarthLocation.from_geodetic(header['ESO TEL GEOLON']*u.deg,header['ESO TEL GEOLAT']*u.deg,
                                        header['ESO TEL GEOELEV']*u.m)
    time=Time(header['MJD-OBS']+header['EXPTIME']/2/86400,format='mjd',scale='utc')
    with iers.conf.set_temp('auto_max_age',max_age), iers.conf.set_temp('auto_download',False), warnings.catch_warnings(record=True) as captured:
        refreshed=False
        try:
            correction=coord.radial_velocity_correction(kind='heliocentric',obstime=time,location=location).to_value(u.km/u.s)
        except ValueError as exc:
            if 'predictive values' not in str(exc):raise
            # Refresh expired Earth-orientation predictions, retaining Astropy's
            # freshness checks. Never suppress the age limit or invent a shift.
            with iers.conf.set_temp('auto_download',True):
                correction=coord.radial_velocity_correction(kind='heliocentric',obstime=time,location=location).to_value(u.km/u.s)
            refreshed=True
    factor=1+correction/299792.458
    converted=dict(z_heliocentric=float((1+z)*factor-1),
        correction_km_s=float(correction),mid_exposure_mjd=float(time.mjd),
        warnings=[str(w.message) for w in captured],iers_refreshed=refreshed,
        correction_method='Astropy heliocentric optical correction; multiplicative in 1+z')
    # The correction is multiplicative in 1+z, so the line-fit error scales with
    # the same factor. The correction's own error is far below it and omitted.
    if error is not None:
        converted['z_heliocentric_error']=float(error*factor)
    return converted


def selected_science(runs, manual_paths):
    """Use one product per raw exposure: selected manual, main run, rescue."""
    manual_paths={Path(p).resolve() for p in manual_paths}
    chosen={};superseded=[];stems={}
    for index,(folder,source) in enumerate(runs):
        priority=2 if Path(folder).resolve() in manual_paths else (1 if index==0 else 0)
        products=list(source['results'])
        delivered={str(Path(r['raw']).resolve()) for r in products}
        inputs=Path(folder)/'inputs.json'
        roles={f['path']:f['role'] for f in json.loads(inputs.read_text())['frames']} if inputs.exists() else {}
        for counts in source.get('review_counts',[]):
            if str(Path(counts['raw']).resolve()) in delivered or roles.get(counts['raw'])!='science':continue
            if counts['setup']['grism'] not in {'Gr11','Gr13'}:continue
            products.append(dict(counts,role='science',grism=counts['setup']['grism'],
                images_sha256=counts['product_sha256'][counts['images']],evidence_kind='review_counts'))
        for result in products:
            if result.get('role')!='science':continue
            result_priority=-1 if result.get('evidence_kind')=='review_counts' else priority
            raw=Path(result['raw']).resolve();stem=raw.stem
            if stem in stems and stems[stem]!=raw:
                raise ValueError('redshift output collision between different raw paths')
            stems[stem]=raw
            previous=chosen.get(raw)
            if previous is not None:
                rank,old_folder,old=previous
                if old['raw_sha256']!=result['raw_sha256']:
                    raise ValueError('conflicting raw hashes across reduction revisions')
                if rank==result_priority:
                    raise ValueError('ambiguous science products at the same selection priority')
                rejected=old if result_priority>rank else result
                superseded.append(dict(raw=str(raw),product=rejected['product']))
                if result_priority<rank:continue
            chosen[raw]=(result_priority,folder,result)
    return [(folder,result) for _,folder,result in chosen.values()],superseded


def catalogue_only_sources(runs, selected):
    """Failed science exposures absent from the selected spectral products."""
    delivered={str(Path(r['raw']).resolve()) for _,r in selected}
    missing={}
    for folder,run in runs:
        inputs=Path(folder)/'inputs.json'
        if not inputs.exists():continue
        frames={str(Path(f['path']).resolve()):f for f in json.loads(inputs.read_text())['frames']
                if f['role']=='science' and 'duplicate_of' not in f}
        for failure in run.get('errors',[])+run.get('skipped',[]):
            raw=str(Path(failure['path']).resolve())
            if raw in delivered or raw not in frames:continue
            entry=missing.setdefault(raw,dict(raw=raw,raw_sha256=frames[raw]['sha256'],
                object=frames[raw]['metadata']['OBJECT'],reasons=[]))
            reason=failure.get('error') or failure.get('reason') or failure.get('code','Reduction unavailable')
            if reason not in entry['reasons']:entry['reasons'].append(reason)
    return list(missing.values())


def measure_night(night,output,*,project_root='.',rescue=None,raw_names=None,cached_ned=None):
    def lookup(raw, header, directory):
        if cached_ned is None:
            return ned_candidate(header, directory)
        prior = cached_ned.get(Path(raw).name)
        if not prior or sha256(Path(prior['query_file'])) != prior['query_sha256']:
            raise ValueError('Verified saved NED query unavailable')
        return prior
    from .run_record import snapshot_sources
    root=efospec_root(project_root, night)
    pointer=json.loads((root/'nightly/current.json').read_text())
    if pointer['night']!=night:raise ValueError('night mismatch')
    parent=root/'nightly'/pointer['revision']/'reduction';run=json.loads((parent/'run.json').read_text())
    from .manual_recovery_report import selected_manual_recoveries
    manuals=selected_manual_recoveries(parent)
    runs=[(parent,run)]+manuals
    automatic_rescue=rescue is None;excluded_rescue=None
    if rescue is None and (root/'rescue/current.json').exists():
        saved=json.loads((root/'rescue/current.json').read_text())
        rescue=(root/saved['path']).resolve()
        if saved['night']!=night or not rescue.is_relative_to(root/'rescue') or sha256(rescue/'run.json')!=saved['run_sha256']:
            raise ValueError('invalid current rescue pointer')
    if rescue:
        rescue=Path(rescue).resolve();extra=json.loads((rescue/'run.json').read_text())
        if extra['night']!=night or extra['parent_sha256']!=sha256(parent/'run.json'):
            if not automatic_rescue:raise ValueError('rescue parent mismatch')
            excluded_rescue=dict(path=str(rescue),reason='previous reduction revision');rescue=None
        else:runs.append((rescue,extra))
    from .redshift_report import evidence_inside_night
    output=Path(output).resolve()
    if not evidence_inside_night(output,root):raise ValueError('redshift evidence must stay inside dated QC')
    from .slit_review_report import load_slit_selection
    _, reviewed = load_slit_selection(parent.parent, run)
    candidates = runs + reviewed
    if raw_names and (parent.parent/'report-products.json').is_file():
        from .epoch_report import EpochPage
        from .retained_reductions import saved_groups,attempted
        already = {p for p,_ in candidates}
        for folder,group,hashes in saved_groups(EpochPage(root),parent.parent,run):
            if folder in already or not any(Path(raw).name in raw_names for raw in attempted(group)):
                continue
            if any(sha256(Path(path)) != digest for path,digest in hashes.items()):
                raise ValueError('Retained host-search product changed')
            candidates.append((folder,group))
    selected,superseded=selected_science(candidates,[p for p,_ in manuals + reviewed])
    output.mkdir(parents=True,exist_ok=False)
    manifest=dict(night=night,excluded_rescue=excluded_rescue,method='independent_2d_emission_line_redshifts',status='running',results=[],errors=[],
        parent_run_sha256={str(p/'run.json'):sha256(p/'run.json') for p,_ in runs},source_sha256=snapshot_sources(output),
        superseded_science=superseded,
        limitations=['Automatic line-system candidates, not confirmed hosts.','No NED prior enters spectral fitting.','Formal errors exclude wavelength, background and resampling systematics.','Search covers -0.003 <= z <= 1 and optical emission lines; absorption-only galaxies may have no estimate.'])
    if raw_names is not None:
        manifest['raw_names'] = sorted(raw_names)
        pointer = root/'QC/redshift-current.json'
        if pointer.is_file():
            previous = json.loads(pointer.read_text())
            prior = (root/previous['path']).resolve()
            if not evidence_inside_night(prior,root) or previous['sha256'] != sha256(prior):
                raise ValueError('Previous host evidence changed')
            saved = json.loads(prior.read_text())
            if saved['night']==night and file_hashes_match(saved['parent_run_sha256'],manifest['parent_run_sha256']):
                manifest['previous'] = previous
    save_json(output/'redshifts.json',manifest)
    for folder,result in selected:
        if raw_names is not None and Path(result['raw']).name not in raw_names:
            continue
        directory=output/Path(result['raw']).stem;directory.mkdir()
        try:
            if sha256(Path(result['raw']))!=result['raw_sha256']:raise ValueError('raw exposure changed')
            if result.get('evidence_kind')=='review_counts' and sha256(Path(result['product']))!=result['product_sha256'][result['product']]:
                raise ValueError('review-count spectrum changed')
            image=Path(result['images']) if result.get('images') else Path(result['native_spec1d']).parent/(Path(result['product']).name[:-7]+'_images.npz')
            if sha256(image)!=result['images_sha256']:raise ValueError('native images changed')
            with np.load(image) as a:arrays={k:a[k] for k in a.files}
            from .host_line_review import save_review
            from .host_origin import save_origin_check
            if result['grism'] not in LINE_SEARCH_FWHM:
                reason=f"No configured line-search resolution for {result['grism']}; no spectral fit attempted"
                record=dict(object=result['object'],raw=result['raw'],raw_sha256=result['raw_sha256'],
                    evidence_kind='unsupported_setup',grism=result['grism'],
                    product=result['product'],product_sha256=sha256(Path(result['product'])),
                    images=str(image),images_sha256=sha256(image),
                    spectral=dict(status='unsupported_setup',z=None,reason=reason),
                    ned=lookup(result['raw'],fits.getheader(result['raw']),directory/'catalogue'),
                    figures={},host_identified=False,reference_frame='heliocentric')
                extracted=extract_2d_line_spectrum(arrays,radius=20.)
                record['host_review']=save_review(record,extracted,None,directory)
                record['host_origin']=save_origin_check(record,arrays,directory)
                path=directory/'redshift.json';save_json(path,record)
                manifest['results'].append(dict(object=result['object'],raw=result['raw'],path=str(path),sha256=sha256(path)))
                save_json(output/'redshifts.json',manifest)
                print(result['object'],'unsupported_setup:',reason,flush=True)
                continue
            if result.get('evidence_kind')=='review_counts':
                # Counts packets store raw coordinates; the legacy redshift
                # display uses the trimmed-detector origin (raw minus 99).
                arrays['spatial_origin']=int(arrays['raw_x_origin'])-99
            fwhm=LINE_SEARCH_FWHM[result['grism']]
            from .trace_line_search import search_trace_lines
            spectral,extracted,aperture_trials=search_trace_lines(arrays,fwhm)
            header=fits.getheader(result['raw'])
            wavelength_validated=wavelength_accepted(result['sky_flexure'])
            spectral['wavelength_validated']=wavelength_validated
            spectral['wavelength_warnings']=result['sky_flexure'].get('warnings',[])
            spectral['wavelength_acceptance_policy']=result['sky_flexure'].get('validation_policy',
                'raw-arc-only' if result.get('evidence_kind')=='review_counts' else 'three-line')
            spectral['diagnostic_6363_error']=result['sky_flexure'].get('diagnostic_6363_error')
            spectral['method_parameters']=dict(nominal_fwhm_angstrom=fwhm,aperture_radius_pixels=float(extracted['aperture_radius_pixels']),
                aperture_policy='Complete unmasked aperture only; reject partial sums',
                sky_method='Row-wise spatial median beyond 40 pixels from trace; independent of delivered PypeIt sky',
                minimum_independent_groups=3,minimum_line_snr=5.,minimum_delta_chi2=30.,
                search_range=[-.003,1.],redshift_error='fit covariance with unresolved-blend centroid floors; excludes wavelength and background systematics')
            spectral['wavelength_systematic_error']=None
            from .halpha_redshift import COMPLEX_RULES
            spectral['method_parameters']['alternative_halpha_nii_complex']=COMPLEX_RULES.copy()
            spectral['wavelength_warning']='unknown wavelength systematic error' if not wavelength_validated else 'sky check passed; full calibration covariance unavailable'
            if spectral['z'] is not None:
                spectral.update(heliocentric(spectral['z'],header,
                                             spectral['solutions'][0].get('z_error')))
                spectral['status']='candidate' if wavelength_validated else 'provisional_wavelength'
            record=dict(object=result['object'],raw=result['raw'],raw_sha256=result['raw_sha256'],
                evidence_kind=result.get('evidence_kind','calibrated_spectrum'),
                product=result['product'],product_sha256=sha256(Path(result['product'])),
                images=str(image),images_sha256=sha256(image),spectral=spectral,
                ned=lookup(result['raw'],header,directory/'catalogue'),reference_frame='heliocentric',
                input_wavelength_medium='air',fit_wavelength_medium='vacuum',host_identified=False)
            # Optional diagnostic: only extract a pair after a localized nearby
            # 2D feature passes the gate. Its conditional z never enters spectral.
            from .host_comparison import run_comparison
            record['host_comparison']=run_comparison(root,night,record,arrays,extracted,fwhm)
            np.savez_compressed(directory/'line-spectrum.npz',**extracted)
            record['diagnostic_arrays']=str(directory/'line-spectrum.npz')
            record['diagnostic_arrays_sha256']=sha256(directory/'line-spectrum.npz')
            record['aperture_diagnostics']={}
            for trial in aperture_trials:
                path=directory/f"line-spectrum-radius{trial['aperture_radius_pixels']:g}.npz"
                np.savez_compressed(path,**trial)
                record['aperture_diagnostics'][str(path)]=sha256(path)
            from .redshift_plots import plot_redshift
            record['figures']=plot_redshift(record,extracted,directory)
            record['host_review']=save_review(record,extracted,fwhm,directory)
            record['host_origin']=save_origin_check(record,arrays,directory)
            path=directory/'redshift.json';save_json(path,record)
            manifest['results'].append(dict(object=result['object'],raw=result['raw'],path=str(path),sha256=sha256(path)))
            print(result['object'],spectral['status'],spectral.get('z_heliocentric'),flush=True)
        except Exception as exc:
            import traceback
            (directory/'error.log').write_text(traceback.format_exc())
            manifest['errors'].append(dict(object=result['object'],raw=result['raw'],error=str(exc)))
            print('ERROR',result['object'],str(exc),flush=True)
        save_json(output/'redshifts.json',manifest)
    for item in catalogue_only_sources(candidates,selected):
        if raw_names is not None and Path(item['raw']).name not in raw_names:
            continue
        directory=output/Path(item['raw']).stem;directory.mkdir(exist_ok=True)
        try:
            if sha256(Path(item['raw']))!=item['raw_sha256']:raise ValueError('raw exposure changed')
            record=dict(object=item['object'],raw=item['raw'],raw_sha256=item['raw_sha256'],
                evidence_kind='catalogue_only',spectral=dict(status='reduction_unavailable',z=None,
                    wavelength_validated=False,reason='; '.join(item['reasons'])),
                ned=lookup(item['raw'],fits.getheader(item['raw']),directory/'catalogue'),
                figures={},host_identified=False,reference_frame='heliocentric')
            path=directory/'redshift.json';save_json(path,record)
            manifest['results'].append(dict(object=item['object'],raw=item['raw'],path=str(path),sha256=sha256(path)))
            print(item['object'],'catalogue only; spectral search blocked:',record['spectral']['reason'],flush=True)
        except Exception as exc:
            manifest['errors'].append(dict(object=item['object'],raw=item['raw'],error=str(exc)))
    if raw_names:
        done = {Path(row['raw']).name for row in manifest['results']+manifest['errors']}
        for missing in set(raw_names)-done:
            manifest['errors'].append(dict(raw=missing,error='Requested host spectrum unavailable'))
    manifest['status']='partial' if manifest['errors'] else 'complete';save_json(output/'redshifts.json',manifest)
    return manifest


def activate_measurements(directory, *, project_root='.', render=True):
    """Publish a completed measurement revision into the same-night report."""
    from datetime import datetime,timezone
    from shutil import copy2
    from .epoch_report import EpochPage,build_epoch_page
    from .redshift_report import load_redshifts
    directory=Path(directory).resolve();path=directory/'redshifts.json'
    manifest=json.loads(path.read_text());root=efospec_root(project_root, manifest['night'])
    from .redshift_report import evidence_inside_night
    if not evidence_inside_night(directory,root):raise ValueError('redshift evidence outside dated QC')
    if manifest['status']!='complete':raise ValueError('redshift run must complete before promotion')
    current=json.loads((root/'nightly/current.json').read_text())
    parent=root/'nightly'/current['revision']/'reduction';rescue=None
    if (root/'rescue/current.json').exists():
        saved=json.loads((root/'rescue/current.json').read_text());rescue=(root/saved['path']).resolve()
        if sha256(rescue/'run.json')!=saved['run_sha256']:raise ValueError('rescue pointer changed')
        extra=json.loads((rescue/'run.json').read_text())
        if extra.get('parent_sha256')!=sha256(parent/'run.json'):rescue=None
    from .manual_recovery_report import selected_manual_recoveries
    manuals=[p for p,_ in selected_manual_recoveries(parent)]
    expected={str(p/'run.json'):sha256(p/'run.json') for p in [parent,rescue]+manuals if p is not None}
    if not file_hashes_match(manifest['parent_run_sha256'], expected):raise ValueError('measurements do not match current accepted/rescue reductions')
    pointer=root/'QC/redshift-current.json';previous=pointer.read_bytes() if pointer.exists() else None
    archive=directory/'previous-report'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S-redshift-update')
    archive.mkdir(parents=True,exist_ok=False)
    if previous is not None:copy2(pointer,archive/pointer.name)
    if (root/'index.html').exists():
        portable=root/'index-portable.html'
        if portable.exists() and 'data-report-assets="local"' in (root/'index.html').read_text():
            # An archived compact page would resolve assets relative to the
            # archive folder. Preserve its self-contained counterpart as index.
            copy2(root/'index.html',archive/'index-local.html')
            copy2(portable,archive/'index.html')
        else:copy2(root/'index.html',archive/'index.html')
    try:
        pointer.parent.mkdir(parents=True,exist_ok=True)
        save_json(pointer,dict(night=manifest['night'],path=str(path.relative_to(root)),sha256=sha256(path)))
        # Fail closed on changed products, plots or provenance before rendering.
        load_redshifts(EpochPage(root),parent,rescue,manuals=manuals)
        if render:
            return build_epoch_page(manifest['night'],project_root)
    except Exception:
        if previous is None:pointer.unlink(missing_ok=True)
        else:pointer.write_bytes(previous)
        raise
