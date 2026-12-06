# Nearby-light usage

**Opt-in only:** compares the main trace with a selected nearby region using the
saved PypeIt sky. Normal reduction, classification and report generation never
invoke it. Accepted spectra and the nightly report stay unchanged.

```sh
conda activate efospec
# From the EFOSpec checkout:
efospec nearby-light 2026-12-05 \
  --run runs/2026-12-05/efospec/nightly/20261206T085856Z-62e75f/reduction \
  --target AT2026alij --offset 10 --radius 3 \
  --trial-offset 8 --trial-offset 12 \
  --redshift 0.05079794013124894
```

| Option | Meaning |
|---|---|
| `--run`, `--target` | Explicit saved reduction and exact target name; add `--raw BASENAME.fits` for multiple exposures. |
| `--offset` | Required nearby centre minus main trace, in detector spatial pixels; negative selects the other side. |
| `--radius` | Both boxcar half-widths; default 3 means 6 pixels wide. |
| `--trial-offset` | Optional absolute offsets from main, repeatable; the example tests +8/+12 pixels. |
| `--redshift` | Optional topocentric redshift for fixed Hβ, [O III] 5007 and Hα+[N II] blend windows; never fitted. |
| `--continuum LOW HIGH` | Air-Å normalization band; default 5400–6200. |
| `--exclude LOW HIGH` | Repeatable excluded continuum bands; replaces default 5550–5600. |

Choose the night, target, offsets and redshift for each investigation; the example
values are specific to AT2026alij. Offset signs refer to the saved detector array,
not a rotated acquisition image.

Outputs go to a fresh `runs/DATE/efospec/diagnostics/TARGET-nearby-light-UTC/`:
FITS/ASCII/NPZ spectra, PDF/300-dpi JPG/PNG figures, measurements, a compact README,
and a hash-bound recipe. `--output` may name another fresh subfolder there.
Replay with `efospec nearby-light DATE --recipe /path/to/recipe.json`; changed
scientific inputs or settings overrides are refused. Recorded inputs must remain
available. `verification.json` marks completion; failed runs can leave partial folders.

Separate apertures **do not deblend SN and galaxy light** or refit the sky.
Partial apertures are masked; response extrapolation is disabled and wavelength
flags retained. Errors omit shared sky, trace and calibration systematics.
Continuum ratios use common valid native rows; normalized shape plots use
labelled 30-Å weighted bins, while downloads retain native samples. Line errors
include local continuum covariance; partial windows get no EW. Original warnings
and aperture losses still apply. Full-spectrum display uses P1–P99 limits.

[Host emission checks](host-emission-checks.md) ·
[New background fits](polynomial-background.md) ·
[Background policy](../science/local-pypeit-background.md)
