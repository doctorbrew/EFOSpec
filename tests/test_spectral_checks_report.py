import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from efospec.inventory import sha256


def test_report_matches_current_product_and_rejects_changed_inputs(tmp_path):
    from efospec.spectral_checks_report import spectral_check_cards
    product=tmp_path/'spectrum.fits';product.write_bytes(b'current')
    diagnostic=tmp_path/'diagnostics/telluric-20261204';diagnostic.mkdir(parents=True)
    recipe=diagnostic/'recipe.json';recipe.write_text('{}')
    result=diagnostic/'result.json'
    row=dict(kind='telluric',night='2026-12-03',object='SNtest',status='inconsistent_bands',
             input_sha256={str(product):sha256(product)},recipe_sha256=sha256(recipe),
             bands=[dict(band='O2_B',status='unavailable',reason='insufficient usable coverage')],applied_shift_angstrom=0.)
    result.write_text(json.dumps(row))
    result.with_suffix('.sha256').write_text(sha256(result))
    page=SimpleNamespace(root=tmp_path,night='2026-12-03',download=lambda p,label:f'<a>{label}</a>')
    run=dict(results=[dict(object='SNtest',product=str(product))])
    html=spectral_check_cards(page,run)
    assert 'inconsistent bands' in html and 'No wavelength correction' in html
    assert 'qc-status-bad' in html and 'insufficient usable coverage' in html
    assert spectral_check_cards(page,dict(results=[])) == ''
    product.write_bytes(b'changed')
    with pytest.raises(ValueError,match='changed'):spectral_check_cards(page,run)


def test_cosmic_report_shows_mask_scope_without_accepting_science(tmp_path):
    from efospec.spectral_checks_report import cosmic_check_cards
    mask=tmp_path/'cosmic-mask.npz';mask.write_bytes(b'mask evidence')
    record=dict(raw='raw.fits',flagged_pixels=3,total_pixels=100,stage='before_source_finding',
                mask_file=str(mask),mask_sha256=sha256(mask))
    mask.with_suffix('.json').write_text(json.dumps(record))
    page=SimpleNamespace(root=tmp_path,download=lambda p,label:f'<a>{label}</a>')
    run=dict(counts=[dict(object='SNtest',cosmic_evidence=record)])
    html=cosmic_check_cards(page,run)
    assert '3 / 100' in html and 'scientific acceptance' in html and 'before source finding' in html
    mask.write_bytes(b'changed')
    with pytest.raises(ValueError,match='changed'):cosmic_check_cards(page,run)


def test_report_rejects_modified_result(tmp_path):
    from efospec.spectral_checks_report import spectral_check_cards
    product=tmp_path/'spectrum.fits';product.write_bytes(b'current')
    folder=tmp_path/'diagnostics/telluric-one';folder.mkdir(parents=True)
    recipe=folder/'recipe.json';recipe.write_text('{}')
    result=folder/'result.json'
    row=dict(kind='telluric',night='2026-12-03',object='SNtest',status='unavailable',bands=[],
             input_sha256={str(product):sha256(product)},recipe_sha256=sha256(recipe))
    result.write_text(json.dumps(row));result.with_suffix('.sha256').write_text(sha256(result))
    row['status']='forged';result.write_text(json.dumps(row))
    page=SimpleNamespace(root=tmp_path,night='2026-12-03',download=lambda p,label:'')
    with pytest.raises(ValueError,match='result changed'):
        spectral_check_cards(page,dict(results=[dict(object='SNtest',product=str(product))]))


def test_retained_cosmic_counts_cannot_revive_superseded_exposure(tmp_path):
    from efospec.spectral_checks_report import cosmic_check_cards
    # Retention copies the old run, including counts for exposures it did not retain.
    old=dict(counts=[dict(object='SNold',cosmic_evidence=dict(raw='superseded.fits',mask_file='/missing'))],
             results=[],review_counts=[],errors=[],skipped=[])
    page=SimpleNamespace(root=tmp_path,download=lambda p,label:'')
    assert cosmic_check_cards(page,dict(counts=[]),[(tmp_path,old)])==''
