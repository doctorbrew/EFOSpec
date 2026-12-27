# Host emission checks

## Off-trace emission review

The default nightly host search checks both sides of the fitted trace on
Gr11 and Gr13, even when the centred search already has a candidate.
No extra flag is needed. Gr16 remains visual review only. The ten strips have
radius 3 pixels and signed centres at ±6, ±12, ±18, ±24 and ±30 pixels in
the direction of increasing trimmed spatial coordinate. Each follows the
wavelength-dependent trace and reuses the saved rectification, complete-pixel
mask and common sky variance. The downloadable review JSON includes peaks,
atmospheric overlap, strip coverage and tentative fits under `offset_review`.
The nightly table flags tentative off-trace emission when there is no primary
estimate. **Deeper host-line review** lists every qualifying strip and plots
one example, prioritising the most groups and then the highest minimum
spatial S/N. The dotted line marks that strip and the dashed line the trace.
Earlier reports without these records remain readable.

- Each strip retains up to ten peaks with local template S/N ≥4 and prominence
  ≥3. Up to twelve distinct seeds require peaks in two different groups in
  the same strip. Atmospheric overlaps cannot seed or support a pair.
- The existing group detection gates apply, with reduced χ² ≤3, local
  component S/N ≥5 for Hα and [O III] 5007 when used, and spatial S/N ≥3.
  Peak positions must span at most five pixels. Every pair of redshifts must
  agree to within 0.35 search FWHM at the longer anchor wavelength.
- The displayed topocentric z is the median of the qualifying group fits.
  Adjacent strips may sample the same gas. Selection across peaks, strips
  and identities makes local S/N unsuitable as a global detection significance.
  No host, transient identity or adopted redshift changes. Missing pairs do
  not rule out emission, especially in the atmospheric bands.

### Display a reviewed slit measurement

The report reads an optional `QC/slit-review-selection.json` inside the
selected nightly revision. Each raw exposure points to its checked off-trace
evidence, source-specific figures and a tentative topocentric estimate.
An explicitly selected saved extraction replaces the parent in the log,
collage, downloads and subsequent host searches for that exposure only.
The original reduction and timestamped reports remain available. A changed
parent or bound file requires renewed review. A fresh measurement on the
selected extraction supersedes the earlier tentative estimate in the log.
These selections do not confirm a host or set the Spectypus fit redshift.

## Automatic narrow-line spatial origin check

The nightly host stage now runs `efospec.host_origin` on each saved science
exposure. It compares native spatial line profiles with the wavelength-local
continuum, before and after the saved PypeIt sky subtraction. It reuses
`host_spatial.line_profile`, retains masks and wavelength tilt, and propagates
the linear-continuum coefficient covariance. No reduction or sky refit occurs.

- An unambiguous spectral candidate supplies the line identities and measured
  observed widths. Unsupported setups and missing/ambiguous systems receive an
  explicit `not_measured` record, never a no-host conclusion.
- Four line/continuum window choices run with each background. Every column
  within ±20 pixels needs complete line coverage and at least four continuum
  samples on each side. Missing support stays unavailable. Peak contrast is
  measured against outer columns at 25–30 pixels on both sides; a spatially
  uniform sky line cannot count as localized emission.
- Two independent groups with peak contrast S/N ≥5 and stable locations are
  required for a spatial summary. Within two native pixels is labelled
  `trace_coincident`; consistent offset peaks give `offset_emission`. Mixed or
  window/background-sensitive results remain explicit. These are sampling
  heuristics, not calibrated astrometry or false-positive probabilities.
- **Physical origin always remains unconfirmed.** Coincidence cannot separate
  SN emission from unresolved host emission at the same position. An offset
  does not establish a registered host identity. Scaled continuum is not a
  measured PSF, and observed widths do not establish intrinsic broadening.
- JSON, window/mask/profile NPZ packets and PDF/300-dpi JPG figures are saved
  under each exposure's `host-origin/`. The report reads verified saved evidence;
  it never reruns the check or changes accepted spectra/redshifts.

Recheck one earlier exposure without repeating reduction:

