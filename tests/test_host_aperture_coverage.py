"""An incomplete diagnostic doublet must not feed BPT or shifted-aperture ratios."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import numpy as np


def test_missing_5007_blocks_doublet_but_preserves_balmer_diagnostics():
    path=Path(__file__).resolve().parents[1]/'scripts/case_studies/review_at2026aifq_host.py'
    spec=importlib.util.spec_from_file_location('host_aperture_driver',path)
    driver=importlib.util.module_from_spec(spec);spec.loader.exec_module(driver)
    adapter=SimpleNamespace(CONFIG={'OIII':{'lines':['OIII4959','OIII5007']},'Hb':{'lines':['Hb']}},
                            REST={'OIII4959':4958.91,'OIII5007':5006.84,'Hb':4861.33})
    wave=np.arange(4800.,5100.,2.)
    flux=np.ones(wave.shape);flux[abs(wave-5006.84)<10]=np.nan
    spectrum=SimpleNamespace(rest_wave=wave,flux=flux,err=np.ones(wave.shape))
    coverage,complete=driver.core_coverage(adapter,spectrum,'OIII')
    assert not complete and coverage['OIII5007']['valid']==0
    assert driver.core_coverage(adapter,spectrum,'Hb')[1]
