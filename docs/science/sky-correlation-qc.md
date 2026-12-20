# Full-spectrum wavelength failure diagnostics

Delivered: native `full-spectrum` failures automatically retain a
`sky-diagnostics/packet.json` and hash-bound `arrays.npz` alongside
`sky-check-failed.json`. Diagnostic I/O failures are recorded without hiding
the original wavelength rejection. No installed PypeIt files are modified.

The packet includes the calibrated detector window, original air wavelength
map, exact sampling mask, sampled sky, resolution-matched observed/template
spectra and PypeIt's seven correlation samples and fitted coefficients. Both
measurement stages are retained if failure occurred after correction.

## Inspect a failure

Use the EFOSpec environment and a fresh directory inside that night's QC revision:

```sh
python -m efospec sky-diagnose \
  runs/2026-10-28/efospec/nightly/REV/reduction/wavelength-review/exposures/RAW/sky-diagnostics/packet.json \
  --output runs/2026-10-28/efospec/nightly/REV/QC/sky-diagnosis-NEW \
  --trial-correction
```

`python -m efospec.sky_diagnostics` provides the same interface. Earlier failures
lack the newly captured arrays: replay their original hash-verified native
window and exact sampling mask into a new diagnostic revision. Do not transfer
curves from a different extraction or guess the mask from display shading.

The command writes structured measurements, arrays, execution logs, source
snapshots and PDF + 300-dpi JPG plots using the root `plot_style.py`.
It creates no standalone diagnostic HTML. Retain review notes in the main
nightly report; show the plots directly when discussing a failure.

- Sky/template overlays use high-pass filtering and L2 normalization for display;
  twenty edge samples are omitted to match the normalized-correlation check.
- Peak plots retain PypeIt's original samples and quadratic, plus the separately
  normalized high-pass correlation. This diagnostic uses a quarter-pixel grid.
- Controlled trials vary the quadratic window (3/5/7 samples), trim 2/5/10/20
  samples from each edge, remove only the initial observed-sky percentile clip,
  or remove only the later line-amplitude ceilings.
- Clipping trials implement PypeIt **3.0.0** processing. They must reproduce the
  saved baseline correlation and peak before reporting alternatives. Other
  versions and mismatches explicitly suppress those trials; original plots remain.
- Optional correction trials remeasure the full-range offset on a temporary
  wavelength map only when the full-range quality checks pass. They never modify
  the saved spectrum, apply a correction, or activate a report selection.

## Interpretation and limits

The summary names weak/ambiguous peaks, coverage, fit-shape, estimator mismatch,
regional spread and corrected-residual failures. A single discrepant region
with a sound full-range measurement and two consistent remaining regions is
labelled a **localized warning candidate**. This is a review aid, not automatic
wavelength acceptance. Historical `full-sky-v1` records retain their strict gates;
new `full-sky-v2` acceptance is described below. Background and telluric gates
remain unchanged; diagnostic alternatives alone do not certify a better solution.

SN2026abgb motivated this workflow. Its saved shifts reproduce exactly. The red
estimate changes from -0.061 to -0.613 pixel when the initial observed-sky clip
alone is disabled; changing peak width or trimming edges does not resolve it.
The same change affects other regions, so it is not a global clipping fix.
The delivered provisional flux spectrum remains unchanged.

## Localized warning acceptance (full-sky-v2)

New full-spectrum replays retain every v1 per-region coverage/peak-quality gate.
One regional PypeIt estimate may disagree only if the full-range and the other
two regions are consistent within 3 Å, all four normalized correlations agree
within 3 Å, and after the full-range correction all normalized residuals plus
full-range/two retained PypeIt residuals are within 1.5 Å. The same excluded
region is used before and after correction. Multiple discrepancies, weak peaks,
missing dispersion or failed corrected residuals remain failures. No clipping
algorithm is changed. These are cross-estimator checks on the same data, not
independent observations or an absolute wavelength accuracy certification.
The saved result carries a localized warning; v1 records retain v1 semantics.

## Native coverage and red exposures (full-sky-v3)

The covered check uses the intersection of the native spectrum with 5200–9000 Å
(vacuum). Optical spectra retain the 6000/6800 Å internal boundaries. When those
boundaries are not both covered, three equal-width regions partition the actual
overlap. The same saved internal boundaries apply before and after the scalar
air-wavelength correction. Empty blue intervals cannot count as red diagnostics.
Sample coverage, correlation quality, regional agreement and corrected-residual
thresholds remain unchanged. The isolated 5577/6300/6363 Å diagnostic is recorded
as `not_covered` when these lines lie outside the spectrum, without claiming an
independent line validation or a measured disagreement.

### Nightly Gr16 review counts

The default full-spectrum path checks the masked 2D sky before extraction.
The covered fit must pass before and after the shift. The separate 6500–8500 Å
estimate and both disjoint estimates (6500–7450 and 7650–8500 Å in air) must
each agree with that shift within 3 Å. The two disjoint estimates must agree
with one another within 3 Å as well. If a check fails, keep the arc grid.
The standalone red diagnostic still measures offsets without applying them.

If a disjoint band cannot supply its own resolution, retry that band with
the matched native arc FWHM and record the original failure. A weak peak or
a discrepant offset cannot trigger this retry.

Apply the passing shift once. Before exporting provisional Gr16/OG530 flux,
check **both the target and the same-night standard** as follows.

- Reserve 9100–9750 Å in air, beyond the 9000 Å vacuum limit of the fit.
  On the shifted grid, measure each spatial side separately after masking
  the source and bad pixels. Require at least 20 surviving columns per
  sample and at least 90% coverage.
- Use the matched arc width and the full-sky peak quality thresholds.
  Require a residual within ±1.5 Å on each side. Never apply this residual.
- Keep counts when either side fails, the standard lacks a passing check,
  or there is no supported response. The standalone `reduce-red` command
  still produces diagnostic counts only.

These checks use other sky features in the same exposure. They cannot
measure object centering in the slit, red fringing, slit losses or absolute
flux accuracy. [O₂ trials](../guides/pipeline-diagnostics.md#nightly-wavelength-review)
remain separate from the primary spectrum.
