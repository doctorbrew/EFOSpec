"""Display saved diagnostic line reviews without promoting automatic redshifts."""
import json
from html import escape
from pathlib import Path

from .inventory import sha256


def load_review(page, source):
    pointer = page.root/'QC/near-trace-lines-current.json'
    if not pointer.exists():
        return None
    index = json.loads(pointer.read_text())
    if index['night'] != page.night:
        raise ValueError('Near-trace review night mismatch')
    entry = index['records'].get(source['raw'])
    if entry is None:
        return None
    path = (page.root/entry['path']).resolve()
    if not path.is_relative_to((page.root/'QC').resolve()) or sha256(path) != entry['sha256']:
        raise ValueError('Near-trace review record changed or outside dated QC')
    review = json.loads(path.read_text())
    if review['night'] != page.night or review['object'] != source['object']:
        raise ValueError('Near-trace review source mismatch')
    if (review['parent_record_sha256'] != sha256(Path(source['record_path']))
            or Path(review['parent_record']).resolve() != Path(source['record_path']).resolve()):
        raise ValueError('Near-trace review belongs to an earlier host-evidence revision')
    for key in ('raw', 'product', 'images', 'diagnostic_arrays'):
        if (Path(review[key]).resolve() != Path(source[key]).resolve()
                or review[key+'_sha256'] != source[key+'_sha256']
                or sha256(Path(review[key])) != review[key+'_sha256']):
            raise ValueError('Near-trace review input changed: '+key)
    artifacts = dict(review['figures'])
    artifacts[review['spectrum']] = review['spectrum_sha256']
    artifacts[review['background_file']] = review['background_sha256']
    for name, digest in artifacts.items():
        artifact = Path(name).resolve()
        if not artifact.is_relative_to(path.parent) or sha256(artifact) != digest:
            raise ValueError('Near-trace review artifact changed or outside its revision')
    return path, review


def near_trace_card(page, source):
    try:
        saved = load_review(page, source)
        if saved is not None:
            from .report_display import display_figures
            saved_figures = display_figures(page, 'near_trace', saved[0], saved[1]['figures'])
    except (OSError, ValueError, KeyError) as exc:
        return '<p class="qc-status-bad">Near-trace line review unavailable: '+escape(str(exc))+'.</p>'
    if saved is None:
        return ''
    path, review = saved
    from .epoch_report import _table
    labels = {'OIII': ['[O III] 4959', '[O III] 5007'],
              'Halpha_NII': ['[N II] 6548', 'Hα', '[N II] 6584'],
              'Halpha': ['Hα (conditional)'], 'Hbeta': ['Hβ'], 'Hgamma': ['Hγ']}
    rows = []
    for group in review['groups']:
        for i, centre in enumerate(group['observed_vacuum_angstrom']):
            snr = group['component_snr'][i]
            coverage = group.get('component_core_coverage', [1.]*len(group['component_snr']))[i]
            measured = (snr >= 3 and coverage >= .75 and not group['width_at_bound'] and not group['centroid_at_bound'])
            value = (f"{centre:.1f} ± {group['observed_centroid_stat_error_angstrom'][i]:.1f}"
                     if measured else 'Unconstrained / weak')
            note = ('Used in diagnostic z' if measured and group['group'] in review['primary_groups']
                    else 'Diagnostic only')
            if group['group'] == 'Halpha_NII':
                note += '; telluric overlap'
            if coverage < .75:
                note += '; masked line core'
            rows.append([escape(labels.get(group['group'], [group['group']]*len(group['component_snr']))[i]),
                         value, f'{snr:.1f}', f"{group['observed_fwhm_angstrom']:.1f}", note])
    title = review['object']+' / Emission close to the SN trace'
    result = '<article class="exposure"><h3>'+escape(title)+'</h3>'
    result += '<p class="qc-status-bad">Diagnostic follow-up; automatic acceptance and adopted host redshift are unchanged. '
    result += escape(review['interpretation'])+'</p>'
    result += (f"<p>Emission-line z (heliocentric): {review['z_heliocentric']:.5f} ± "
               f"{review['z_heliocentric_error']:.5f} (formal). "
               f"Topocentric z: {review['z_topocentric']:.5f}. "
               f"Aperture/background trials span topocentric z = {review['z_trial_range'][0]:.5f}–"
               f"{review['z_trial_range'][1]:.5f}; this range is a sensitivity check, not a confidence interval.</p>")
    result += _table(['Line', 'Observed vacuum λ (Å)', 'Fit S/N', 'Observed FWHM (Å)', 'Use'], rows)
    result += ('<p class="caption">Local pixel-integrated Gaussian fits in count-level apertures. '
               'Spatial background: bounded two-sided PypeIt fit, 30 pixels per side, spatial degree 1. '
               'Errors exclude calibration, slit illumination and full background/resampling covariance. '
               'Widths are observed, not deconvolved. Weak model components are not detections. '
               'The dashed black line marks the SN trace; red shows line excess and blue the scaled continuum. '
               'The pre-processed 2D panels show local-continuum-subtracted data. '
               'Each 2D panel has its own display stretch; compare morphology, not colours between panels.</p>')
    figure = next(Path(p) for p in saved_figures if p.endswith('.jpg'))
    result += page.figure(figure, title, full_width=True)
    links = [page.download(path, 'Near-trace measurements and provenance'),
             page.download(Path(review['spectrum']), 'Diagnostic count spectrum')]
    links += [page.download(Path(p), 'Near-trace figure PDF') for p in saved_figures if p.endswith('.pdf')]
    return result+'<p>'+' · '.join(links)+'</p></article>'
