import json
from copy import deepcopy
import numpy as np
import pytest
from efospec.spectral_coverage import CoveragePolicy


def test_review_selection_requires_one_science_and_exact_same_night_setup():
    from efospec.coverage_review import select_inputs
    from test_daily_reduction import frame
    science=frame();science.update(path='/science',role='science',sha256='s')
    science['metadata']['OBJECT']='Target'
    standard=deepcopy(science);standard.update(path='/standard',role='standard_candidate',sha256='t')
    standard['metadata']['OBJECT']='Star'
    row=dict(raw=science['path'],object='Target',role='science')
    entry=dict(frame=standard)
    run=dict(night='2026-10-29',results=[row],standards=[entry])
    chosen,std=select_inputs(run,'2026-10-29','Target',science)
    assert chosen==row and std==[entry]
    with pytest.raises(ValueError,match='night'):select_inputs(run,'2026-10-28','Target',science)
    run['standards'][0]['frame']['setup']['slit']='slit1.0'
    with pytest.raises(ValueError,match='standard'):select_inputs(run,'2026-10-29','Target',science)


def test_detector_review_preserves_real_counts_and_bad_pixel_masks():
    from test_filtered_reduction import counts
    from efospec.filtered_reduction import supported_counts
    original=counts();original[0].OPT_MASK[20]=False
    result=supported_counts(original,[5000.,9000.],wavelength_coverage='detector-review')[0]
    assert result.OPT_MASK[0] and result.OPT_MASK[-1] and not result.OPT_MASK[20]
    np.testing.assert_array_equal(result.OPT_COUNTS,original[0].OPT_COUNTS)


def test_arc_edge_holdout_is_not_reported_as_blue_validation():
    from efospec.coverage_diagnostics import arc_edge_holdouts
    pixel=np.linspace(150.,990.,15);wave=3300.+4.1*pixel+.0001*pixel**2
    qa=arc_edge_holdouts(pixel,wave,3,1024)
    assert qa['independent_extrapolated_wavelength_validation'] is False
    assert max(abs(r['residual_angstrom']) for r in qa['withheld_lines'])<1e-8
    assert len(qa['withheld_lines'])==2


@pytest.mark.parametrize('status,products,expected',[
    ('complete_review_only',[{'product':'review.fits'}],0),
    ('partial',[],2),
])
def test_pipeline_command_preserves_review_options_and_failure_status(monkeypatch,tmp_path,capsys,status,products,expected):
    from efospec.__main__ import main
    from efospec import coverage_review
    calls=[]
    def review(source,output,**kwargs):
        calls.append((source,output,kwargs))
        return dict(status=status,review_products=products,errors=[] if products else ['no usable extraction'])
    monkeypatch.setattr(coverage_review,'review_coverage',review)
    output=tmp_path/'new-review'
    code=main(['coverage-review','2026-12-03','--run',str(tmp_path/'parent'),
        '--target','AT2026akcg','--output',str(output),'--wavelength-coverage','detector-review',
        '--extrap-blu','0.05','--extrap-red','0.03','--rebuild-calibrations','--skip-plots'])
    assert code==expected
    assert calls[0][0]==tmp_path/'parent' and calls[0][1]==output
    options=calls[0][2]
    assert options['policy']==CoveragePolicy('detector-review',.05,.03)
    assert options['rebuild_calibrations'] is True and options['render'] is False
    assert options['night']=='2026-12-03' and options['target']=='AT2026akcg'
    assert json.loads(capsys.readouterr().out)['status']==status
    assert not output.exists()
