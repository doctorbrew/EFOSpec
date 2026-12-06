"""Comparison flux outside the native range must remain visible."""
import numpy as np
import pytest


def test_percentile_limits_handle_nan_flat_and_physical_flux_units():
    from efospec.spectrum_display import spectrum_limits
    values=np.r_[np.linspace(1.,2.,100),np.nan,np.inf]
    np.testing.assert_allclose(np.array(spectrum_limits(values*1e-16))/1e-16,
                               spectrum_limits(values))
    low,high=spectrum_limits(np.ones(20),np.full(20,.1))
    assert low < .9 < 1.1 < high
    low,high=spectrum_limits(np.zeros(20))
    assert low < 0 < high
    with pytest.raises(ValueError,match='no finite'):
        spectrum_limits([np.nan])


def test_one_to_ninetynine_view_retains_small_line_peak_but_not_single_extreme():
    from efospec.spectrum_display import spectrum_limits
    low,high=spectrum_limits(np.r_[np.ones(194),np.full(5,4.),100.])
    assert low < 1 < 4 < high < 10


def test_spectrum_view_ignores_isolated_extremes_but_keeps_samples():
    from scripts.preview_spectrum_style import draw_spectrum
    import matplotlib.pyplot as plt
    wave=np.linspace(4000,8000,200)
    bands=np.ones((4,200))*1e-16;bands[0]=np.linspace(1,2,200)*1e-16
    bands[0,50]=-100e-16;bands[0,150]=100e-16;bands[3]*=.1
    result=dict(object='SNtest',grism='Gr13',exptime_s=300.,product='test.fits',
                median_native_snr_4000_8500=10.)
    fig,ax=plt.subplots()
    try:
        draw_spectrum(ax,result,wave,bands)
        low,high=ax.get_ylim()
        assert .8 < low < 1.1 and 1.9 < high < 2.2
        np.testing.assert_array_equal(ax.lines[0].get_ydata(),bands[0]/1e-16)
        assert not any('view' in t.get_text() or 'clipped' in t.get_text() for t in ax.texts)
    finally:
        plt.close(fig)


@pytest.mark.parametrize('legacy_flux', [10., -8.])
def test_spectrum_limits_include_both_curves(legacy_flux):
    from scripts.preview_spectrum_style import draw_spectrum
    import matplotlib.pyplot as plt
    wave=np.linspace(4000,8000,40)
    bands=np.ones((4,40))*1e-16;bands[3]*=.1
    old=bands.copy();old[0]=legacy_flux*1e-16
    result=dict(object='SNtest',grism='Gr13',exptime_s=300.,product='test.fits',
                median_native_snr_4000_8500=10.)
    fig,ax=plt.subplots()
    try:
        draw_spectrum(ax,result,wave,bands,{'path':'legacy.fits'},(wave,old))
        low,high=ax.get_ylim()
        assert low < legacy_flux < high
        assert low < .9 < 1.1 < high
        assert ax.title.get_fontsize()==28
    finally:
        plt.close(fig)
