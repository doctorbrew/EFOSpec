"""Robust view limits only; never filter or rescale the plotted spectrum."""
import numpy as np


def spectrum_limits(values, uncertainty=None):
    values=np.asarray(values,float)
    finite=values[np.isfinite(values)]
    if not finite.size:
        raise ValueError('no finite spectrum for display limits')
    low,high=np.percentile(finite,[5,95])
    if high-low <= max(abs(low),abs(high))*1e-12 or high==low:
        error=np.asarray(uncertainty if uncertainty is not None else [],float)
        error=error[np.isfinite(error)&(error>0)]
        half=float(np.median(error)) if error.size else max(abs(low)*.05,1e-12)
        low-=half;high+=half
    padding=.08*(high-low)
    return float(low-padding),float(high+padding)
