"""Reviewed line estimates and saved replays must stay tied to one exposure."""
import json
from pathlib import Path

import pytest

from efospec.inventory import sha256
from efospec.redshift_report import redshift_cells
from efospec.slit_review_report import apply_slit_reviews


def test_replay_replaces_only_its_parent_and_withholds_old_lines(tmp_path):
    def save(name, value):
        path = tmp_path/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
        return str(path)

    raw = save('science.fits', 'raw')
    parent = dict(raw=raw, raw_sha256=sha256(Path(raw)), object='A', product='original.fits')
    untouched = dict(raw='other', object='B')
    run = dict(results=[parent, untouched])
    manifest = save('reduction/run.json', run)
    parent_hash = sha256(Path(manifest))
    previous = save('QC/old.json', {})
    records = {'science.fits': dict(raw=raw, ned={'status': 'unavailable'}, spectral={'z': .2},
                                    record_path=previous, figures={'old.jpg': 'old'})}
    assert apply_slit_reviews(tmp_path, run, records) == (run, [], records)
    folder = 'QC/C2/'
    recipe = save(folder+'recipe.json', {})
    row = dict(parent, product=save(folder+'products/new.fits', 'new'),
               images=save(folder+'images.npz', 'pixels'), target=dict(selected='centre'),
               native_spec1d=save(folder+'1d.fits', 1), native_spec2d=save(folder+'2d.fits', 2))
    ascii_path = save(folder+'products/new.asci', 'counts')
    replay = save(folder+'run.json', dict(input_sha256=dict(manifest=parent_hash),
                  recipe_sha256=sha256(Path(recipe)), parent_product='original.fits', results=[row]))
    evidence = save('QC/check.json', dict(object='A', trace='C2', accepted_redshift=None,
                    frame='topocentric vacuum Angstrom',
                    inputs={f: sha256(Path(f)) for f in (raw, row['product'], row['images'])}))
    entry = dict(trace='C2', replay=replay, selected_trace='centre', z=.058, evidence=evidence,
                 atmospheric_overlap=True, parent_record_sha256=sha256(Path(previous)),
                 figures=[], files={str(f):sha256(f) for f in (tmp_path/'QC').rglob('*') if f.is_file()})
    save('QC/slit-review-selection.json', dict(parent_sha256=parent_hash, records={'science.fits':entry}))
    main, reviewed, lines = apply_slit_reviews(tmp_path, run, records)
    assert main['results'] == [untouched] and reviewed[0][1]['results'] == [row]
    assert run['results'][0] == parent
    current = lines['science.fits']
    assert not current['figures'] and current['spectral']['z'] is None
    assert '0.058 (tentative, topocentric, atmospheric overlap)' in redshift_cells(current)[1]
    # A new host run retains the reviewed spectrum without carrying forward its old z.
    assert apply_slit_reviews(tmp_path, run, {}) == (main, reviewed, {})
    fresh = dict(current, record_path=save('QC/new.json', {'new': True}))
    del fresh['slit_review']
    updated = {'science.fits': fresh}
    assert apply_slit_reviews(tmp_path, run, updated) == (main, reviewed, updated)
    fresh['images_sha256'] = 'wrong trace'
    with pytest.raises(ValueError, match='reviewed extraction'):
        apply_slit_reviews(tmp_path, run, updated)
    Path(ascii_path).write_text('changed')
    with pytest.raises(ValueError, match='changed'):
        apply_slit_reviews(tmp_path, run, records)
