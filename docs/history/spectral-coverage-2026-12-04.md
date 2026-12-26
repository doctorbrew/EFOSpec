# AT2026akcg spectral coverage review — 4 December 2026

The measurements below are recorded here for repository readers. Links into
`runs/` refer to local observing products, which are ignored by Git and are not
distributed with the source repository.

Implemented and exercised on observing night **2026-12-03**, Gr11/Free/slit1.5.
These are provisional calibration experiments, not accepted replacements for
the nightly spectrum. See the [policy and commands](../science/spectral-coverage.md).

Follow-up: the [standard and detector-gain audit](standard-calibration-audit-2026-12-04.md)
corrected a shared ADU/electron conversion error and rebuilt the same raw inputs
in a new revision. The earlier products below retain their original numerical
count scale and noise model. Corrected flux differs by less than 0.1%, statistical
sigma by about 11%; the wide coverage and standard disagreement remain.

## Saved revisions and coverage

The science exposure is `EFOSC.2026-12-04T05:36:13.910.fits`, 2000.039 s.
The original reduction is
`20261204T082800Z-4e24b6` (local evidence `runs/2026-12-03/efospec/nightly/20261204T082800Z-4e24b6/reduction/run.json`).
All ranges below are finite primary flux-bin centers in observed **air**
wavelength, on a 4 Angstrom grid. They are not detector-edge boundaries.

| Product | Finite coverage (Angstrom) | Interpretation |
| --- | --- | --- |
| Original saved spectrum | 4016–7364 | Saved grid 3884–7372; 35 edge NaNs |
| Response-only review (local evidence `runs/2026-12-03/efospec/coverage/20261204-response-review-01/run.json`) | 3888–7368 | Retains shifted science and standard arc brackets; 33 response-extrapolated bins |
| Detector-range review (local evidence `runs/2026-12-03/efospec/coverage/20261204-detector-review-03/run.json`) | 3364–7476 | 3 response-extrapolated bins, 157 science-wavelength and 158 standard-wavelength extrapolation flags |

Both reviews used fractional response bounds of 0.05 on each side and generated
two independently calibrated science products, one per standard. Counts in the
last two rows refer to each product; flags can overlap. All 871 response-only
and 1029 detector-review primary bins are finite. Native extraction masks,
fully supported resampling bins and conservative standard-sample provenance
still constrain the endpoints. A correction also makes the export arc bracket
follow the applied exposure-specific air-wavelength flexure.

The earlier PyRAF primary `_f.fits` for this exposure spans 3299.155–7415.089
Angstrom at 4.07518196 Angstrom sampling, with finite flux throughout. Its
`_e.asci` matches `_e.fits`, not the differently processed `_f.fits` flux.
Finite PyRAF values do not independently establish the blue wavelength accuracy
of either pipeline. No attempt was made to force matching endpoint coverage.

## What Feige110 actually adds

- Feige110: `EFOSC.2026-12-04T01:37:05.191.fits`, 80.0137 s; L745-46A:
  `EFOSC.2026-12-04T05:19:44.723.fits`, 130.0141 s.
- Both original native responses began near 4012 air Angstrom. Simply selecting
  the other saved response therefore could not recover the missing blue range.
- Fresh detector-range extraction provides accepted response samples from
  **3370.386 to 7475.770 vacuum Angstrom for Feige110**, and **3364.769 to
  7474.601 vacuum Angstrom for L745-46A**. This uses measured standard counts
  and existing physical reference spectra, not extrapolated stellar flux.
- Below the identified arc support, those samples still depend on extrapolated
  wavelength coordinates. They constrain response amplitude conditional on that
  mapping; they do not supply independent blue wavelength anchors.

## Calibration disagreement remains unresolved

Independent standard transfers give equal-weight continuum-band ratios of
**0.09462** for Feige110 calibrating L745-46A, and **10.5612** for the reverse.
The available predefined bands lie between 4600 and 7100 air Angstrom; after
removing their diagnostic grey ratio, maximum band departures are about 6%.
The spectra were not renormalized or spliced to hide this disagreement.

