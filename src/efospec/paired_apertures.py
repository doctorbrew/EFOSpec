"""Matched boxcars with bounded PypeIt sky and an approximate sky covariance."""
import numpy as np


def extract_pair(arrays, apertures, sky_bands):
    data=np.asarray(arrays['data'],float);wave=np.asarray(arrays['waveair'],float)
    ivar=np.asarray(arrays.get('processed_ivar',arrays['ivar']),float)
    bad=np.asarray(arrays['mask'])!=0
    if 'processed_bad_pixels' in arrays:bad|=arrays['processed_bad_pixels'].astype(bool)
    if any(v.shape!=data.shape for v in (wave,ivar,bad)):raise ValueError('inconsistent calibrated arrays')
    x=np.arange(data.shape[1])+int(arrays['raw_spatial_origin'])
    if len(apertures)!=2 or len(sky_bands)!=2:raise ValueError('two apertures and two sky bands required')
    (a,b),(c,d)=apertures
    if not a<b<=c<d or b-a!=d-c:raise ValueError('apertures must be disjoint, ordered and equal width')
    (lo,hi),(ll,hh)=sky_bands
    if not lo<hi<=a or not d<=ll<hh or any(not 15<=v-u<=50 for u,v in sky_bands):
        raise ValueError('finite 15-50 pixel sky bands must flank BOTH apertures')
    if lo<x[0] or hh>x[-1]+1:raise ValueError('sky extends outside calibrated image')
    good=~bad&np.isfinite(data)&np.isfinite(ivar)&(ivar>0)&np.isfinite(wave)
    design=np.column_stack([np.ones(len(x)),(x-x.mean())/100])
    selections=[(x>=u)&(x<v) for u,v in sky_bands]
    sky=selections[0]|selections[1]
    specs=[dict(wave=np.zeros(data.shape[0]),flux=np.full(data.shape[0],np.nan),
                sigma=np.full(data.shape[0],np.nan),valid=np.zeros(data.shape[0],bool)) for _ in apertures]
    from .local_sky import fit_background
    tilts=(wave-wave.min())/(wave.max()-wave.min())
    fit=fit_background(data,np.where(good,ivar,0),tilts,
        np.broadcast_to(sky,data.shape),np.full(len(data),(a+d-1)/2-x[0]),
        radius=(d-a)/2,degree=1)
    cross=np.zeros(data.shape[0]);background=fit['sky']

    for row in range(data.shape[0]):
        masks=[(x>=u)&(x<v) for u,v in apertures]
        for spec,mask in zip(specs,masks):spec['wave'][row]=np.mean(wave[row,mask])
        if any(np.sum(good[row]&side)<15 for side in selections):continue
        if not fit['valid_rows'][row]:continue
        keep=fit['accepted_mask'][row]
        if any(np.sum(keep&side)<15 for side in selections):continue
        # Row-local linear covariance is an explicit approximation only; the
        # B-spline sky fit also couples wavelength rows, which is not included.
        X=design[keep];weights=ivar[row,keep]
        cov=np.linalg.inv(X.T@(weights[:,None]*X))
        sums=[]
        for spec,mask in zip(specs,masks):
            total=design[mask].sum(axis=0);sums.append(total)
            if not np.all(good[row,mask]):continue
            # No wavelength interpolation; require negligible within-aperture tilt.
            step=np.median(np.diff(wave[:,mask],axis=0))
            if np.ptp(wave[row,mask])>.1*step:continue
            spec['flux'][row]=np.sum(data[row,mask]-background[row,mask])
            variance=np.sum(1/ivar[row,mask])+total@cov@total
            spec['sigma'][row]=np.sqrt(variance);spec['valid'][row]=True
        cross[row]=sums[0]@cov@sums[1]
    return specs,cross,background
