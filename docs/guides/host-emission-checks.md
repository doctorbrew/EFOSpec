# Host emission checks

For an explicitly selected main/nearby spatial comparison using the unchanged
saved PypeIt sky, use [`efospec nearby-light`](nearby-light.md). That optional
diagnostic stays in a separate folder and is never part of the automatic nightly stage.

The nightly host stage now supports two redshift routes: the existing blind
three-group search and a provisional Hα+[N II] alternative when that search
finds no reliable system. The alternative requires localized line emission
8–20 pixels from the saved trace, supported two-sided geometry, and unmasked
coverage of all three line cores. It fits common redshift/width with integrated
[N II] 6584/6548 fixed to 3. Hα and [N II] 6584 require S/N ≥5, Δχ² ≥30 versus
an optimized Hα-only model, reduced χ² ≤3, and no fit-bound parameters.
Multiple passing Hα hypotheses remain ambiguous. Catalogue redshifts never
enter the fit. Astropy refreshes expired Earth-orientation predictions for the
heliocentric conversion without disabling freshness checks.

These are **provisional complex redshifts**, not confirmed host assignments.
Formal errors condition on the line identity and fixed ratio; calibration,
background and model systematics remain excluded. Other line identifications
are not exhaustively ruled out. Broad-component and false-positive validation
remain pending.

A separate conditional Hα/[N II] comparison extracts matched eight-pixel
boxcars at the trace and nearby line peak. Bounded two-sided PypeIt sky bands
exclude both apertures: prefer 30 pixels per side, minimum 15, with 25-pixel
guards. Approximate shared row-wise sky covariance enters 150 noise trials;
±2-pixel aperture shifts test sensitivity. Full B-spline covariance, seeing and
instrumental systematics remain uncalibrated. No deblending or broad-component
detection is inferred from a fitted width difference alone.

Each source's nightly redshift evidence retains the wide spectrum/2D plot and
adds the three-panel comparison: 2D aperture overlay, spatial profile and paired
spectra. Blue denotes transient position plus local host; red denotes the nearby
region. Dotted markers show expected [N II] 6548, Hα and [N II] 6584 positions
at the conditional redshift. Saved JSON, arrays and PDF figures are downloadable.
No extraction or fitting occurs during report regeneration. The newest attempt
per exposure takes precedence, including failures; changed inputs are not shown.

The wide host-search overview is an independent count extraction within ±20
spatial pixels, using a row-wise spatial-median sky estimate and vacuum
wavelengths. It is not the delivered, flux-calibrated extraction shown in the
main Spectrum card, which uses the saved PypeIt sky and air wavelengths. The
wide aperture and different background can retain stronger sky residuals.
New host searches reject incomplete apertures rather than treating partial
sums as complete spectra. Archived searches remain unchanged; the report
flags their incomplete-aperture samples, which can create artificial dips.

Full-spectrum views use P1–P99 flux/count limits with 8% padding; uncertainty
sets the fallback range for constant spectra. All samples remain in the plot
and downloads, but extremes may lie outside the displayed limits. Narrow
line-profile panels retain their own limits, and IRAF comparison plots include
the full comparison range. This is display scaling, not sky-residual removal.
Hash-bound `spectrum` and `redshift` entries in
`QC/report-display-current.json` can select presentation revisions without
changing products, original plots or measured redshifts.

Recheck one saved exposure, then regenerate its named night:

```sh
python scripts/check_host_comparison.py 2026-12-03 --record /absolute/same-night/QC/exposure/redshift.json
python scripts/refine_host_redshift.py 2026-12-03 --record /absolute/same-night/QC/exposure/redshift.json
python scripts/build_epoch_fieldnotes.py 2026-12-03
```

The first two entry points save terminal transcripts. Comparisons go into new
`runs/DATE/efospec/diagnostics/host-comparison-UTC/` directories; redshift refinements
use `QC/redshift-refinements/UTC/`. Input and artifact hashes bind the evidence to
the unchanged spectrum. A newer reduction/redshift parent invalidates an older
refinement. Raw data and accepted spectra are never overwritten.

AT2026alet on 2026-12-03 passes the constrained route: topocentric z=0.0278747,
heliocentric z=0.0278308, formal σz≈0.0000579 and Δχ²=63.3 versus Hα alone.
The paired extraction does not establish a significant width excess at the
transient position.

## Near-trace diagnostic reviews

Saved follow-up line reviews can appear below the original automatic evidence,
including when the automatic group-count or spatial gate fails. The dated
`QC/near-trace-lines-current.json` pointer selects immutable measurement records;
the renderer verifies their night, exposure, parent evidence, spectra, arrays
and figure hashes before displaying them. A changed parent or product withholds
the review. Report regeneration never performs the fits.

These cards show local line profiles, continuum-subtracted 2D cut-outs, spatial
profiles, observed vacuum wavelengths and explicitly diagnostic redshifts.
They do not change automatic acceptance, adopted metadata or classification
inputs. Coincident Balmer emission is not automatically host emission, and
observed widths are not intrinsic widths. The [5 December review](../history/host-lines-2026-12-05.md)
records the three-source analysis and its local reproducibility scripts. Those
dated scripts and data remain under ignored `runs/`; this report feature does
not automatically run a new near-trace line search.

`efospec.near_trace_plots.plot_review` renders saved fits with paired 1D/2D
wavelength panels and separate spatial profiles. Presentation revisions use
the `near_trace` entries in `QC/report-display-current.json`, bound to the
measurement-record hash. The upper wavelength labels are hidden; the lower
panel supplies the shared wavelength axis.
