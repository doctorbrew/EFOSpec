# Spectral checks: 3 December development record

Historical development notes recovered from the pre-integration stash. Results,
limitations and delivered/planned statements below describe those saved trials,
not the latest pipeline state. For current usage see
[Pipeline diagnostics](../guides/pipeline-diagnostics.md) and
[Host emission checks](../guides/host-emission-checks.md).

Status: callable diagnostic kernels, hash-bound recipe runner, and automatic
2D-triggered Hα comparison with a nightly-log card implemented.
These are **not scientifically validated automatic acceptance checks**. They do
not change spectra, wavelength headers, flux calibration or classifications.

Run one recipe with the dedicated environment:

```sh
python scripts/check_spectrum.py /absolute/path/recipe.json
```

Results and an exact recipe copy are saved in a new
`runs/DATE/efospec/diagnostics/KIND-UTC-UNIQUE/` directory. Inputs are hashed again
after fitting. Terminal output is saved by the invocation supervisor.

Each input is `{ "path": "/absolute/input.npz", "sha256": "actual SHA256" }`.
Spectrum NPZ files contain native `wave`, `flux`, `sigma`, and Boolean `valid`
arrays. Preserve variance, wavelength convention and masks when preparing these;
do not smooth or resample the spectra to improve a result.

## Telluric recipe

Required JSON fields:

- `kind`: `telluric`; `night`: ISO observing date; `object`: source identifier.
- `spectrum`: hash-bound spectrum input.
- `template`: hash-bound NPZ with `wave` and `transmission` arrays. Supply a
  physically motivated atmospheric template already matched to the instrumental
  resolution, with coverage beyond both O2 bands and the shift search interval.
- `settings`: `medium`, `template_medium` (both `air` or both `vacuum`),
  `frame`, `template_frame` (both `topocentric`), `absorption_corrected: false`,
  `resolution_matched: true`; optional positive `shift_limit` in Angstrom.

O2 A and B bands are fitted independently with continuum and absorption-depth
nuisance parameters. Positive delta means increasing saved wavelengths. Missing
coverage, parameter bounds, ill-conditioned fits and poor fit quality cannot
pass. One band is local evidence only. Agreement remains review-required;
uncertainties omit template systematics. No correction mode exists.

## Hα recipe

Required JSON fields:

- `kind`: `halpha`; `night`: ISO observing date; `object`: source identifier.
- `transient`, `host`: hash-bound native-sample spectra from reviewed apertures.
- `reviewer`: nonempty reviewer identity; `aperture_evidence`: hash-bound file
  recording the actual extraction geometry and its parent 2D exposure.
- `settings`: `redshift`, `medium`, positive `lsf_fwhm` in Angstrom,
  `independent_errors: true` only when no shared-background covariance is omitted.

The initial kernel fits Hα and adjacent [N II] together, with separate centroids
for each regional fit, pixel-integrated Gaussian profiles and a fixed Gaussian
instrumental LSF. Observed widths and their difference are saved. Unresolved
intrinsic widths are null. Results remain inconclusive/review-required: the
narrow-plus-broad alternative, full background covariance, seeing sensitivity,
desktop paired extraction, and false-positive calibration remain
unfinished. A broader fitted blend is not yet a broad transient component.

Selected first real target: **AT2026alet, 2026-12-03**, science exposure
`EFOSC.2026-12-04T03:58:27.466.fits`. An assistant-inspected trial now uses raw apertures `[547,555)` and `[558,566)`,
with 30-pixel sky bands `[499,529)` and `[589,619)` excluding both regions.
The saved calibrated pixels are extracted with the bounded PypeIt background
(spatial degree 1). The initial conditional Hα/[N II] widths are 843 and 814 km/s;
the approximately propagated noise interval for their difference includes zero.
Moving both apertures by two pixels changes the fitted difference substantially.
This does not establish a broader transient component. The assumed catalogue
redshift is 0.027576; line/host identification and the full B-spline background
covariance remain unvalidated. `scripts/case_studies/inspect_alet_halpha.py` reproduces this
explicit one-target diagnostic without changing accepted products.

### Automatic 2D-triggered comparison

- The nightly host/redshift stage now checks each available 2D science packet.
  A significant Hα hypothesis must have a localized spatial peak at least eight
  pixels from the saved trace, within the existing ±20-pixel search. Uniform sky
  residuals and line emission centred only on the point-source trace do not
  trigger paired extraction. Single-line identities remain conditional.
- Automatic eight-pixel boxcars sample the trace and nearby peak. Two finite sky
  bands flank both, with 25-pixel guards; prefer 30 pixels per side, minimum 15.
  Unsupported geometry or detected line contamination in sky produces a skip.
  The existing bounded PypeIt background engine performs extraction; no accepted
  extraction recipe is changed. Selection/seeing contamination still needs review.
- Fit observed Hα/[N II] widths on native samples, propagate approximate shared
  row-wise sky covariance in 150 noise trials, and test ±2-pixel aperture shifts.
  Full B-spline covariance and a calibrated instrumental LSF remain unavailable;
  intrinsic widths and broad-component detections are intentionally withheld.
