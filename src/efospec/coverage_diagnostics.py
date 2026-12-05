"""Coverage diagnostics separate interpolation, extrapolation and validation."""
from pathlib import Path
import numpy as np
from numpy.polynomial import Polynomial
from astropy import units as u
from astropy.io import fits

from .spectral_coverage import CoveragePolicy, evaluate_response


def arc_edge_holdouts(pixels, references, degree, detector_length):
    pixels,refs=np.asarray(pixels,float),np.asarray(references,float)
    if pixels.shape!=refs.shape or len(pixels)<=degree+2 or np.any(np.diff(pixels)<=0):
        raise ValueError('arc edge holdout needs ordered line IDs and enough independent constraints')
    rows=[]
    full=Polynomial.fit(pixels,refs,degree)
    detector=np.array([0.,detector_length-1.])
    for index,name in ((0,'blue'),(len(pixels)-1,'red')):
        train=np.arange(len(pixels))!=index
        model=Polynomial.fit(pixels[train],refs[train],degree)
        rows.append(dict(edge=name,withheld_vacuum_angstrom=float(refs[index]),
            residual_angstrom=float(model(pixels[index])-refs[index]),
            detector_endpoint_change_angstrom=(model(detector)-full(detector)).tolist()))
    return dict(polynomial_degree=int(degree),withheld_lines=rows,
        independent_extrapolated_wavelength_validation=False,
        interpretation='Edge-line holdouts test a shorter extrapolation than the unanchored detector edges; no blue-line validation is implied.')


def response_edge_holdouts(frame, spectrum, reference, *, width=150.):
    """Withhold edge data, refit, then compare predictions with excluded measurements."""
    from .native_flux import fit_response_curve
    w=np.asarray(spectrum.OPT_WAVE,float)
    counts=np.asarray(spectrum.OPT_COUNTS,float);ivar=np.asarray(spectrum.OPT_COUNTS_IVAR,float)
    good=spectrum.OPT_MASK & (ivar>0) & (counts>0)
    _,_,_,measured,accepted=fit_response_curve(w,counts,ivar,good,frame['metadata'],reference)
    rows=[]
    for name in ('blue','red'):
        withheld=accepted & ((w<=w[accepted].min()+width) if name=='blue' else
                             (w>=w[accepted].max()-width))
        train=good & ((w>w[withheld].max()) if name=='blue' else (w<w[withheld].min()))
        try:
            model,support,_,_,_=fit_response_curve(w,counts,ivar,train,frame['metadata'],reference)
            prediction,valid,_=evaluate_response(w,w,model,support,CoveragePolicy(extrap_blu=.2,extrap_red=.2))
            use=withheld & valid & np.isfinite(measured)
            if not use.any():raise ValueError('no withheld continuum samples predicted')
            # Flux inferred with predicted response relative to the measured response.
            ratio=10.**(-.4*(prediction[use]-measured[use]))
            rows.append(dict(edge=name,status='measured',samples=int(use.sum()),
                withheld_vacuum_angstrom=[float(w[use].min()),float(w[use].max())],
                median_flux_ratio=float(np.median(ratio)),
                p16_p84_flux_ratio=np.percentile(ratio,[16,84]).tolist()))
        except Exception as exc:
            rows.append(dict(edge=name,status='failed',error=str(exc)))
    return dict(width_angstrom=width,edges=rows,independent_standard_validation=False,
                interpretation='Withheld continuum from the same standard; tests the continuation method locally, not the unmeasured outer edge.')


def transfer_bins(arrays, *, width=200.):
    wave,ratio,keep=arrays['waveair'],arrays['ratio'],arrays['continuum']
    rows=[]
    for lo in np.arange(np.floor(wave.min()/width)*width,wave.max(),width):
        m=keep & (wave>=lo)&(wave<lo+width)
        rows.append(dict(air_angstrom=[float(lo),float(lo+width)],samples=int(m.sum()),
            median_ratio=float(np.median(ratio[m])) if m.any() else None))
    return rows


