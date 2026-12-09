"""Explicit calibration support; finite flux is not a wavelength certification."""
from dataclasses import asdict, dataclass
import numpy as np

INVALID = 1
RESPONSE_EXTRAPOLATED = 2
SCIENCE_WAVE_EXTRAPOLATED = 4
STANDARD_WAVE_EXTRAPOLATED = 8
FLAG_DEFINITIONS = {INVALID:'invalid flux bin', RESPONSE_EXTRAPOLATED:'response extrapolated',
    SCIENCE_WAVE_EXTRAPOLATED:'science wavelength outside arc IDs',
    STANDARD_WAVE_EXTRAPOLATED:'standard wavelength outside arc IDs'}


@dataclass(frozen=True)
class CoveragePolicy:
    wavelength: str = 'arc-bracket'
    extrap_blu: float = 0.
    extrap_red: float = 0.

    def __post_init__(self):
        if self.wavelength not in {'arc-bracket','detector-review'}:
            raise ValueError('wavelength coverage must be arc-bracket or detector-review')
        for value in (self.extrap_blu,self.extrap_red):
            if not np.isfinite(value) or not 0 <= value < 1:
                raise ValueError('response extrapolation fractions must be finite and in [0,1)')

    def record(self):
        return asdict(self)


def nightly_coverage_policy(setup, wavelength_coverage='detector'):
    """Fresh native reductions retain detector counts for every supported setup.

    This changes extraction support, not the physical arc identifications or
    measured response support. No sensitivity extrapolation is enabled.
    """
    if wavelength_coverage not in {'detector', 'arc-bracket'}:
        raise ValueError('wavelength coverage must be detector or arc-bracket')
    wide = wavelength_coverage == 'detector'
    return CoveragePolicy(wavelength='detector-review' if wide else 'arc-bracket')


def coverage_settings(wavelength_coverage=None, gr11_coverage=None):
    """Freeze a new request; retain the earlier Gr11-only option for replay."""
    if wavelength_coverage is not None and gr11_coverage is not None:
        raise ValueError('choose wavelength coverage or the legacy Gr11 override, not both')
    value = gr11_coverage if gr11_coverage is not None else ('detector' if wavelength_coverage is None else wavelength_coverage)
    nightly_coverage_policy({}, value)
    return {'gr11_coverage': value} if gr11_coverage is not None else {'wavelength_coverage': value}


def saved_coverage_settings(record):
    """Missing coverage metadata denotes historical strict cropping."""
    if 'wavelength_coverage' in record:
        return coverage_settings(record['wavelength_coverage'])
    return coverage_settings(gr11_coverage=record.get('gr11_coverage', 'arc-bracket'))


def saved_coverage_policy(setup, record):
    settings = saved_coverage_settings(record)
    if 'wavelength_coverage' in settings:
        return nightly_coverage_policy(setup, settings['wavelength_coverage'])
    legacy = settings['gr11_coverage'] if (setup.get('grism'),setup.get('filter')) == ('Gr11','Free') else 'arc-bracket'
    return nightly_coverage_policy(setup, legacy)


def shifted_arc_limits(arc, shift_air):
    """Arc support follows the applied exposure-specific air-wavelength shift."""
    from astropy import units as u
    from pypeit.core.wave import airtovac
    refs=np.asarray(arc['reference_lines'],float)
    if refs.ndim!=1 or refs.size<2 or not np.isfinite(refs).all() or not np.isfinite(shift_air):
        raise ValueError('invalid arc references or wavelength shift')
    return airtovac((np.array([refs.min(),refs.max()])+shift_air)*u.AA).value


