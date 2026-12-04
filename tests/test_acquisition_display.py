from efospec.acquisition_display import candidate_bounds


def test_candidate_view_centres_200_pixel_zoom_on_target():
    galaxies=[dict(x=85.,y=110.),dict(x=240.,y=350.)]
    bounds,title=candidate_bounds((1030,1030),galaxies,dict(status='projected',pixel_xy=[130.,190.]))
    assert title=='Target vicinity'
    assert bounds==(30.,230.,90.,290.)
    edge,_=candidate_bounds((1030,1030),galaxies,dict(status='projected',pixel_xy=[4.,1025.]))
    assert edge==(-.5,199.5,829.5,1029.5)
    assert candidate_bounds((100,100),[])[0]==(-.5,99.5,-.5,99.5)