def plot_review(run, output):
    """Use stored review products and transfer arrays; never recompute reductions."""
    import sys
    import matplotlib
    matplotlib.use('Agg')
    root=Path(__file__).resolve().parents[2]
    sys.path.insert(0,str(root))
    from plot_style import apply_style,set_plotparams,savefig_light,styled_legend,HIROSHIGE
    import matplotlib.pyplot as plt
    from .spectral_coverage import RESPONSE_EXTRAPOLATED,SCIENCE_WAVE_EXTRAPOLATED,STANDARD_WAVE_EXTRAPOLATED
    # PypeIt QA can reset global rcParams after this module was first imported.
    apply_style()
    output=Path(output);output.mkdir(exist_ok=True,parents=True)
    from .inventory import sha256
    run['plot_renderer_sha256']={str(Path(__file__).resolve()):sha256(Path(__file__)),
                                 str(root/'plot_style.py'):sha256(root/'plot_style.py')}
    products=run['review_products']
    if not products:return []
    fig,ax=plt.subplots(figsize=(13,6))
    colours=['xkcd:red','xkcd:dodger blue'] if len(products)==2 else [HIROSHIGE(float(x)) for x in np.linspace(.1,.9,len(products))]
    bounds=[];values=[]
    for row,colour in zip(products,colours):
        with fits.open(row['product']) as h:
            flux=h[0].data[0,0]/1e-16;wave=h[0].header['CRVAL1']+np.arange(len(flux))*h[0].header['CDELT1']
            flag=h['CALIBRATION_FLAGS'].data[0]
        flagged=(flag & (RESPONSE_EXTRAPOLATED|SCIENCE_WAVE_EXTRAPOLATED|STANDARD_WAVE_EXTRAPOLATED))!=0
        ax.plot(wave,np.where(~flagged,flux,np.nan),color=colour,lw=1.2,label=row['sensitivity']['standard_name'])
        ax.plot(wave,np.where(flagged,flux,np.nan),color=colour,lw=2.2,ls='--')
        bounds.extend(wave[[0,-1]]);values.extend(flux[np.isfinite(flux)])
    original=run.get('original_product')
    if original:
        with fits.open(original) as h:
            f=h[0].data[0,0]/1e-16;w=h[0].header['CRVAL1']+np.arange(len(f))*h[0].header['CDELT1']
        ax.plot(w,f,color='.35',lw=1.,alpha=.8,label='Original strict export')
        values.extend(f[np.isfinite(f)])
    ax.set_xlim(min(bounds)-20,max(bounds)+20)
    lo,hi=min(values),max(values);pad=max(.05*(hi-lo),.1);ax.set_ylim(lo-pad,hi+pad)
    ax.set(xlabel=r'Observed air wavelength ($\mathrm{\AA}$)',
           ylabel=r'$F_\lambda$ ($10^{-16}\,\mathrm{erg\,s^{-1}\,cm^{-2}\,\AA^{-1}}$)',
           title=run['target']+' / '+run['night']+' / provisional coverage review')
    ax.text(.02,.03,'Dashed: response or wavelength extrapolation',transform=ax.transAxes,fontsize=15)
    set_plotparams(ax,xticks=(1000,200),yticks=None);styled_legend(ax)
    stem=output/('FitCoverageSpectrum_'+run['target']+'_air');savefig_light(fig,stem);plt.close(fig)
    outputs=[str(stem.with_suffix('.jpg')),str(stem.with_suffix('.pdf'))]
    if run.get('transfers'):
        fig,ax=plt.subplots(figsize=(13,5))
        for i,row in enumerate(run['transfers']):
            b=row['continuum_bins'];x=[np.mean(v['air_angstrom']) for v in b]
            y=[v['median_ratio'] if v['median_ratio'] is not None else np.nan for v in b]
            colour=['xkcd:red','xkcd:dodger blue'][i%2] if len(run['transfers'])==2 else HIROSHIGE(float((i+.5)/len(run['transfers'])))
            ax.plot(x,y,'o-',color=colour,label=row['label'],ms=5,lw=1.5)
        ax.axhline(1.,color='.4',ls=':');ax.set_xlim(min(bounds)-20,max(bounds)+20)
        ax.set(xlabel=r'Observed air wavelength ($\mathrm{\AA}$)',ylabel='Recovered / reference flux',
               title='Distinct-standard transfer / 200 '+r'$\mathrm{\AA}$'+' continuum bins')
        set_plotparams(ax,xticks=(1000,200),yticks=None);styled_legend(ax)
        stem=output/('FitCoverageTransfer_'+run['target']+'_air');savefig_light(fig,stem);plt.close(fig)
        outputs += [str(stem.with_suffix('.jpg')),str(stem.with_suffix('.pdf'))]
    return outputs