```sh
python scripts/check_host_origin.py 2026-12-08 \
  --record /absolute/same-night/QC/exposure/redshift.json --update-report
```

This creates an immutable `nightly/REVISION/QC/host-origin-reviews/UTC/` analysis.
Without `--update-report`, it only saves evidence. With it, the exact parent
record and input hashes bind the new check to that source's report card; the
same-night HTML is rebuilt with an immutable timestamped copy. A newer failed
check remains visible; a changed parent, redshift or product withholds stale
evidence. The original host-comparison script below still performs its separate
conditional two-aperture comparison when a nearby feature is available.

For an explicitly selected main/nearby spatial comparison using the unchanged
saved PypeIt sky, use [`efospec nearby-light`](nearby-light.md). That optional
diagnostic stays in a separate folder and is never part of the automatic nightly stage.

The nightly host stage now supports two redshift routes: the existing blind
three-group search and a provisional Hα+[N II] alternative when that search
finds no reliable system. The alternative requires localized line emission
within the searched trace aperture and unmasked coverage of all three line
cores. Emission may coincide with the transient trace: no minimum spatial
separation is required for a line-system redshift. It fits common redshift/width with integrated
[N II] 6584/6548 fixed to 3. Hα and [N II] 6584 require S/N ≥5, Δχ² ≥30 versus
an optimized Hα-only model, reduced χ² ≤3, and no fit-bound parameters.
Multiple passing Hα hypotheses remain ambiguous. Catalogue redshifts never
enter the fit. Astropy refreshes expired Earth-orientation predictions for the
heliocentric conversion without disabling freshness checks.

The automatic search first uses the existing ±20-pixel aperture. Only an
unresolved result triggers a fixed ±10-pixel trace-centred count sum, reusing
the same rectified pixels, sky estimate, propagated sky variance and masks.
It does not refit the background or change the delivered extraction. Both
attempts, their statuses and count arrays are saved. The line-significance,
masked-core and spatial-consistency checks remain unchanged. A candidate,
ambiguous solution or spatially rejected system from the wider aperture is
not replaced by trying a narrower aperture. These correlated trials are not
an independently calibrated false-positive test.

These are **provisional complex redshifts**, not confirmed host assignments.
Formal errors condition on the line identity and fixed ratio; calibration,
background and model systematics remain excluded. Other line identifications
are not exhaustively ruled out. Broad-component and false-positive validation
remain pending.

A separate conditional Hα/[N II] comparison extracts matched eight-pixel
boxcars at the trace and nearby line peak. This comparison still requires a
distinct line peak 8–20 pixels from the trace and non-overlapping apertures;
its separation requirement is independent of the redshift search. Bounded two-sided PypeIt sky bands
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
When manual recoveries are added after a completed host search, unchanged
parent manifests retain their saved 2D diagnostics with input and figure hash
checks. Exposures attempted by the new recoveries are excluded until a new
line search covers them; the observing log marks this partial coverage.
The automatic line search currently has resolution settings for Gr11 and Gr13.
Other grisms, including Gr16, retain their input hashes and independent catalogue
lookup but are shown as **Not measured: unsupported setup**. This is not a
non-detection, and no spectral resolution or redshift is assumed.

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

## Automatic deeper host-line review

Every nightly host-analysis run also saves an exploratory review for every
available science spectrum, including unsupported-resolution setups. It never
changes `spectral`, adopted redshifts, classification inputs or delivered spectra.
The normal nightly host stage calls this automatically; the same path can be run
on one saved night without repeating reduction:

```sh
python scripts/measure_host_redshifts.py 2026-12-07 \
  --output runs/2026-12-07/efospec/nightly/REVISION/QC/redshifts-deeper-UNIQUE \
  --update-report
```

Replace `REVISION` with the selected nightly revision and `UNIQUE` with a fresh
suffix. Existing output revisions are never reused. Report regeneration alone
reads the saved evidence and never starts a search.

- A fixed ±10-pixel spectrum seeds at most 12 peaks (local template S/N ≥3,
  prominence ≥2), with complete-aperture checks at ±6, ±10 and ±20 pixels using
  the identical rectified data, sky and propagated variance.
