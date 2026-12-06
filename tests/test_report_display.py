"""Presentation revisions must not outlive their scientific parent evidence."""
import json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
from efospec.inventory import sha256
from efospec.report_display import display_figures


def test_archived_partial_aperture_warning_does_not_change_saved_counts(tmp_path):
    from efospec.redshift_report import extraction_caption
    path=tmp_path/'counts.npz'
    residual=np.ones((4,9));residual[2,4]=np.nan
    np.savez(path,rectified_sky_subtracted=residual,rectified_variance=np.ones((4,9)),
             aperture_radius_pixels=2.,trace=np.full(4,4.),valid=np.ones(4,bool),counts=[5,5,4,5])
    before=sha256(path)
    caption=extraction_caption(dict(diagnostic_arrays=str(path)))
    assert '1 of 4 samples with incomplete apertures' in caption
    assert 'not the delivered spectrum' in caption
    assert sha256(path)==before


def test_display_revision_is_bound_to_evidence_and_figure_bytes(tmp_path):
    root=tmp_path/'2026-12-03'/'efospec';qc=root/'QC';qc.mkdir(parents=True)
    evidence=qc/'result.json';evidence.write_text('{}')
    figure=qc/'new.jpg';figure.write_bytes(b'figure')
    page=SimpleNamespace(root=root,night='2026-12-03')
    original={'old.jpg':'saved-hash'}
    pointer=dict(night=page.night,redshift={str(evidence):dict(parent_sha256=sha256(evidence),
        figures={str(figure):sha256(figure)})})
    (qc/'report-display-current.json').write_text(json.dumps(pointer))
    assert display_figures(page,'redshift',evidence,original)=={str(figure):sha256(figure)}
    figure.write_bytes(b'changed')
    with pytest.raises(ValueError,match='Display figure changed'):
        display_figures(page,'redshift',evidence,original)
    evidence.write_text('{"new_attempt": true}')
    assert display_figures(page,'redshift',evidence,original)==original


@pytest.mark.parametrize('candidate',[False,True])
def test_redshift_layout_retains_overview_and_only_adds_reported_line_candidate(tmp_path,monkeypatch,candidate):
    from efospec import redshift_plots
    wave=np.linspace(6000,7000,101);x=np.arange(60)
    extracted=dict(wave_vacuum=wave,counts=np.ones(101),sigma=np.ones(101),
        spatial_pixel=x,trace=np.full(101,30),rectified_sky_subtracted=np.ones((101,60)))
    group=dict(group='OIII',snr=9,wave=wave[10:20],counts=np.ones(10),sigma=np.ones(10),model=np.ones(10))
    record=dict(object='ATtest',spectral=dict(status='candidate' if candidate else 'no_reliable_line_system',
        z=.1 if candidate else None,solutions=[dict(groups=[group],consistent_groups=['OIII'])]))
    def inspect(fig,*args,**kwargs):
        assert len(fig.axes)==(3 if candidate else 2)
        assert fig.axes[0].get_xlim()==fig.axes[1].get_xlim()==(6000,7000)
        assert fig.axes[1].get_title()=='Pre-Processed 2-D Spectrum'
        assert fig.axes[1].lines[0].get_linewidth()==3
        return tmp_path/'figure'
    monkeypatch.setattr(redshift_plots,'save_qc',inspect)
    monkeypatch.setattr(redshift_plots,'sha256',lambda p:'test')
    redshift_plots.plot_redshift(record,extracted,tmp_path)


def test_supplemental_profiles_do_not_promote_weak_or_contaminated_lines(monkeypatch):
    from copy import deepcopy
    from efospec.redshift_plots import profile_groups
    wave=np.linspace(4000,7500,500)
    extracted=dict(wave_vacuum=wave,counts=np.ones(500),sigma=np.ones(500))
    saved=dict(group='Halpha_NII',snr=25.9,model=[1,2,3])
    spectral=dict(z=.02787,method_parameters=dict(nominal_fwhm_angstrom=35),
        solutions=[dict(groups=[saved],consistent_groups=['Halpha_NII'])])
    original=deepcopy(spectral)
    def fit(w,f,e,z,name,fwhm):
        assert name!='Halpha_NII'
        assert np.isfinite(f).all() if name=='SII' else np.isnan(f).any()
        return dict(group=name,snr={'OIII':2.1,'Hbeta':3.6,'SII':5.1}[name])
    monkeypatch.setattr('efospec.host_redshift.fit_group',fit)
    groups=profile_groups(spectral,extracted)
    assert [g['group'] for g in groups]==['Halpha_NII','OIII','Hbeta','SII']
    assert [g['group'] for g in groups if g['display_identified']]==['Halpha_NII']
    assert groups[-1]['display_contaminated']
    assert groups[0]['model']==saved['model']
    assert spectral==original
