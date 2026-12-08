"""Provisional single-complex redshifts with explicit [N II] evidence gates."""
import numpy as np
from scipy.optimize import least_squares
from scipy.special import erf
from .host_redshift import TERRESTRIAL_WINDOWS
from .telluric_model import pixel_edges

COMPLEX_RULES=dict(nii_ratio=3.,minimum_halpha_snr=5.,minimum_nii6584_snr=5.,
    minimum_delta_chi2_over_halpha_only=30.,maximum_reduced_chi2=3.,
    requires_localized_emission=True,requires_distinct_spatial_component=False,
    status='provisional candidate only; host association unconfirmed')


def fit_complex(wave, flux, error, z0, fwhm):
    """Pixel-integrated common-velocity Halpha/[N II], F6584/F6548 fixed to 3.

    Compare against a separately optimized Halpha-only model. This is a local
    identification test, not a calibrated global false-positive probability.
    """
    wave,flux,error=[np.asarray(a,float) for a in (wave,flux,error)]
    rest=np.array([6549.86,6564.61,6585.27]);centre=rest[1]*(1+z0)
    edges=pixel_edges(wave)
    region=abs(wave-centre)<max(130.,4*fwhm)
    good=region&np.isfinite(flux)&np.isfinite(error)&(error>0)
    for lo,hi in TERRESTRIAL_WINDOWS:
        good&=~((wave>lo)&(wave<hi))
    # All three cores, not just Halpha, need usable unmasked coverage.
    for c in rest*(1+z0):
        core=abs(wave-c)<fwhm/2
        if core.sum()<2 or np.sum(good&core)<.8*core.sum():
            raise ValueError('Masked or missing Halpha/[N II] core')
    if good.sum()<30 or centre-130<wave.min() or centre+130>wave.max():
        raise ValueError('Insufficient blend and continuum coverage')
    w=wave[good];lo=edges[:-1][good];hi=edges[1:][good]
    scale=np.median(error[good]);y=flux[good]/scale;e=error[good]/scale
    x=(w-centre)/130;step=np.median(np.diff(wave))
    def profiles(z,sigma):
        c=rest*(1+z)
        return .5*(erf((hi[:,None]-c)/(2**.5*sigma))-erf((lo[:,None]-c)/(2**.5*sigma)))/(hi-lo)[:,None]
    def model(p):
        return profiles(p[0],p[1])@np.array([p[3]/3,p[2],p[3]])+p[4]+p[5]*x
    def null(p):
        return profiles(p[0],p[1])[:,1]*p[2]+p[3]+p[4]*x
    continuum=np.median(y);amp=max(np.max(y)-continuum,1)*fwhm
    lower=[z0-.002,max(step/2,1.),0,0,-np.inf,-np.inf]
    upper=[z0+.002,fwhm, np.inf,np.inf,np.inf,np.inf]
    fit=least_squares(lambda p:(model(p)-y)/e,[z0,fwhm/2.355,amp,amp/3,continuum,0],
                      bounds=(lower,upper),x_scale='jac',max_nfev=2000)
    nullfit=least_squares(lambda p:(null(p)-y)/e,[z0,fwhm/2.355,amp,continuum,0],
        bounds=([lower[i] for i in (0,1,2,4,5)],[upper[i] for i in (0,1,2,4,5)]),x_scale='jac',max_nfev=2000)
    singular=np.linalg.svd(fit.jac,compute_uv=False)
    if not fit.success or not nullfit.success or singular[-1]<singular[0]*1e-9:
        raise ValueError('Unconstrained complex fit')
    chi2=float(fit.fun@fit.fun/(len(y)-len(fit.x)))
    cov=np.linalg.inv(fit.jac.T@fit.jac)*max(1.,chi2)
    uncertainties=np.sqrt(np.diag(cov))
    delta=float(nullfit.fun@nullfit.fun-fit.fun@fit.fun)
    ha_snr=float(fit.x[2]/uncertainties[2]);nii_snr=float(fit.x[3]/uncertainties[3])
    bounded=bool(np.any(fit.active_mask) or abs(fit.x[0]-z0)>.0019 or
                 fit.x[1]<lower[1]*1.02 or fit.x[1]>upper[1]*.98)
    passed=ha_snr>=5 and nii_snr>=5 and delta>=30 and not bounded and chi2<=3
    return dict(passed=bool(passed),z=float(fit.x[0]),z_stat_error=float(uncertainties[0]),
        halpha_snr=ha_snr,nii6584_snr=nii_snr,delta_chi2_over_halpha_only=delta,
        reduced_chi2=chi2,at_bound=bounded,fwhm_angstrom=float(fit.x[1]*2.35482),
        nii_ratio_6584_to_6548=3.,wavelength_medium='vacuum',reference_frame='topocentric',
        observed_vacuum_angstrom=(rest*(1+fit.x[0])).tolist(),
        wave=w.tolist(),counts=(y*scale).tolist(),sigma=(e*scale).tolist(),model=(model(fit.x)*scale).tolist(),
        uncertainty_scope='Local covariance conditional on identity, common width and fixed 3:1 ratio; excludes wavelength and model systematics')


