# AT2026akcg standard calibration audit — 4 December 2026

The measurements below are recorded here for repository readers. Links into
`runs/` refer to local observing products, which are ignored by Git and are not
distributed with the source repository.

Observing night: **2026-12-03**. Delivered: a detector gain correction, a fresh
raw-calibration review, and measurements separating calibration-unit errors from
observed throughput changes. Absolute SN flux and the extended blue wavelength
solution remain unvalidated. No nightly report, pointer or accepted product was replaced.

## Reproducible evidence

- Audit script (local evidence `runs/2026-12-03/efospec/calibration-audit/20261204-standard-audit-01/audit.py`),
  measurements and provenance (local evidence `runs/2026-12-03/efospec/calibration-audit/20261204-standard-audit-01/audit.json`),
  gain comparison (local evidence `runs/2026-12-03/efospec/calibration-audit/20261204-standard-audit-01/gain-validation.json`).
- Throughput figure (local evidence `runs/2026-12-03/efospec/calibration-audit/20261204-standard-audit-01/FitStandardThroughput_20261203.pdf`)
  and blue arc figure (local evidence `runs/2026-12-03/efospec/calibration-audit/20261204-standard-audit-01/FitBlueArcCandidates_20261203.pdf`).
  Both have 300-dpi JPG companions and use the canonical LaTeX plot style.
- Gain-corrected raw review (local evidence `runs/2026-12-03/efospec/coverage/20261204-gain-corrected-review-01/run.json`):
  three extracted exposures, two standards, two provisional SN products;
  all 257 protected inputs/products unchanged.
- New review figures: science comparison (local evidence `runs/2026-12-03/efospec/coverage/20261204-gain-corrected-review-01/plots-checked/FitCoverageSpectrum_AT2026akcg_air.pdf`)
  and standard transfer (local evidence `runs/2026-12-03/efospec/coverage/20261204-gain-corrected-review-01/plots-checked/FitCoverageTransfer_AT2026akcg_air.pdf`).
  The final renderer explicitly reapplies the house style after PypeIt QA;
  the initial plots remain available as earlier diagnostics.

## Detector units: confirmed implementation error

The raw cards explicitly define GAIN=0.91 as **ADU/electron** and CONAD=1.10 as
**electrons/ADU**. The previous adapter used 0.91 in PypeIt's electrons/ADU field.
The [gain policy](../science/detector-gain.md) now enforces the correct conversion,
rejects mixed master/response units and preserves explicit legacy replay.

Rebuilding from the same raw inputs, associations and reviewed geometry gives:

| Quantity, new / old | Feige110 | L745-46A | AT2026akcg |
| --- | ---: | ---: | ---: |
| Median extracted counts, 4600–7100 Angstrom | 1.20914 | 1.21020 | 1.20828 |
| Median SN flux using this standard | 0.999333 | 0.999063 | — |
| Median SN statistical sigma using this standard | 0.890460 | 0.890217 | — |

The nominal count factor is 1.10/0.91=1.20879. The common conversion largely
cancels in flux when both standard and science are rebuilt; noise does not.
The corrected independent transfer ratios are **0.0946865 and 10.55335**.
Thus this error did not cause the roughly tenfold standard disagreement.
Finite review coverage remains **3364–7476 air Angstrom** at 4 Angstrom sampling.

## Standard identity, references and changing throughput

- Native/legacy physical reference flux ratios are 1.05135 for Feige110 and
  1.05176 for L745 over 4600–7100 Angstrom. This common approximately 5% difference
  cannot explain a factor of ten. Exposure headers agree with DIT and NDIT=1.
- L745's acquisition astrometry passes the existing gate with 37 high-weight
  matches. Propagating the SIMBAD LAWD25 position with its proper motion places
  it **0.118 arcsec** from the measured flux centroid. The large offset from its
  old J2000 position is expected. Feige's separate solution had only seven
  high-weight matches and was not promoted past the eight-match gate.
- Increasing the spatial extraction half-width from 6.25 to 20 pixels increases
  median counts by approximately 4.5% for Feige and 18.3% for L745. This does not
  recover a factor of ten. Spatial growth cannot measure cross-slit losses.
