# Pipeline progress and spectral diagnostics

## Live output and saved logs

- `python scripts/reduce_epoch.py DATE`, the separate dated workflow scripts and
  `efospec night DATE` show compact stage summaries, the process/retain plan,
  numbered same-night exposure updates, warnings and the final report path.
  Routine PypeIt output stays in the logs; a status line every 30 quiet seconds
  confirms the current stage is still running. Repeated identical warnings are
  counted on screen and retained in full in the transcript.
- Each same-night exposure retains short `done` lines for completed calibration,
  detector processing, wavelength diagnostics, extraction and exports. Review,
  unvalidated and experimental qualifiers remain visible; `done` records that
  a step finished, not that its scientific validation passed.
- Add `--verbose` to these commands for the full live worker output. Other
  commands keep their existing output formats; commands returning JSON retain
  stdout for that result (`efospec download --json` requests JSON explicitly).
- Full CLI stdout/stderr, native subprocess output, exit code and elapsed time are saved in `runs/DATE/efospec/logs/DATE-terminal-*.log`, or `runs/development/logs/` when no date is supplied. Stage logs remain in the dated revision. Repeated stage invocations retain earlier logs.
- Supply `--project-root` for dated scripts when running from another checkout. The report-building wrapper retains its own transcript. An interrupted or failed reduction remains a failed attempt.

## Nightly wavelength review

- Before extraction, [match the 2D sky](../science/sky-correlation-qc.md) and apply a passing scalar offset once. The nightly card shows the applied air shift or “Sky unshifted”.
- After export, measure the O₂ B (6820–7000 Å) and A (7540–7790 Å) bands independently on the topocentric primary spectrum or optimal review counts. Vacuum counts are converted to air for this comparison. Exclude masked, extrapolated and unsupported pixels. No atmospheric absorption is removed.
- Find the measurements and any separate trial in `wavelength_calib/` or download them from the source card. The trial table pairs `WAVE_ORIGINAL` and `WAVE_TRIAL` in air Å with the same object samples. `O2SHIFT` is the residual added to the already sky-referenced grid. Never add `WAVSHIFT` again. The parent spectrum, 2D map, flux calibration and release selection stay unchanged.

The cached [PypeIt atmospheric PCA](../science/telluric-correction.md) supplies the mean template. Missing model data leaves the diagnostic unavailable. Each band fits a continuum, depth and offset over ±15 Å at trial resolving powers 250, 350, 500, 700 and 1000. Use the best acceptable fit with at least 20 samples, 70% coverage, reduced χ² ≤ 3 and χ² improvement ≥ 25 over a continuum alone.

A trial requires a passing sky check, two same-sign offsets each at least 2σ from zero, formal errors ≤ 1.5 Å and agreement within both 1.5 Å and 3 combined σ. The inverse-variance weighted shift must be significant at 3σ and no larger than one sampled pixel. Both remeasured residuals must be ≤ 1.5 Å in magnitude. These experimental thresholds and formal errors omit template mismatch and resampling covariance. Remeasuring the same bands tests internal consistency only.

## Final-spectrum telluric wavelength checks

Run an explicit recipe against the final **uncorrected**, topocentric spectrum:

```sh
python -m efospec check-spectrum runs/2026-12-03/efospec/check-recipe.json --project-root .
```

`scripts/check_spectrum.py` is the equivalent standalone entry point. The diagnostic writes a new `runs/DATE/efospec/diagnostics/telluric-TIMESTAMP/` directory, containing a replay-safe recipe, the original recipe bytes and a checksummed result. It never rewrites the parent spectrum or applies a shift. Rebuilding the nightly report displays diagnostics whose inputs match its displayed products.

Example recipe (replace paths and hashes with the actual files):

```json
{
  "kind": "telluric",
  "night": "2026-12-03",
  "object": "AT2026alet",
  "spectrum": {
    "path": "path/to/final_spectrum.fits",
    "sha256": "SHA256_OF_SPECTRUM",
    "format": "efospec-fits"
  },
  "template": {
    "path": "path/to/matched_template.npz",
    "sha256": "SHA256_OF_TEMPLATE"
  },
  "settings": {
    "medium": "air",
    "template_medium": "air",
    "frame": "topocentric",
    "template_frame": "topocentric",
    "absorption_corrected": false,
    "resolution_matched": true
  }
}
```

- Relative paths are resolved beside the submitted recipe; the saved replay recipe binds absolute input paths. A template NPZ contains increasing `wave` in Angstrom and finite `transmission` in `(0,1]`; supply a resolution-matched, independently referenced atmospheric template. Record its origin and resolution evidence in `template_provenance`.
- `efospec-fits` reads flux, statistical sigma and VALID from the original four-band EFOSpec product. Its object, observing date, wavelength medium, reference frame and uncorrected status must agree with the recipe. For explicit array experiments, omit `format` and supply an NPZ with `wave`, `flux`, `sigma`, `valid` instead; their conventions are the caller's responsibility.
- O2 B and A bands are fitted independently, with offset, absorption depth and a local linear continuum. Missing coverage, too many masked samples, featureless templates, poorly constrained fits and boundary solutions are withheld. Disagreeing bands remain flagged.
- Positive offset means `lambda_corrected = lambda_saved + delta_angstrom`. The applied offset is always zero. Formal covariance errors exclude template, line-spread-function and rebinned-noise systematics. Even agreeing bands require review; thresholds have only limited real-data testing.
- This check is distinct from 2D sky flexure and from atmospheric absorption removal. The preserved legacy `checkwavestd` compares 1D atmospheric features and adjusts CRVAL1; EFOSpec deliberately reports a diagnostic only. See [telluric correction policy](../science/telluric-correction.md).

## Cosmic-ray evidence before tracing

The raw-only native science/standard path already enables PypeIt's cosmic-ray masking. Each new preparation now saves `native/cosmic-mask.json` and `native/cosmic-mask.npz` **before source finding**: mask, combined bad pixels, calibrated detector array, inverse variance, raw hash, PypeIt version and rejection parameters. These arrays are not interpolated by EFOSpec. Successful count exports bind the files into product hashes; the nightly report exposes the evidence. Failed preparations still retain the sidecars in their attempt directory.

This records the native mask and verifies propagation. It does not certify every flagged pixel as a cosmic ray or establish that sharp astrophysical features are never rejected. Legacy archive replay retains its explicit processing policy.

## Hα comparison scope

The existing paired transient/nearby-host comparison remains provisional. It includes shared-background covariance and aperture sensitivity, but its common-width Hα+[N II] model is not a broad-component model-selection test. AT2026alet does not provide a validated broad-Hα detection or SN/host deblending result. Broad-component injection/recovery, false-positive calibration and empirical spatial LSF/seeing checks remain separate scientific validation work.

[Integration evidence and completed tasks](../history/pipeline-diagnostics-2026-12-04.md).