The original saved native responses already gave corresponding grey ratios
0.09475 and 10.5378. The discrepancy therefore predates the new extrapolation.
The extracted-count contrast also appears in the PyRAF products: around
5500–6000 Angstrom, median Feige110/L745 counts are approximately 29235/1642
there, compared with 27316/1597 in the original native extraction. These
cross-pipeline counts are diagnostic, not asserted to share identical units.
Exposure times and physical reference fluxes are included in the native
transfer calculation. Transparency, centering/slit losses and source association
remain observational checks; this experiment does not identify a correct
absolute calibration or justify an automatic standard switch.

## Extrapolation checks and limitations

- Withholding the bluest arc ID (3889.75 vacuum Angstrom) and refitting the
  original degree-four polynomial gives a -1.725 Angstrom withheld residual
  and changes the blue detector endpoint by -7.345 Angstrom. Withholding the
  reddest ID gives a -1.309 Angstrom residual. These tests are not independent
  error bounds at 3364 Angstrom; no new blue line IDs were established.
- Withholding 150 Angstrom of accepted response continuum gives median
  predicted/measured flux ratios of 0.934/0.865 at the Feige110 blue/red edges
  and 0.960/1.021 for L745-46A. Feige110's blue 16th–84th percentile interval
  is 0.852–0.976. These are local method checks, not uncertainties on previously
  unmeasured wavelengths.
- FITS `CALIBRATION_FLAGS` and the separate `.quality.asci` propagate response,
  science-wavelength and standard-wavelength support independently through
  resampling. Statistical errors do not include these systematic uncertainties.
- Both revisions have `accepted_science_delivery=False`, no normal `results`,
  and provisional FITS metadata. The original standard association, nightly
  report, pointer and products were not replaced. Each run verified **257
  protected files** unchanged, including raw inputs and the saved reduction.

## Verification and inspectable products

**86 tests passed**, with 30 numerical/third-party warnings, in the focused
coverage, native processing/end-to-end/acceptance/recovery, filtered/daily
reduction, backup-flux and revision suites. Tests include recovery of a known
synthetic photon spectrum, unchanged strict replay, internal response gaps,
bounded extrapolation, invalid-pixel preservation, shifted brackets, conservative
flag resampling and FITS/ASCII correspondence.
The test log (local evidence `runs/development/AT2026akcg-coverage-20261204/final-tests.log`)
records the run. This is not a claim that the entire repository suite passed.

- Detector review: science comparison PDF (local evidence `runs/2026-12-03/efospec/coverage/20261204-detector-review-03/plots-checked/FitCoverageSpectrum_AT2026akcg_air.pdf`)
  and standard-transfer PDF (local evidence `runs/2026-12-03/efospec/coverage/20261204-detector-review-03/plots-checked/FitCoverageTransfer_AT2026akcg_air.pdf`).
- Response-only review: science comparison PDF (local evidence `runs/2026-12-03/efospec/coverage/20261204-response-review-01/plots-checked/FitCoverageSpectrum_AT2026akcg_air.pdf`)
  and standard-transfer PDF (local evidence `runs/2026-12-03/efospec/coverage/20261204-response-review-01/plots-checked/FitCoverageTransfer_AT2026akcg_air.pdf`).
- Each run manifest links both standards' FITS, primary ASCII, quality ASCII,
  extracted counts, response files, holdouts and transfer arrays. PDF figures
  have 300-dpi JPG companions; all use the canonical LaTeX plot style.
- The first detector-review attempt failed in diagnostic indexing; the second
  completed during development. Both are retained. The final evidence above
  uses detector review 03 and response review 01, with saved source hashes and
  separate hashes for the final plot renderer.

Delivered: bounded, auditable calibration-extension capability. Remaining
scientific requirements: independent blue wavelength anchors and resolution of
the observed standard-transfer disagreement before promoting the wider product.