- Twelve matched field stars in L745's acquisition pair fade together in 108 s:
  median late/early flux **0.87315**, 16th–84th percentile **0.86722–0.88868**.
  This supports changing transparency rather than a problem unique to L745.
  Photometry uses local annular backgrounds without a new flat correction.
- Using the exact SVO V641 filter and photon weighting, the reference Feige/L745
  imaging flux ratio is 2.95208. Feige's three acquisition throughput proxies
  are 0.995–1.004; L745's are 0.475 and 0.412, relative to median Feige.
  This is a filter-only diagnostic: unmeasured telescope/CCD colour response
  prevents treating it as a precise absolute correction.
- Independent PyRAF standard counts, normalized to Feige in each matching
  setup and corrected for exposure, reference flux, bin width and extinction,
  show the following sequence in the 5600–5800 Angstrom band:

| L745 exposure UTC, 4 December | Setup | Relative throughput |
| --- | --- | ---: |
| 05:09:47 | Gr11 Free slit1.0 | 0.29579 |
| 05:14:45 | Gr13 Free slit1.0 | 0.22815 |
| 05:17:15 | Gr13 GG495 slit1.0 | 0.10749 |
| 05:19:44 | Gr11 Free slit1.5 | 0.09164 |

These observations support substantially changing throughput, with transparency
and unmeasured slit/centering losses contributing. They do not determine their
separate fractions. `ESO OBS AMBI TRANS` is an observing-block constraint, not
a measured cloud transmission; it was not used as evidence of actual weather.

The PyRAF SN `_f.fits` uses Feige110. The earlier native Feige-based review was
1.14636 times PyRAF in median flux over 4600–7100 Angstrom (16th–84th percentile
1.08549–1.21755). Agreement using a shared standard is not an independent absolute
calibration. The corrected native flux changes by less than 0.1% from that review.

Neither standard measures throughput throughout the later 05:36:13, 2000-second
SN exposure. The existing ARGUS/Babamul worker returned no ZTF or LSST match
within 2 arcsec of the recorded target position. This limited search does not
establish that no external photometry exists. No numerical absolute correction
or automatic standard switch is justified by the available evidence.

## Blue arc search

The [NIST He I wavelengths](https://physics.nist.gov/PhysRefData/Handbook/Tables/heliumtable2.htm)
were checked against the saved arc below the first adopted 3889.75 vacuum
Angstrom line. A candidate near **3819.607 air Angstrom** has a Gaussian centroid
140.616 +/- 0.275 pixels, formal amplitude/error 7.51, and a +1.10 Angstrom
residual against the existing model. The fit did not hit its imposed bounds.
The other tested blue candidates are weak, blended or bound-limited.

This is a candidate, not an adopted independent line identification. The
[argon line table](https://physics.nist.gov/PhysRefData/Handbook/Tables/argontable2.htm)
also contains blue features that require consideration in identification.
One plausible feature near 3820 Angstrom cannot validate the extrapolation
down to 3364 Angstrom. **Zero new anchors were adopted**; the wavelength bracket
and all provisional flags remain unchanged.

## Verification and remaining work

- The new gain test failed against the old implementation (0.91 versus 1.10).
  The initial focused run then passed 66 tests.
- The integration run passed 66 tests, including the full synthetic raw-to-flux
  reduction, and exposed one test mock missing the new explicit replay keyword.
  After fixing that mock, the final affected suite passed **46 tests** including
  gain guards, raw processing, native recovery/acceptance, saved revision replay
  and the adapter. These runs overlap; they are not 178 unique tests.
  Final test log (local evidence `runs/2026-12-03/efospec/calibration-audit/20261204-standard-audit-01/gain-final-tests.log`).
- The real raw-calibration rebuild completed without processing errors. Its
  finite wider coverage is computational recovery, not scientific validation.
- Absolute scale still needs independent contemporaneous SN photometry or
  calibrated throughput constraints during the science exposure. Extending the
  accepted blue wavelength range needs securely identified additional arc
  features and independent validation, not a response extrapolation toggle.

External provenance is cached with the audit: the
[SVO V641 response](https://svo2.cab.inta-csic.es/theory/fps/fps.php?ID=LaSilla%2FEFOSC.ESO641&VERB=2),
SIMBAD LAWD25 query result, and astrometry records. The original arrays used in
the throughput/arc audit retain the legacy numerical gain scale; they are not
silently relabelled as corrected electrons.
