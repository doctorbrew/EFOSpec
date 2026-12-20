# Spectral coverage and response extrapolation

Implemented: detector coverage is the default for fresh native reductions in
the shared Python/PypeIt engine. Wider products are provisional; retained pixels
do not establish wavelength or absolute-flux accuracy.

## Default for every fresh reduction

`python scripts/reduce_epoch.py YYYY-MM-DD`, `efospec night` and `reduce-daily`
retain the full usable detector window for **every supported setup**, for both
science and standards. This applies to every fresh invocation, including a new
revision of an already processed date; no extra coverage flag is needed.
Gr11/Gr13 Free/GG495 and Gr16/OG530 share this policy. For Gr16/OG530,
the [nightly red sky checks](sky-correlation-qc.md#nightly-gr16-review-counts)
gate provisional flux. A shorter physical reference such as L745a limits
the response fit to the measured overlap. The full counts grid is retained
and response samples outside the reference remain invalid.

The La Silla extinction table ends at 9000 Å. Beyond its red limit PypeIt
holds extinction at 0.01 mag per airmass. Treat the red continuum scale as
provisional even within the standard's response coverage.

Extraction and counts export no longer truncate at the outermost identified arc
lines. Flux export retains only the region supported by the observed standard
response. There is no fixed 3900 or 3400 Angstrom cutoff and no default response
extrapolation. Bad pixels and unsupported response intervals remain invalid.
The paired `reduce-native`, standalone `reduce-filtered`/`reduce-red` commands,
and backup-standard preparation use the same default.

The saved `wavelength_coverage=detector` setting enables the existing
`detector-review` calibration flags, provisional FITS/ASCII labels and report
warning. Science and standard wavelength extrapolation are flagged separately;
red sky checks do not validate the blue wavelength solution. Rescue and backup
flux export preserve the coverage recorded in their saved counts.

Use `--wavelength-coverage arc-bracket` for an explicitly strict new reduction.
The earlier `--gr11-coverage` option remains a legacy Gr11/Free-only override.
Resuming or re-extracting a historical revision preserves its recorded policy;
missing coverage metadata means strict cropping. A policy change requires a new
revision. Manual and nearby-background recovery inherit the parent's policy.
Incremental processing rejects older cropped products/responses when detector
coverage is requested; the existing exclusion of provisional products from
automatic reuse remains in effect. Explicit archive/IRAF replay is unchanged.

See the [SN2026akcg verification on 7 and 8 December](../history/gr11-blue-coverage-2026-12-09.md).

## Separate limits

- **Detector extraction:** finite, increasing wavelengths and usable detector
  pixels; source, aperture and bounded two-sided background checks still apply.
- **Science wavelength support:** identified arc-line bracket shifted by the
  exposure's measured air-wavelength flexure. Red sky-line agreement does not
  independently validate a blue extrapolation outside that bracket.
- **Standard wavelength support:** the standard has its own shifted arc bracket
  and sky-check status. Science flexure is never transferred to the standard.
- **Response support:** the accepted standard continuum constrains the response.
  Stellar-line masks may move its endpoints inward even when extracted counts
  exist. Invalid internal response intervals remain invalid.

`CoveragePolicy(extrap_blu=0, extrap_red=0, wavelength='arc-bracket')` preserves
strict behavior. Optional fractional bounds permit linear continuation of the
fitted zeropoint against **vacuum** wavelength, using the adjacent supported
edge samples. This matches the continuation used by PypeIt's UVIS sensitivity
evaluator; it is not a new measured sensitivity. The blue bound is
`(1-extrap_blu) * supported_min`, and the red bound is
`(1+extrap_red) * supported_max`. Fractions must be finite and in `[0,1)`.
The requested fraction is a hard bound, not an accuracy guarantee.

The physical standard reference itself is not extrapolated. Missing extraction
pixels and internal response gaps cannot be repaired by this option. Conversion
still uses electrons per spectral pixel, exposure time, La Silla extinction,
and the vacuum/air bin-width Jacobian. Bin-overlap resampling propagates variance
with squared weights; partially unsupported output bins remain invalid.

`detector-review` retains the optical detector window outside the fitted arc
bracket. It leaves the original wavelength solution and validation gates intact;
it neither invents new line IDs nor promotes those pixels to calibrated truth.
Its products have `WAVEVAL=False`. Strict application of a response created in a
detector-wide review also masks its unsupported standard wavelengths.

## Isolated single-night command

The command requires an existing same-night native reduction with exactly one
saved science exposure for the named target and matching standard exposures.
It reopens and verifies raw/master/product hashes, then extracts fresh spectra.
It preserves reviewed source geometry and its recorded validation policy.

```sh
# Response extension only; retain the science/standard arc brackets.
efospec coverage-review 2026-12-03 \
  --run runs/2026-12-03/efospec/nightly/20261204T082800Z-4e24b6/reduction \
  --target AT2026akcg --extrap-blu 0.05 --extrap-red 0.05 --rebuild-calibrations

# Explicit wider wavelength experiment, in another new revision.
efospec coverage-review 2026-12-03 \
  --run runs/2026-12-03/efospec/nightly/20261204T082800Z-4e24b6/reduction \
  --target AT2026akcg --wavelength-coverage detector-review \
  --extrap-blu 0.05 --extrap-red 0.05 --rebuild-calibrations
```

Run from the EFOSpec checkout in its dedicated environment. Use the actual saved
revision for your target; the example parent above is the audited local run.
`python -m efospec coverage-review` and the earlier
`python -m efospec.coverage_review` entry point use the same runner and options.

Default destination: a new timestamped directory in
`runs/2026-12-03/efospec/coverage/`. `--output` must name a fresh directory within
that night's EFOSpec root, separate from the original reduction. An explicit
`--reviewed-sources` overrides the adjacent revision's reviewed-source file.
Current review scope: Gr11/Gr13 Free; other setups fail explicitly.

`--rebuild-calibrations` retains the saved raw associations but constructs fresh
masters within the new revision. It is required for runs predating the
[detector-gain correction](detector-gain.md); old masters cannot be combined
with the corrected electron conversion. All standard responses are also rebuilt.

The command compares each same-night, exact-setup standard separately. It does
not splice their responses or change the nightly standard association. Products
are stored under `review_products`; `results` remains empty so they do not enter
the normal classification/delivery path. It writes no nightly index or pointer.
Exit 0 means the review ran; exit 2 means partial/failed processing. Neither
exit code certifies scientific validity. Earlier attempts remain untouched.

## Output provenance

The four-band primary FITS, physical flux units, wavelengths and legacy primary
filenames are retained. `VALID` continues to mean finite, supported numerical
flux, including explicitly requested extrapolation in a review. A new
`CALIBRATION_FLAGS` extension has the same four-band order:

| Bit value | Meaning |
| --- | --- |
| 1 | Invalid flux bin |
| 2 | Response extrapolated beyond its accepted continuum support |
| 4 | Science wavelength outside its shifted arc-line bracket |
| 8 | Response uses standard wavelengths outside that standard's shifted arc bracket |

Flags are combined with bitwise OR. Any contributing native-bin flag propagates
to the resampled bin. Interpolation also retains the flag if either contributing
standard response sample is outside its arc support.

The primary `.asci` remains two columns, with a provisional header linking its
`.quality.asci` companion: wavelength plus all four band flags. Statistical
uncertainties remain in FITS band four. The response FITS records `ARCLO`,
`ARCHI` in vacuum Angstrom and `WAVEREV`; the exported spectrum records `COVPOL`,
`EXTRBLUE`, `EXTRRED`, `EPSTATUS=PROVISIONAL` and `FLXVALID=False`. Review-native
count FITS also carry the wavelength policy and bracket, with explicit OPT/BOX
wavelength-extrapolation columns in the tabular counts product.

## Required interpretation

- Distinct-standard transfers test agreement across observed exposures, including
  time-dependent transparency, slit losses and source centering. They do not
  identify a correct absolute scale by themselves.
- Response-edge tests withhold 150 Angstrom of accepted continuum, refit, and
  compare extrapolated predictions to the excluded measurements. They test the
  local continuation method on one standard, not an unmeasured outer edge.
- Arc-edge tests omit one extreme line at a time and refit with the original
  polynomial degree. The withheld residual and detector-endpoint shift measure
  sensitivity; neither is an independent wavelength error bound.
- Statistical errors exclude response-fit, extrapolation, wavelength, slit-loss
  and transparency systematics. No telluric/second-order correction is added.

See the [4 December evidence](../history/spectral-coverage-2026-12-04.md) and
[implementation plan](../development/spectral-coverage-plan.md).
The [daily-standard policy](daily-standard-calibration.md) remains the normal
delivery workflow. Upstream reference:
[PypeIt sensitivity functions](https://pypeit.readthedocs.io/en/stable/api/pypeit.sensfunc.html).
