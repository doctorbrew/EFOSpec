# Recover failed native exposures

**Delivered:** automatic failure-only background retries in normal nightly reduction, plus explicit commands for inspecting alternatives, selecting report products, refitting an arc and checking standard-star flux scales. Outputs remain in new dated revisions.

## Automatic fallback during nightly reduction

Run the usual `python scripts/reduce_epoch.py YYYY-MM-DD`. No recovery command is needed for eligible failures:

1. Run the default source finding, wavelength checks and background selection.
2. If the final automatic background selector fails, try the nearest two-sided bands: prefer 30 pixels, allow narrowing to 15, retain the same source aperture and neighbour exclusions. Compare spatial degrees 1 and 2 on identical interleaved withheld pixels. Refit the winning eligible model with all supported samples and continue through the usual extraction gates. If geometry still leaves insufficient room, the existing calibrated-window expansion repeats this process in a wider window.
3. If source/background extraction still fails, look for a previously selected, checksum-verified recovery recipe for **this exact raw exposure and setup**, under this night's `nightly/*/QC/manual-recovery-selection.json`. Retry it once on freshly calibrated pixels. Conflicting recipes, changed files, provisional products or missing positive-source evidence prevent adoption. An explicitly supplied reviewed recipe takes precedence and is never replaced by automatic lookup.
4. Continue counts, same-night response selection and flux export through their existing checks. A successful retry enters the regular nightly products automatically; its source card is marked **Automatic background recovery; review required**. The first failure remains in `background-retry.json` or `automatic-recovery.json`, alongside the retry provenance. Failed retries remain failures with both reasons recorded.

A successful default is not rerun. Missing/ambiguous sources without reviewed geometry, missing calibrations or responses, and wavelength validation failures are not bypassed by background retries. The existing wavelength-failure path still retains review counts without promoting them to validated flux. This fallback does not automatically select an off-night arc template or rescale discrepant standards.

## Explicit command names

| Command | Purpose | Compatibility alias |
| --- | --- | --- |
| `compare-background-extractions` | Extract and compare background alternatives for one failed raw exposure | `recover-exposure` |
| `use-extraction-in-report` | Select one checked trial for the nightly report and future exact-exposure retry | `select-recovery` |
| `refit-arc-from-template` | Refit the current raw arc using a verified native template | `recover-calibration` |
| `check-standard-flux-scale` | Compare independently observed standard-star flux scales | `check-standard-transfer` |

The original names remain working aliases. These manual tools create fresh output directories and retain earlier trials.

## Background recovery

Start with a saved failed native exposure and an explicitly inspected recipe. `efospec prepare-recovery RUN --raw BASENAME --output NEW_DIRECTORY` produces candidate recipes without extracting. Review the source position, FWHM, radius and background bands in the desktop GUI or recipe before running trials. Keep the saved input hashes; do not copy geometry from another object.

The recipe must select one manual source and `sky.mode: "polynomial"`, with two finite `sky.include` bands, one on each side. Prefer 30 pixels per side; allowed widths are 15–50 pixels. Coordinates are zero-based, half-open raw-detector pixels. Explicit exclusions are retained. See [background policy](../science/local-pypeit-background.md) and [recipe workflow](polynomial-background.md).

Example for one observing night, using the reviewed AT2026alfk recipe:

```sh
conda activate efospec
run_dir=runs/2026-12-07/efospec/nightly/20261208T090555Z-18d4af/reduction
recovery_dir=runs/2026-12-07/efospec/nightly/20261208T090555Z-18d4af/QC/alfk-reviewed-trials

efospec compare-background-extractions "$run_dir" \
  --raw EFOSC.2026-12-08T01:01:04.304.fits \
  --recipe runs/2026-12-07/efospec/diagnostics/rereduction-20261208/AT2026alfk-near-degree1-recipe.json \
  --output "$recovery_dir" --degrees 1 2 --offsets 0
```