- The primary three-group redshift acceptance gate and telluric masks stay in
  force. A separate spectrum-only Hα hypothesis and per-group rejection reasons
  explain visible lines without assigning a redshift. Supplemental fits through
  terrestrial masks are clearly flagged and cannot validate the primary result.
- Save every attempt, including skips/failures, under `diagnostics/host-comparison-UTC/`.
  The HTML reads saved results, checks inputs/artifacts, selects the latest attempt
  per exposure, and displays only evidence matching the currently displayed
  spectrum. It does not rerun fitting. PDF/JPG, extracted arrays and JSON are linked.
  Terminal progress and rejection reasons are captured in the dated transcript.

Replay a single saved exposure without rerunning reduction:

```sh
python scripts/check_host_comparison.py 2026-12-03 --record /absolute/same-night/QC/exposure/redshift.json
python scripts/build_epoch_fieldnotes.py 2026-12-03
```

For **AT2026alet**, the automatic selection is `[547,555)` / `[556,564)` with sky
`[492,522)` / `[589,619)`. Its spectrum-only Hα hypothesis is z≈0.02783
(topocentric; not an accepted redshift). Observed widths are 857±118 and
790±68 km/s; the approximate noise interval for their difference is −83 to
+124 km/s. Aperture shifts give differences of 203 and 6 km/s. There is no
convincing width excess under this diagnostic; the earlier manually inspected
aperture trial is preserved separately.

The original redshift failure is reproducible: Hα+[N II] is strong (S/N≈23),
Hβ is below threshold (≈3.7 and width-bound), [O III] is weak (≈2.1), and [O II]
is outside useful coverage. Expected [S II] lies in the 6850–6960 Å vacuum
telluric exclusion; an unmasked supplemental fit reaches ≈5 but cannot count
toward acceptance. Hα+[N II] and [S II] would still be only two line groups.
The red-side doublet is [S II] λλ6716,6731 (air), not [S III]; see the
[SDSS spectral-line table](https://www.sdss4.org/dr17/spectro/spectro_basics/).

## Cosmic-ray evidence

Native science/standard processing already enables PypeIt CR masking. New native
preparations now save `native/cosmic-mask.npz` and `cosmic-mask.json` before source
finding, with full-frame flags, calibrated pixels, inverse variance, parameters,
PypeIt version and raw/mask hashes. Combined bad-pixel-mask propagation is checked.
No second cleaning pass or interpolated extraction image is introduced. Archive
replay remains a separate, unvalidated CR route. Real-frame acceptance and
before/after/mask report plots remain pending.

### Hα+[N II] redshift route

Delivered: `halpha_redshift.py` runs automatically in the nightly redshift stage
when the three-group search returns `no_reliable_line_system`. It never overrides
an ambiguous or spatially rejected multi-group solution. Catalogue redshifts are
not used as priors.

The alternative requires localized line emission at least eight pixels off the
saved trace, within twenty pixels, and supported two-sided geometry. It fits
pixel-integrated Hα and [N II] with common redshift/width and fixes the integrated
[N II] 6584/6548 ratio to 3, following the common
[SDSS fitting convention](https://www.sdss3.org/dr10/algorithms/redshifts.php).
All three line cores need unmasked coverage. Hα and [N II] 6584 each require
S/N ≥5, Δχ² ≥30 over a separately optimized Hα-only model, reduced χ² ≤3,
and unconstrained fit parameters. Multiple passing Hα hypotheses remain ambiguous.
The weaker 6548 component need not be independently detected; its flux is tied.

Passing results are explicitly **provisional Hα+[N II] complex candidates**,
with one independent complex recorded. They are not confirmed host assignments
or calibrated false-positive probabilities. Formal redshift errors condition on
the fixed line ratio, common width and identity; wavelength, illumination,
background and model systematics remain excluded. The heliocentric correction
uses the existing Astropy workflow; unvalidated wavelengths remain flagged.
Other alternative line identifications are not exhaustively ruled out by this
single-complex route. A future validation campaign must establish its reliability.

The nightly table and redshift card show the method, formal uncertainty, component
significance, Δχ² and labelled 1D/2D fits. Accepted spectra are unchanged. Existing
saved exposures can be rechecked without reduction or a catalogue query:

```sh
python scripts/refine_host_redshift.py 2026-12-03 --record /absolute/same-night/QC/exposure/redshift.json
python scripts/build_epoch_fieldnotes.py 2026-12-03
```

This creates a new `QC/redshift-refinements/UTC/` revision and a per-exposure
pointer. The report applies it only to the exact parent record and unchanged
raw/product/image/diagnostic hashes. A newer reduction or redshift attempt takes
precedence; unrelated exposure records remain visible. Earlier evidence is retained.

AT2026alet passes the new route: topocentric z=0.0278747, formal σz=0.0000579,
Hα S/N=25.9, tied [N II] 6584 S/N=11.0, Δχ²=63.3, reduced χ²=1.17.
These differ from the earlier free-amplitude fit because the nitrogen ratio is
now constrained. The former three-group rejection remains historical evidence.
