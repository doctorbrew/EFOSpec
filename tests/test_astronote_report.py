from efospec.astronote_report import sample_summary, render_astronote


def test_reduced_targets_deduplicate_and_respect_current_attempts(tmp_path):
    products = tmp_path/'products'; products.mkdir()
    product = products/'spectrum.fits'; product.write_bytes(b'saved')
    def frame(raw, name, grism='Gr13', role='science'):
        return dict(path=raw, role=role, metadata={'OBJECT':name},
                    setup=dict(grism=grism, filter='Free', slit='slit1.5', binx=2, biny=2))
    frames = [frame('a','AT2026aaa'), frame('b','SN2026aaa'), frame('c','AT2026bbb'),
              frame('d','SN2026ccc','Gr16'), frame('e','SN2026ddd'),
              frame('f','SN2026eee'), frame('s','SN2026fff','Gr99','standard_candidate')]
    def row(raw, filename=product):
        return dict(raw=raw,product=str(filename))
    groups = [(tmp_path,dict(results=[row('a'),row('b'),row('c'),row('f',products/'missing.fits'),row('s')],
                            errors=[dict(path='d')],review_counts=[row('e')])),
              (tmp_path,dict(results=[row('d'),row('e'),row('f')]))]
    summary, setups = sample_summary(frames, groups)
    assert '2 distinct transients (1 SN-designated and 1 AT-designated targets)' in summary
    assert 'Grism 13 / Free / 1.5 arcsec slit / 2 × 2 binning' in setups
    assert 'Grism 16' in setups and 'no reduced transient spectrum' in setups
    assert 'Grism 99' not in setups
    assert product.read_bytes() == b'saved'


def test_manual_recovery_and_retained_spectra_populate_editable_defaults(tmp_path):
    products=tmp_path/'products';products.mkdir()
    product=products/'spectrum.fits';product.write_bytes(b'saved')
    frames=[dict(path=raw,role='science',metadata={'OBJECT':name},
                 setup=dict(grism=grism,filter=filter_name,slit='slit1.0'))
            for raw,name,grism,filter_name in [('a','AT2026aaa','Gr11','Free'),
                                              ('b','SN2026bbb','Gr16','OG530')]]
    groups=[(tmp_path,dict(results=[dict(raw='a',product=str(product))])),
            (tmp_path,dict(errors=[dict(path='a')])),
            (tmp_path,dict(results=[dict(raw='b',product=str(product))]))]
    html=render_astronote('2026-10-28',frames,groups)
    assert '2 distinct transients' in html and 'Grism 11' in html and 'Grism 16 / OG530' in html
    assert 'no reduced transient spectrum' not in html
    for name in ['Pan-STARRS','ATLAS','ZTF','GOTO','Lasair','ALeRCE','ASAS-SN','PTSS',
                 'Gaia','SNID-SAGE','NGSF','GELATO','Superfit','2007ApJ...666.1024B']:
        assert name in html
    for placeholder in ['CLASSIFICATION_COUNTS','GRISM_AND_VERIFIED_SETUP',
                        'CLASSIFICATION_METHOD_AND_REFERENCES','DATA_AVAILABILITY_SENTENCE']:
        assert '{{'+placeholder+'}}' not in html
    assert '{{SPECTRA_AVAILABILITY_STATEMENT_AFTER_VERIFYING_WISEREP_AND_TNS_ACCESS}}' in html
    assert '{{KEEP_ONLY_THE_FEEDING_SURVEYS_AND_BROKERS_RELEVANT_TO_THE_REPORTED_OBJECTS}}' in html
    assert '{{KEEP_ONLY_THE_SETUPS_AND_CLASSIFICATION_PROGRAMS_USED_FOR_THE_REPORTED_OBJECTS}}' in html
    assert 'night of 2026 October 28' in html and '2019 May 13' not in html
    assert '3985-9315' not in html and '18A resolution' not in html
    assert '{{REVIEWED_TYPE}}' in html
