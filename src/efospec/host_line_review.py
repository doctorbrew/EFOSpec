"""Bounded exploratory host-line review; never changes accepted redshifts.

Fixed apertures and finite seed budgets prevent an open-ended search for a
preferred answer. Local fit statistics are not global false-alarm probabilities.
Catalogue information is deliberately absent from this interface.
"""
import numpy as np
from scipy.ndimage import gaussian_filter1d, median_filter
from scipy.signal import find_peaks
from .offset_lines import review_offsets
from .host_redshift import ANCHORS, GROUPS, TERRESTRIAL_WINDOWS, fit_group, spatial_line_check, sum_trace_aperture


def review_lines(extracted, fwhm):
    """Retain weak peaks, +/-6/10/20 checks and at most three pair hypotheses.

    Without a configured resolution only display peaks and spatial profiles;
    four-pixel smoothing is explicitly not an instrumental-resolution estimate.
    Masked peaks remain visible but cannot seed or support a fitted pair.
    """
    trials=[sum_trace_aperture(extracted,r) for r in (6.,10.,20.)]
    a=trials[1];w,f,e=[np.asarray(a[k],float) for k in ('wave_vacuum','counts','sigma')]
    step=float(np.median(np.diff(w)))
    width=float(fwhm) if fwhm is not None else 4*step
    if not np.isfinite(width) or width<=0:raise ValueError('invalid review smoothing width')
    result=dict(schema_version=1,status='review_only' if fwhm is not None else 'visual_review_only',
        accepted_redshift=None,reference_frame='topocentric',wavelength_medium='vacuum',
        resolution_fwhm_angstrom=fwhm,smoothing_width_angstrom=width,features=[],hypotheses=[],rejected_hypotheses=[],
        policy=dict(aperture_radii_pixels=[6,10,20],seed_aperture_radius_pixels=10,
                    peak_threshold=3.,peak_prominence=2.,maximum_peaks=12,maximum_seeds=72,
                    minimum_fit_snr=3.,minimum_delta_chi2=9.,maximum_hypotheses=3),
        limitations=['Exploratory local significance only; correlated aperture and identity trials are not calibrated global significance.',
                     'No accepted redshift or host association; production gates and delivered spectra are unchanged.',
                     'Sky, wavelength and resampling systematics are not included.',
                     'Unsupported resolution: four-pixel display smoothing only; no line fits.' if fwhm is None else
                     'Independent free-amplitude line fits; inspect doublet ratios and atmospheric band edges.'])
    result["offset_review"]=review_offsets(extracted, fwhm)
    good=np.isfinite(f)&np.isfinite(e)&(e>0)
    if good.sum()<100:
        result['status']='insufficient_data';return result
    filled=np.interp(w,w[good],f[good]);err=np.interp(w,w[good],e[good])
    kernel=max(1.,width/2.355/step)
    statistic=gaussian_filter1d((filled-median_filter(filled,61))/err,kernel)*np.sqrt(2*np.sqrt(np.pi)*kernel)
    statistic[~good]=0
    blocked=np.zeros(len(w),bool)
    for lo,hi in TERRESTRIAL_WINDOWS:blocked|=(w>lo)&(w<hi)
    peaks,_=find_peaks(statistic,height=3,prominence=2,distance=max(2,int(width/step)))
    for peak in sorted(peaks,key=lambda p:statistic[p],reverse=True)[:12]:
        centre=float(w[peak]);sp=spatial_line_check(a,dict(groups=[dict(group='feature',observed_vacuum_angstrom=[centre])],consistent_groups=['feature']),width)
        checks=[]
        for trial in trials:
            ok=np.isfinite(trial['counts'])&np.isfinite(trial['sigma'])&(trial['sigma']>0)
            on=abs(w-centre)<=width/2
            snr=None
            if ok.sum()>=100 and on.any() and np.all(ok[on]):
                values=np.interp(w,w[ok],trial['counts'][ok]);residual=values-median_filter(values,61)
                snr=float(residual[on].sum()/np.sqrt(np.sum(trial['sigma'][on]**2)))
            checks.append(dict(radius_pixels=float(trial['aperture_radius_pixels']),box_snr=snr))
        result['features'].append(dict(wave_vacuum_angstrom=centre,template_snr=float(statistic[peak]),
            terrestrial_overlap=bool(any(centre+width/2>lo and centre-width/2<hi for lo,hi in TERRESTRIAL_WINDOWS)),
            spatial=sp['groups'],apertures=checks))
    if fwhm is None:return result
    masked_f=np.where(blocked,np.nan,f);masked_e=np.where(blocked,np.nan,e);seeds=[]
    for feature in result['features']:
        if feature['terrestrial_overlap']:continue
        for rest in ANCHORS.values():
            z=feature['wave_vacuum_angstrom']/rest-1
            if -.003<=z<=1 and all(abs(z-other)>.0015 for other in seeds):seeds.append(z)
    candidates=[]
    for z in seeds[:72]:
        fits=[fit_group(w,masked_f,masked_e,z,name,fwhm) for name in GROUPS]
        fits=[g for g in fits if g and g['snr']>=3 and g['delta_chi2']>=9 and not g['width_bound']
              and g['core_coverage']>=.75 and abs(g['z']-z)<.00195]
        if len(fits)<2:continue
        median=float(np.median([g['z'] for g in fits]))
        fits=[g for g in fits if abs(g['z']-median)*np.mean(g['rest_vacuum_angstrom'])<=.35*fwhm]
        if len(fits)<2:continue
        spatial=spatial_line_check(a,dict(groups=fits,consistent_groups=[g['group'] for g in fits]),fwhm)
        weak=[g for g in spatial['groups'] if g['snr']>=3]
        coherent=max(([g for g in weak if abs(g['peak_spatial_pixel']-anchor['peak_spatial_pixel'])<=5] for anchor in weak),key=len,default=[])
        warnings=['Tentative identity hypothesis, not an accepted redshift.']
        if len(coherent)<2:warnings.append('Fewer than two spatially coherent groups at local SNR >=3.')
        for g in fits:
            if g['chi2_reduced']>3:warnings.append(g['group']+': poor local fit (reduced chi-square >3).')
            if g['group']=='OIII' and g['component_snr'][1]<3:
                warnings.append('OIII: 5007 component is weak; do not treat the doublet as corroboration.')
            if any(np.any((np.array(g['observed_vacuum_angstrom'])+fwhm>lo)&(np.array(g['observed_vacuum_angstrom'])-fwhm<hi)) for lo,hi in TERRESTRIAL_WINDOWS):
                warnings.append(g['group']+': near a terrestrial exclusion band; inspect residuals.')
        candidates.append(dict(z_hypothesis=float(np.median([g['z'] for g in fits])),groups=fits,
            spatial=spatial,weak_spatially_coherent_groups=[g['group'] for g in coherent],warnings=warnings,
            score=float(sum(min(g['snr'],10)**2 for g in fits))))
    for candidate in sorted(candidates,key=lambda c:c['score'],reverse=True):
        destination=result['hypotheses'] if len(candidate['weak_spatially_coherent_groups'])>=2 else result['rejected_hypotheses']
        if len(destination)<3 and all(abs(candidate['z_hypothesis']-other['z_hypothesis'])>.0015 for other in destination):
            destination.append(candidate)
    return result


def save_review(record, extracted, fwhm, directory):
    """Save immutable evidence under its parent redshift revision."""
    from pathlib import Path
    from .native_calibration import save_json
    from .inventory import sha256
    from .host_review_plots import plot_review
    directory=Path(directory)/'host-review';directory.mkdir()
    review=review_lines(extracted,fwhm)
    review['object']=record['object'];review['raw']=record['raw']
    review['inputs']={record[k]:record[k+'_sha256'] for k in ('raw','product','images')}
    selected=sum_trace_aperture(extracted,10.)
    arrays=directory/'review-spectrum.npz';np.savez_compressed(arrays,**selected)
    review['arrays']=str(arrays);review['arrays_sha256']=sha256(arrays)
    review['figures']=plot_review(record,review,selected,directory)
    path=directory/'review.json';save_json(path,review)
    return dict(path=str(path),sha256=sha256(path))