- Supported setups try at most 72 spectral-only identity seeds over
  −0.003 ≤ z ≤1. Two consistent groups with local fit S/N ≥3 and Δχ² ≥9 can
  appear as a **tentative hypothesis** only when at least two groups also have
  spatial S/N ≥3 with peaks within five pixels of one another. Spatially
  inconsistent matches remain in rejected evidence. Masked cores, width-bound fits and
  inconsistent centres are excluded. At most three distinct alternatives are
  retained; full local fits and spatial profiles remain downloadable.
- Weak spatial coherence, poor fits, atmospheric-band proximity and an unsupported
  [O III] 5007 component are explicitly flagged. These exploratory thresholds
  are not calibrated global false-positive probabilities. A coincident Balmer
  pattern alone does not establish a host association.
- Gr16 and other setups without a configured search resolution get count/2D
  figures and a peak inventory with four-pixel display smoothing, **no line fits
  or fitted redshift**. Masked peaks remain visible for inspection but cannot
  seed or corroborate a fitted pair. Instrumental resolution is not invented.
- Each exposure's `host-review/review.json` records its policy, input hashes,
  observed vacuum wavelengths and topocentric hypotheses. Arrays, PDF/300-dpi
  JPG figures and record hashes are checked before inclusion in the main QC
  card. Older records without this optional review remain readable.

The review plots show the independent diagnostic count sum; compare the delivered
flux spectrum in the regular Spectrum card. Continuum subtraction and percentile
2D color limits are display operations. A failed review or missing inputs are not
silently treated as a nondetection. Automatic accepted-candidate cells remain
separate from exploratory hypotheses.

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
dated scripts and data remain under ignored `runs/`. This separate follow-up
workflow is distinct from the fixed-aperture automatic fallback above; rendering
these saved cards does not trigger a new fit.

`efospec.near_trace_plots.plot_review` renders saved fits with paired 1D/2D
wavelength panels and separate spatial profiles. Presentation revisions use
the `near_trace` entries in `QC/report-display-current.json`, bound to the
measurement-record hash. The upper wavelength labels are hidden; the lower
panel supplies the shared wavelength axis.

## Spatial continuum and aperture audit

The optional AT2026aifq follow-up uses unchanged saved native images, sky and
response. It is separate from the automatic nightly search and preserves all
previous products. Its target-specific entry point requires the existing host
analysis adapter:

```sh
python scripts/case_studies/review_at2026aifq_host.py 2026-12-07 --previous /absolute/path/to/AT2026aifq/analysis --mc 1000
python scripts/case_studies/render_at2026aifq_host_review.py /absolute/path/to/new/AT2026aifq/revision
```

Use the dedicated EFOSpec environment. The first command prints a fresh dated
`QC/host-spatial-revision-UTC/AT2026aifq/` path; the second reads that revision.
This adapter currently supports only AT2026aifq on the named observing night.
It requires the locally saved previous `analyze.py`, its fitting backend and
the referenced reduction products; cloning this repository alone does not supply
those science inputs. The reusable `efospec.host_spatial` module is independent
of that target-specific adapter.

- `efospec.host_spatial.line_profile` excludes neighbouring line wings, requires
  usable continuum on both sides of the connected blend, and propagates the
  full linear-continuum coefficient covariance into each spatial sum.
- Native wavelength tilt and saved masks are retained. Incomplete line windows
  are flagged, never summed as zero. The optional skill backend fixture and
  `tests/test_host_spatial.py` check synthetic recovery and uncertainty scaling.
- Matched boxcars reuse `efospec.nearby_light.extract_aperture`, with strict
  science/response wavelength support. Simultaneous line fits, continuum trials,
  profile limits, absorption scenarios and saved background alternatives test
  the interpretation. Alternative apertures are correlated sensitivity cases.
- Acquisition astrometry is audited separately; an unsolved spectral registration
  remains explicit. A selected trace is not a confirmed galaxy nucleus.

See the [7 December spatial review](../history/host-spatial-2026-12-07.md) for
delivered evidence and limitations. The installed skill remains in the user's
agent configuration; no skill definitions are bundled in this repository.
