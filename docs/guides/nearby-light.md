# Investigate nearby galaxy light

**Delivered:** `efospec nearby-light` is an explicit, optional diagnostic command.
It is never called by `reduce_epoch.py`, `efospec night`, report regeneration,
or classification. It saves matched main/nearby apertures in a fresh subfolder;
it does not select a new primary spectrum or change the nightly report.

## Run one target

Use the dedicated EFOSpec environment and an explicit saved reduction. For the
immediate shoulder of AT2026alij on 5 December:

```sh
conda activate efospec
cd /Users/avinash/Work/Reduction/EFOSpec

efospec nearby-light 2026-12-05 \
  --run runs/2026-12-05/efospec/nightly/20261206T085856Z-62e75f/reduction \
  --target AT2026alij \
  --offset 10 --radius 3 \
  --trial-offset 8 --trial-offset 12 \
  --redshift 0.05079794013124894
```

- `--offset` is required: nearby centre **minus the saved main trace**, in detector
  spatial pixels. Positive increases the saved 2D array's spatial column; negative
  selects the other side. Do not infer the sign from a rotated acquisition image.
- `--radius 3` means both boxcars are **6 pixels wide**. They follow the same saved
  trace curvature; the nearby region is not independently traced.
- Optional `--trial-offset` values are absolute offsets from the main trace, not
  increments from the selected nearby aperture. The example tests +8/+12 pixels.
- `--target` is exact and case sensitive. If a target has several successful
  exposures in the run, add `--raw EFOSC.YYYY-MM-DDTHH:MM:SS.sss.fits` to select one.
  The command refuses ambiguity; it never chooses an exposure silently.
- `--redshift` is optional and must be **topocentric**. It enables fixed-window
  Hβ, [O III] 5007 and Hα+[N II] blend diagnostics. It does not fit a redshift,
  assign a host, or change adopted metadata. The number above is specific to
  the earlier AT2026alij review; do not reuse it for another target.
- Default continuum comparison: air 5400–6200 Å, excluding 5550–5600 Å. Override
  with `--continuum LOW HIGH` and repeatable `--exclude LOW HIGH`; supplied
  exclusions replace the default. Choose an appropriate clean band for other
  setups. A missing/nonpositive main continuum yields no continuum ratio.

For another target, explicitly select its night, reduction and offset. **No
10-pixel offset, target name or redshift is hard-coded into the pipeline.**

## Outputs and replay

The command prints its output location:
`runs/DATE/efospec/diagnostics/TARGET-nearby-light-UTC/`.
Every invocation creates a new revision. `--output` may select another fresh
subfolder under that night's `diagnostics/`; existing folders and paths outside
that directory are refused.

- `main.*`, `nearby.*`, optional `trial_1.*`, `trial_2.*`: FITS/ASCII/NPZ, with
  air wavelengths, electron counts, flux, errors, masks and calibration flags.
- `README.md`, `comparison.json`: settings, continuum ratios, optional line
  integrals/EWs, coverage and conditional random uncertainties.
- Spectrum comparison, 2D aperture placement/spatial profile, and optional line
  comparison: PDF plus 300-dpi JPG and PNG previews. Blue is main, red nearby;
  grey dotted traces indicate optional placement trials. Full-spectrum display
  uses P1–P99 limits; exports retain all values. The shape panel uses labelled
  30-Å inverse-variance bins and conditions its errors on the continuum scale.
- `parent-result.json`: original calibration, wavelength and identity evidence.
- `recipe.json`: settings and input hashes for replay.
- `verification.json`: unchanged protected-file hashes, plus output hashes. Its
  presence marks a successfully completed run; a plotting failure may leave an
  incomplete folder that must not be treated as a finished comparison.

Replay from the project root using the actual saved recipe path:

```sh
efospec nearby-light 2026-12-05 \
  --recipe runs/2026-12-05/efospec/diagnostics/TARGET-nearby-light-UTC/recipe.json
```

A recipe replay refuses changed scientific inputs and settings overrides. To
change an aperture, use a new explicit command. Inputs must remain available at
the recorded paths. Report updates alone do not invalidate a scientific recipe.

## Scientific limits

The command calls the shared PypeIt 3.0.0 boxcar extractor on the saved processed
image, sky, inverse variance and masks. **It performs no new background fit.**
Incomplete or masked apertures are rejected, never rescaled or interpolated.
It reuses the saved response, exposure and extinction, with no response
extrapolation. Detector-review wavelengths retain science/standard wavelength
flags outside arc support; this does not promote their validation status.

Separate apertures do not remove overlapping seeing wings or spatially extended
galaxy light. Light already removed by the saved sky cannot be recovered here.
Neither output is automatically “SN only” or “galaxy only”; this is an
investigation of spatial differences, not a deblend or host-subtracted delivery.
Narrow-aperture losses and original reduction warnings remain applicable.

Continuum ratios use common valid native rows across the main, nearby and trial
apertures. Line integrals use fixed observed-vacuum windows with a weighted local
linear continuum and air-wavelength integration widths. Hα+[N II] is a blend,
not separate line fluxes. Incomplete windows retain a partial integral but no
EW. Random errors include the local continuum-fit covariance, including its
covariance with the line area; shared sky, trace and calibration systematics
are excluded. No automatic astrophysical interpretation is made.

For a new sky fit, use the separate [bounded background workflow](polynomial-background.md)
and [background policy](../science/local-pypeit-background.md). For nightly
host/redshift evidence, see [host emission checks](host-emission-checks.md).