The recipe above is local observing-night evidence, not distributed example data. Use the actual recipe and failed raw basename from your selected revision for another exposure.

- Defaults: degrees 1 and 2, unchanged band placement, full-spectrum sky validation. Optional `--offsets -2 0 2` moves both bands outward/inward by the specified amount. Offsets are limited to ±5 pixels and the grid to nine trials. Degrees 1–3 are supported.
- All candidates are compared on the same spatially interleaved withheld pixels. Ranking never uses source brightness, extraction S/N or training chi-square. Legal fitted candidates are then freshly extracted with the shared native engine and same-night response checks.
- `background-comparison.json` retains scores, rejected candidates and support limitations. `recovery.json` records every extraction, failures, wavelength status, hashes and the recommended trial. `trials/001/`, etc., retain native/FITS/ASCII products and recipes.
- Only a completed trial with supported flux and passing wavelength checks can be recommended. A provisional export may remain as evidence but cannot be selected by this workflow. Exit 1 means no eligible trial; exit 2 indicates invalid input or an operational error. Individual failed trials remain recorded even when another trial is eligible.
- Flux comparisons use common observed-air wavelength bins of 100 Å without filling missing samples. Ratios require positive reference-bin flux. They measure conditional sensitivity, not propagated background uncertainty or host deblending accuracy.

Inspect the recommendation and alternatives. Render the desired trial with the existing house-style plot command, then explicitly select its ID:

```sh
python scripts/preview_spectrum_style.py --run "$recovery_dir/trials/001" --no-legacy
efospec use-extraction-in-report "$recovery_dir" --trial 001
python scripts/build_epoch_fieldnotes.py 2026-12-07
```

Selection rechecks raw-exposure identity, input/product hashes and wavelength acceptance. It preserves unrelated selected exposures, saves the previous selection JSON, and atomically updates the pointer. A previous group containing this raw exposure and other exposures is rejected for replacement, rather than silently dropping the other products. Earlier failures and revisions remain in the report archive. Plot creation must precede selection so the generated figures are bound too. Selecting a trial is a presentation choice, not scientific validation.

## Recover a raw arc with a native template

```sh
efospec refit-arc-from-template "$run_dir" \
  --raw EFOSC.2026-12-08T00:47:18.688.fits \
  --template runs/2026-12-03/efospec/coverage/20261204-gain-corrected-review-01/extractions/EFOSC.2026-12-04T01:37:05.191/calibration \
  --output runs/2026-12-07/efospec/nightly/20261208T090555Z-18d4af/QC/gr11-template-recovery
```

The template must be a complete, hash-verified native group with exactly matching grism, filter, slit, binning, readout and image setup. Its saved solution must pass current validation. The template supplies identification seeds; the current raw arc is remeasured and refitted with the unchanged physical, coverage, ambiguity and held-out gates. Raw-only templates do not introduce archived IRAF calibration products.

The fresh `calibration/` directory can be passed to an existing native reducer's `--calibration-group` option. It must still match that reducer's current raw associations. This command builds calibrations; it does not extract science or certify exposure-specific flexure. See [wavelength recovery](wavelength-recovery.md).

## Check flux transfer between standards

```sh
efospec check-standard-flux-scale \
  runs/2026-12-07/efospec/nightly/20261208T090555Z-18d4af/QC/standard-recovery-20261208 \
  --output runs/2026-12-07/efospec/nightly/20261208T090555Z-18d4af/QC/standard-transfer-review
```

This consumes a run containing flux-exported standards, their native counts, and the responses actually used. It requires another same-night, exact-setup standard exposure with validated wavelengths. Self-calibration is rejected. It writes `standard-transfer.json` and ratio/mask arrays, recording continuum scale and shape departures against the physical reference. It does not choose a different response, rescale flux, edit FITS flags, or declare absolute calibration valid. Exit 1 preserves diagnostic failures for review.

The [8 December validation record](../history/recovery-workflow-2026-12-08.md) documents the actual recovery trials and their limits.
