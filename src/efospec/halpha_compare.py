"""Experimental Halpha/[N II] profile comparison on native spectral samples.

Inputs are separately reviewed extractions, not an automatic host subtraction.
No classification or deblending claim is made from the fitted width difference.
"""
import numpy as np
from scipy.optimize import least_squares
from scipy.special import erf
from .telluric_model import pixel_edges


def fit_profile(wave, flux, sigma, valid, *, redshift, medium, lsf_fwhm):
    wave=np.asarray(wave,float);edges=pixel_edges(wave)
    flux,sigma,valid=np.asarray(flux,float),np.asarray(sigma,float),np.asarray(valid,bool)
    if any(x.shape!=wave.shape for x in (flux,sigma,valid)):raise ValueError('spectral arrays differ')
    if medium not in ('air','vacuum'):raise ValueError('explicit wavelength medium required')
    if not np.isfinite([redshift,lsf_fwhm]).all() or redshift<=-1 or lsf_fwhm<=0:
        raise ValueError('invalid redshift or instrumental FWHM')
    rest=np.array([6549.86,6564.61,6585.27])
    if medium=='air':
        from astropy import units as u
        from pypeit.core.wave import vactoair
        rest=vactoair(rest*u.AA).value
    centre=rest[1]*(1+redshift)
    use=(abs(wave-centre)<180)&valid&np.isfinite(flux)&np.isfinite(sigma)&(sigma>0)
    if use.sum()<40 or wave[0]>centre-180 or wave[-1]<centre+180:
        raise ValueError('insufficient Halpha/[N II] and continuum coverage')
    w=wave[use];lo,hi=edges[:-1][use],edges[1:][use]
    scale=np.median(sigma[use]);y=flux[use]/scale;e=sigma[use]/scale
    x=(w-centre)/180
    instrumental=lsf_fwhm/2.35482
    def evaluate(p):
        # Fit observed width directly, including unresolved lines without a zero-width singularity.
        observed=p[1]
        centres=rest*(1+redshift)*(1+p[0]/299792.458)
        profiles=(erf((hi[:,None]-centres)/(np.sqrt(2)*observed))-
                  erf((lo[:,None]-centres)/(np.sqrt(2)*observed)))/2/(hi-lo)[:,None]
        return profiles@p[2:5]+p[5]+p[6]*x
    continuum=np.median(y)
    amp=max(float(np.max(y-continuum)),1.)*lsf_fwhm
    start=[0.,max(lsf_fwhm/2,1.),amp/3,amp,amp/3,continuum,0.]
    fit=least_squares(lambda p:(evaluate(p)-y)/e,start,
        bounds=([-1500,.001,0,0,0,-np.inf,-np.inf],[1500,100,np.inf,np.inf,np.inf,np.inf,np.inf]),
        x_scale='jac',max_nfev=2000)
    singular=np.linalg.svd(fit.jac,compute_uv=False)
    if not fit.success or singular[-1]<singular[0]*1e-8:
        raise ValueError('line-profile fit unconstrained')
    chi=float(fit.fun@fit.fun/(len(y)-len(start)))
    cov=np.linalg.inv(fit.jac.T@fit.jac)*max(chi,1.)
    observed=fit.x[1];width=2.35482*observed
    error=2.35482*np.sqrt(cov[1,1])
    resolved=width-lsf_fwhm>3*error
    intrinsic=np.sqrt(max(0.,observed**2-instrumental**2))
    factor=299792.458/centre
    return dict(observed_fwhm_kms=float(width*factor),sigma_fwhm_kms=float(error*factor),
        intrinsic_fwhm_kms=float(intrinsic*2.35482*factor) if resolved else None,
        centroid_kms=float(fit.x[0]),reduced_chi2=chi,at_bound=bool(np.any(fit.active_mask)),
        lsf_fwhm_angstrom=float(lsf_fwhm),parameters=fit.x.tolist(),
        model='single Gaussian Halpha and two independent [N II] amplitudes, common regional width',
        uncertainty='Local covariance; fixed Gaussian LSF; no shared extraction covariance'),dict(
            wave=w,flux=y*scale,sigma=e*scale,model=evaluate(fit.x)*scale)


def compare_profiles(transient, host, *, redshift, medium, lsf_fwhm, independent_errors):
    if independent_errors is not True:
        raise ValueError('shared-background covariance requires explicit propagation before comparison')
    fits=[];arrays=[]
    for spec in (transient,host):
        r,a=fit_profile(**spec,redshift=redshift,medium=medium,lsf_fwhm=lsf_fwhm)
        fits.append(r);arrays.append(a)
    a,b=fits
    difference=a['observed_fwhm_kms']-b['observed_fwhm_kms']
    error=np.hypot(a['sigma_fwhm_kms'],b['sigma_fwhm_kms'])
    return dict(schema='efospec-halpha-comparison/1',status='inconclusive_review_required',
        transient_plus_local_host=a,nearby_host=b,observed_width_difference_kms=float(difference),
        sigma_difference_kms=float(error),redshift=redshift,medium=medium,
        limitations=['Aperture/seeing/velocity-gradient sensitivity not established',
                    'Broad-component model selection and false-positive calibration pending',
                    'Not a validated deblending or classification measurement']),arrays