def evaluate_response(wave, reference_wave, zeropoint, valid, policy, *, standard_wave_limits=None):
    """Interpolate a fitted zeropoint; optionally continue its two edge segments.

    Like PypeIt's UVIS SensFunc.eval_zeropoint, extension is linear in fitted
    zeropoint versus vacuum wavelength. Fractions use the supported endpoint
    wavelengths, not the span. Internal invalid intervals are never bridged.
    This mathematical operation does not measure a calibration uncertainty.
    """
    wave,ref,zp=np.asarray(wave,float),np.asarray(reference_wave,float),np.asarray(zeropoint,float)
    valid=np.asarray(valid,bool)
    if (wave.ndim!=1 or ref.ndim!=1 or ref.size<2 or ref.shape!=zp.shape or ref.shape!=valid.shape
            or not np.isfinite(ref).all() or np.any(np.diff(ref)<=0)):
        raise ValueError('response requires matching arrays and increasing finite reference wavelengths')
    good=valid & np.isfinite(zp)
    if good.sum()<2:
        raise ValueError('response requires at least two supported samples')
    indices=np.flatnonzero(good); first,last=indices[0],indices[-1]
    lo,hi=ref[first],ref[last]
    supported=(np.isfinite(wave) & (wave>=lo) & (wave<=hi)
        & (np.interp(wave,ref,good.astype(float),left=0.,right=0.)>=1.-1e-9))
    values=np.full(wave.shape,np.nan)
    values[supported]=np.interp(wave[supported],ref,zp)
    extrapolated=np.zeros(wave.shape,bool)
    for edge,neighbour,fraction,selection in (
            (first,first+1,policy.extrap_blu,(wave<lo)&(wave>=lo*(1-policy.extrap_blu))),
            (last,last-1,policy.extrap_red,(wave>hi)&(wave<=hi*(1+policy.extrap_red)))):
        # A detached valid endpoint cannot define an extrapolation slope.
        if fraction==0 or neighbour<0 or neighbour>=ref.size or not good[neighbour]:
            continue
        selection &= np.isfinite(wave)
        slope=(zp[edge]-zp[neighbour])/(ref[edge]-ref[neighbour])
        values[selection]=zp[edge]+slope*(wave[selection]-ref[edge])
        extrapolated |= selection
    supported |= extrapolated
    supported &= np.isfinite(values)
    flags=np.zeros(wave.shape,np.uint16)
    flags[extrapolated] |= RESPONSE_EXTRAPOLATED
    if standard_wave_limits is not None:
        limits=np.asarray(standard_wave_limits,float)
        if limits.shape!=(2,) or not np.isfinite(limits).all() or limits[0]>=limits[1]:
            raise ValueError('invalid standard wavelength support limits')
        reference_extrapolated=(ref<limits[0])|(ref>limits[1])
        # A query just inside the bracket can still use an extrapolated
        # standard endpoint; retain that provenance for any nonzero weight.
        inherited=np.interp(wave,ref,reference_extrapolated.astype(float),left=1.,right=1.)>0
        flags[inherited|(wave<limits[0])|(wave>limits[1])] |= STANDARD_WAVE_EXTRAPOLATED
    flags[~supported] |= INVALID
    values[~supported]=np.nan
    return values,supported,flags


def project_flags(wave, flags, output_wave, output_valid):
    """OR all contributing native-bin flags using the flux export's bin edges."""
    wave,out=np.asarray(wave,float),np.asarray(output_wave,float)
    flags,valid=np.asarray(flags,np.uint16),np.asarray(output_valid,bool)
    if (wave.ndim!=1 or out.ndim!=1 or len(wave)<2 or len(out)<2
            or flags.shape!=wave.shape or valid.shape!=out.shape
            or not np.isfinite(wave).all() or not np.isfinite(out).all()
            or np.any(np.diff(wave)<=0) or np.any(np.diff(out)<=0)):
        raise ValueError('flag projection requires matching increasing wavelength grids')
    def edges(w):
        return np.r_[w[0]-(w[1]-w[0])/2,(w[:-1]+w[1:])/2,w[-1]+(w[-1]-w[-2])/2]
    a,b=edges(wave),edges(out)
    result=np.zeros(out.shape,np.uint16)
    for i in range(len(out)):
        lo=max(0,np.searchsorted(a,b[i],side='right')-1)
        hi=min(len(wave),np.searchsorted(a,b[i+1]))
        if hi>lo: result[i]=np.bitwise_or.reduce(flags[lo:hi])
    result[~valid] |= INVALID
    return result
