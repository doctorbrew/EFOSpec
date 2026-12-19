"""Diagnostic-only final-spectrum offsets against a resolution-matched template.

The template must be topocentric and in the same air/vacuum convention as the
spectrum. No fitted shift is applied to any product.
"""
import numpy as np
from scipy.optimize import least_squares
from .telluric_model import BANDS, pixel_edges


def check_offsets(wave, flux, sigma, valid, template_wave, transmission, *,
                  medium, template_medium, frame, template_frame,
                  absorption_corrected, resolution_matched, shift_limit=15.):
    wave=np.asarray(wave,float);pixel_edges(wave)
    tw=np.asarray(template_wave,float);pixel_edges(tw)
    f,e,g=np.asarray(flux,float),np.asarray(sigma,float),np.array(valid,bool,copy=True)
    t=np.asarray(transmission,float)
    if f.shape!=wave.shape or e.shape!=wave.shape or g.shape!=wave.shape or t.shape!=tw.shape:
        raise ValueError('spectrum/template dimensions do not match')
    if medium not in ('air','vacuum') or template_medium!=medium:
        raise ValueError('explicit matching air/vacuum conventions are required')
    if frame!='topocentric' or template_frame!=frame:
        raise ValueError('telluric checks require topocentric data and template')
    if absorption_corrected is not False or resolution_matched is not True:
        raise ValueError('requires absorption retained and a resolution-matched template')
    if not np.isfinite(t).all() or np.any((t<=0)|(t>1)):
        raise ValueError('template transmission must be finite in (0,1]')
    if not np.isfinite(shift_limit) or shift_limit<=0:raise ValueError('invalid shift limit')
    g &= np.isfinite(f)&np.isfinite(e)&(e>0)
    results=[]
    for name in ('O2_B','O2_A'):
        lower,upper=BANDS[name]
        if medium=='vacuum':
            from astropy import units as u
            from pypeit.core.wave import airtovac
            lower,upper=airtovac(np.array([lower,upper])*u.AA).value
        use=(wave>=lower)&(wave<=upper)
        good=use&g
        row=dict(band=name,status='unavailable',interval=[float(lower),float(upper)])
        results.append(row)
        if good.sum()<20 or good.sum()<.7*use.sum() or wave[0]>lower or wave[-1]<upper:
            row['reason']='insufficient usable coverage';continue
        if tw[0]>lower-shift_limit or tw[-1]<upper+shift_limit:
            row['reason']='template cannot cover the full shift search';continue
        w,y,s=wave[good],f[good],e[good]
        scale=np.median(y)
        if not np.isfinite(scale) or scale<=0:row['reason']='non-positive continuum';continue
        y,s=y/scale,s/scale;x=(w-(upper+lower)/2)/(upper-lower)
        def model(p):
            # Positive delta means increasing the saved science wavelengths.
            atmosphere=np.interp(w+p[0],tw,t)
            return (p[1]+p[2]*x)*atmosphere**p[3]
        bounds=([-shift_limit,.1,-1.,.05],[shift_limit,3.,1.,5.])
        fits=[least_squares(lambda p:(model(p)-y)/s,[d,1.,0.,1.],bounds=bounds)
              for d in (-shift_limit*.5,0.,shift_limit*.5)]
        fit=min(fits,key=lambda o:np.dot(o.fun,o.fun))
        singular=np.linalg.svd(fit.jac,compute_uv=False)
        if not fit.success or singular[-1]<singular[0]*1e-7 or np.any(fit.active_mask):
            row['reason']='fit unconstrained, failed, or at a bound';continue
        chi=float(np.dot(fit.fun,fit.fun)/(len(y)-4))
        cov=np.linalg.inv(fit.jac.T@fit.jac)*max(1.,chi)
        error=float(np.sqrt(cov[0,0]));delta=float(fit.x[0])
        if chi>3 or error>shift_limit/3:
            row.update(reason='poor fit or weak shift constraint',reduced_chi2=chi);continue
        continuum = np.column_stack((np.ones_like(x), x)) / s[:, None]
        null = continuum @ np.linalg.lstsq(continuum, y/s, rcond=None)[0] - y/s
        row.update(continuum_delta_chi2=float(null @ null - fit.fun @ fit.fun),
                   status='measured_review_required',delta_angstrom=delta,sigma_angstrom=error,
                   delta_pixels=delta/float(np.median(np.diff(wave))),reduced_chi2=chi,
                   samples=int(len(y)),parameters=fit.x.tolist())
    return summarize_bands(results, medium, frame)


def summarize_bands(results, medium, frame):
    usable=[r for r in results if 'delta_angstrom' in r]
    status='unavailable' if not usable else 'single_band_review_required'
    if len(usable)==2:
        a,b=usable;difference=abs(a['delta_angstrom']-b['delta_angstrom'])
        status='inconsistent_bands' if difference>3*np.hypot(a['sigma_angstrom'],b['sigma_angstrom']) else 'bands_agree_review_required'
    return dict(schema='efospec-telluric-check/1',status=status,bands=results,
        sign='lambda_corrected = lambda_saved + delta_angstrom',applied_shift_angstrom=0.,
        medium=medium,frame=frame,validation='Experimental diagnostic; thresholds require real-data validation')