def localized_complex(extracted, candidate):
    """Require 2D line excess, without requiring separation from the SN trace.

    Pair extraction has a different contract and still requires two distinct
    spatial apertures. This check neither extracts a pair nor identifies a host.
    """
    ha=next((r for r in candidate['spatial']['groups'] if r['group']=='Halpha_NII'),None)
    if ha is None or ha['snr']<5:
        raise ValueError('No significant localized Halpha-hypothesis emission in 2D')
    wave=extracted['wave_vacuum']
    on=abs(wave-6564.61*(1+candidate['z_halpha_hypothesis']))<35
    if not np.any(on):raise ValueError('Halpha outside wavelength coverage')
    trace=float(np.median(extracted['trace'][on])+extracted['spatial_pixel'][0])
    offset=float(ha['peak_spatial_pixel']-trace)
    if abs(offset)>extracted['aperture_radius_pixels']:
        raise ValueError('Line excess lies outside the searched trace aperture')
    return dict(trace_raw=trace+99,emission_peak_raw=ha['peak_spatial_pixel']+99,
        offset_from_trace_pixels=offset,spatial_snr=ha['snr'],
        selection='Localized line excess within the trace aperture; no minimum spatial separation',
        host_association='unconfirmed')


def add_complex_candidate(spectral, extracted, fwhm):
    """Try only after the blind multi-group search finds no reliable system.

    Ambiguous or spatially rejected multi-group solutions are never overridden.
    Localized emission may coincide with the trace; catalogue z is never consulted.
    """
    if spectral['status']!='no_reliable_line_system':return spectral
    from .host_comparison import line_hypotheses
    result=dict(spectral);attempts=[];passed=[]
    result['method_parameters']=dict(spectral.get('method_parameters',{}),
                                    alternative_halpha_nii_complex=COMPLEX_RULES.copy())
    for candidate in line_hypotheses(extracted,fwhm):
        attempt=dict(seed=candidate['z_halpha_hypothesis'])
        try:
            geometry=localized_complex(extracted,candidate)
            fit=fit_complex(extracted['wave_vacuum'],extracted['counts'],extracted['sigma'],
                            candidate['z_halpha_hypothesis'],fwhm)
            attempt.update(fit=fit,geometry=geometry,status='candidate' if fit['passed'] else 'rejected')
            if fit['passed']:passed.append(attempt)
        except ValueError as exc:
            attempt.update(status='rejected',reason=str(exc))
        attempts.append(attempt)
    result['halpha_nii_attempts']=attempts
    if len(passed)!=1:
        result['halpha_nii_status']='ambiguous' if len(passed)>1 else 'no_supported_complex'
        return result
    fit=passed[0]['fit'];group=dict(fit,group='Halpha_NII',snr=fit['halpha_snr'])
    solution=dict(z=fit['z'],z_error=fit['z_stat_error'],z_stat_error=fit['z_stat_error'],
        z_error_basis=fit['uncertainty_scope'],groups=[group],consistent_groups=['Halpha_NII'],number_of_groups=1)
    result.update(status='candidate',z=fit['z'],solutions=[solution],
        method='halpha_nii_complex',halpha_nii_status='provisional_candidate',
        previous_search_status=spectral['status'],
        spatial_validation=dict(passed=True,method='localized Halpha complex; separation not required',
            geometry=passed[0]['geometry']),
        candidate_warning='One blended complex, not three independent line groups; astrophysical identity and systematic errors require review')
    return result
