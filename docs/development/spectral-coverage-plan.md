# Spectral coverage implementation plan

Status: implemented and checked on 4 December 2026; 86 focused tests passed.
Real-data coverage reviews completed; scientific promotion remains unsupported
by the standard-transfer and blue-wavelength evidence. See the
[dated evidence](../history/spectral-coverage-2026-12-04.md).

## Pipeline integration — 5 December 2026

- Public command: `efospec coverage-review`; the module entry point remains
  compatible. Both share argument parsing and execution, with tested success
  and partial/failure exit codes. Normal nightly coverage defaults remain strict.
- Corrected CONAD/Gain units apply to fresh reductions. Old masters and responses
  cannot be mixed with new count units; explicit saved-product replay retains its
  numerical convention. See [gain migration](../science/detector-gain.md).
- A requested raw rebuild now uses its newly built wavelength model for arc-edge
  diagnostics. The report renderer reapplies the canonical style after PypeIt QA.
- User instructions: [reduction cookbook](../guides/reduction-cookbook.md#review-wider-spectral-coverage),
  [coverage policy](../science/spectral-coverage.md), and
  [measured standard audit](../history/standard-calibration-audit-2026-12-04.md).
- Validation: the broad regression invocation passed 151 tests and exposed one
  obsolete bias-count expectation (200 ADU was asserted to be 182 electrons;
  CONAD correctly gives 220). After correcting it, the affected six-test suite
  passed. The supplemental rapid/planning/readiness suite passed 32 tests,
  including the corrected raw-electron injection fixture. These runs overlap.
- The real synthetic raw-to-flux integration passed, including original/replayed
  flux equality and provisional FITS/ASCII flag correspondence. The wheel built
  successfully, contains all four new modules, and its `coverage-review --help`
  works from outside the checkout. All referenced local documentation targets
  exist. Full repository coverage and Linux GUI checks are left to GitHub CI;
  this is not a claim that those checks passed locally.
- Local logs: `runs/development/calibration-integration-20261205/` (`tests.log`,
  `final-affected.log`, `supplement.log`, `build.log`, and JUnit reports).
  Observing products, plots and these logs remain outside Git. Existing nightly
  spectra and report selections are not automatically replaced by this update.

## Design

- Extend the shared response evaluator with explicit fractional blue/red bounds,
  using linear continuation of the fitted zeropoint, as in PypeIt's UVIS
  sensitivity evaluator. Default bounds remain zero for historical replay.
- Preserve internal response gaps. Extrapolation is an edge-only operation;
  invalid extraction pixels never become valid through calibration.
- Keep response support, science arc support and standard arc support separate.
  Carry conservative, overlap-aware flags into all four FITS bands and a separate
  ASCII quality table; preserve the primary two-column ASCII format.
- Add an isolated, single-night coverage review command. Re-extract selected
  standards and target from verified raw calibrations, optionally retaining the
  detector range beyond the identified arc bracket. Keep existing sky/source/
  background gates. Detector-wide outputs are provisional review products.
- Compare distinct standards and test edge extrapolation by withholding a known
  portion of the response. Arc-edge holdouts assess extrapolation sensitivity;
  they do not establish accuracy where no independently identified line exists.
- Do not select a new nightly report, alter original data/products, silently
  splice standards, or promote review products into classification.

## Alternatives

Switching to Feige110 alone does not solve the observed cutoff: both saved native
responses begin near 4012 air Angstrom. Removing every mask would conceal missing
calibration support. Replacing the complete native engine is unnecessary. The
chosen approach adds bounded review capabilities to the shared Python engine
while preserving strict defaults and existing calibration associations.

## Implementation and checks

1. Response evaluator: test exact old behavior, linear known response recovery,
   internal gaps, invalid inputs, fractional bounds and provenance flags.
2. Export: test mixed-bin flag propagation, statistical variance scaling,
   separate shifted science/standard arc brackets, FITS/ASCII correspondence and
   unchanged strict replay. Preserve two-column primary ASCII.
3. Review runner: hash-check saved inputs, same-night/exact-setup matching, fresh
   output directory, explicit partial/failure records, source recipe reuse and
   no nightly selection side effects. Keep review products out of `run.results`.
4. Real evidence: re-extract the 2026-12-03 Gr11/slit1.5 Feige110, L745-46A and
   AT2026akcg exposures. Inspect response transfer, edge holdouts, wavelength
   extrapolation and spectra using the installed plot-style skill. Record limits
   honestly, including any failed source/background/wavelength checks.

New modules: `spectral_coverage.py` (policies, response evaluation, flags),
`coverage_review.py` (isolated workflow and command), `coverage_diagnostics.py`
(numerical diagnostics and plots). Shared changes: `native_flux.py`,
`filtered_reduction.py`, `products.py`. Tests follow these observable contracts.
Documentation is linked through `docs/PROJECT_INDEX.md`; unrelated edits remain.
