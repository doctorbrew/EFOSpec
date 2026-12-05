from efospec.acquisition_display import candidate_bounds


def test_candidate_view_centres_200_pixel_zoom_on_target():
    galaxies=[dict(x=85.,y=110.),dict(x=240.,y=350.)]
    bounds,title=candidate_bounds((1030,1030),galaxies,dict(status='projected',pixel_xy=[130.,190.]))
    assert title=='Target vicinity'
    assert bounds==(30.,230.,90.,290.)
    edge,_=candidate_bounds((1030,1030),galaxies,dict(status='projected',pixel_xy=[4.,1025.]))
    assert edge==(-.5,199.5,829.5,1029.5)
    assert candidate_bounds((100,100),[])[0]==(-.5,99.5,-.5,99.5)


def test_saved_candidates_require_unchanged_same_night_evidence(tmp_path):
    import json
    import pytest
    from efospec.acquisition_display import saved_candidates
    from efospec.inventory import sha256
    raw = tmp_path/'data/2026-12-03/acquisition.fits'
    raw.parent.mkdir(parents=True); raw.write_bytes(b'original acquisition')
    root = tmp_path/'runs/2026-12-03/efospec'
    qc = root/'QC'; qc.mkdir(parents=True)
    assert saved_candidates(raw) == []
    assert saved_candidates(tmp_path/'outside.fits') == []
    field = qc/'field.json'
    galaxy = dict(galaxy_candidate=True, x=25., y=32.)
    field.write_text(json.dumps(dict(raw_sha256=sha256(raw), sources=[galaxy, dict(galaxy_candidate=False)])))
    pointer = qc/'catalogue-current.json'
    record = dict(night='2026-12-03', fields={str(raw): dict(path='QC/field.json', sha256=sha256(field))})
    pointer.write_text(json.dumps(record))
    assert saved_candidates(raw) == [galaxy]
    raw.write_bytes(b'changed acquisition')
    with pytest.raises(ValueError, match='acquisition changed'):
        saved_candidates(raw)
    raw.write_bytes(b'original acquisition'); field.write_text('{}')
    with pytest.raises(ValueError, match='catalogue changed'):
        saved_candidates(raw)
    record['night'] = '2026-12-02'; pointer.write_text(json.dumps(record))
    with pytest.raises(ValueError, match='night mismatch'):
        saved_candidates(raw)
