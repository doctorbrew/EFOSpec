# EFOSpec / 29 October 2026 / Legacy arc-identification failure

Investigation date: 2 December 2026. Updated status: **reference alignment
recovers all 18 science/standard exposures through the legacy 2D stage in an
isolated trial**. The unchanged installed package and repository baseline both
reproduce the screenshot error. The colleague's exact exposure remains
unconfirmed. The recovery is not installed into either preserved engine, and
the resulting products are not approved for scientific release.

## Tested recovery

Use IRAF's automatic reference-shift search before transferring archived IDs
to the current Gr11/Free/slit1.5 arc. The tested first `reidentify` call adds
`shift='INDEF', search='INDEF'`; all other centring parameters remain unchanged.
Keep the original `section='column 10'`. In the subsequent spatial pass, reset
`shift=0., search=0., trace='no'` explicitly, so the reference-to-current shift
is not reused while stepping across the current arc.

- At column 10, alignment recovers **9/9 lines**, initial RMS **0.303 Å**,
  with all nine retained at **85 spatial sections**. IRAF reports an approximate
  −8.46-pixel / −35.2-Å reference-to-current displacement. This is an arc
  alignment, not a prescribed science-spectrum wavelength correction.
- Gr11's recovered transformed grid starts at **3354.958 Å**, with
  **4.08349 Å/pixel**, replacing the pathological negative-wavelength grid.
- Fixing Gr11 exposes a later Gr16/OG530/slit1.5 failure: the unaligned pass
  retains only one ID and fails in resolution estimation. The same alignment
  mechanism recovers **10/10 IDs at all 85 sections**, initial RMS **0.198 Å**.
- The final full trial enables reference alignment only for these two affected
  setups. It also checks each of their identification records before
  `fitcoords`: at least two more usable lines than the requested polynomial
  term count, spanning at least 70% of the dispersion pixels. These are bounded
  safeguards for this experiment, not universal scientific acceptance criteria.
  A non-finite/non-positive resolution stops processing explicitly.
- The first Gr11-only trial is retained as `recovery/`; the successful combined
  trial is **`recovery-v2/`**. Do not select the earlier failed trial as final.

The final trial returns **exit 0**, with **18/18** wavelength-transformed
science/standard images, finite arrays and finite positive `SPEC_RES` values.
Neither the three-point warnings nor a traceback appears. All **104 original
input hashes** were reverified unchanged. This is a full 2D-stage execution
check; extraction and flux-calibrated delivery were not performed here.

The recovery runner (local evidence `runs/2026-10-29/pyraf/full2d-reproduction-20261202T003251Z/recovery_runner_v2.py`)
loads this repository's preserved source and applies the changes only inside
its process. It expects `inputs.list` in a **fresh directory of raw copies**,
uses the `pessto` environment, and retains display-only adaptations from the
baseline trial. The tested modifications are recorded in
recovery.diff (local evidence `runs/2026-10-29/pyraf/full2d-reproduction-20261202T003251Z/recovery-v2/recovery.diff`).
Do not invoke it in an accepted-product directory: legacy reduction overwrites
working products. For colleague-side installation, apply the equivalent
first-pass alignment and spatial-pass reset in a separate package copy;
do not simply pre-run `reidentify` and assume the pipeline will preserve that
database when it subsequently starts its own identification.

Evidence: successful full log (local evidence `runs/2026-10-29/pyraf/full2d-reproduction-20261202T003251Z/recovery-v2/reduction.log`),
run verification (local evidence `runs/2026-10-29/pyraf/full2d-reproduction-20261202T003251Z/recovery-v2/verification.json`),
product checks (local evidence `runs/2026-10-29/pyraf/full2d-reproduction-20261202T003251Z/recovery-v2/product-check.json`),
Gr11 shift experiment (local evidence `runs/2026-10-29/pyraf/full2d-reproduction-20261202T003251Z/shift-probe-column10/results.json`),
Gr16 shift experiment (local evidence `runs/2026-10-29/pyraf/full2d-reproduction-20261202T003251Z/shift-probe-gr16/results.json`).
The identification figure (local evidence `runs/2026-10-29/pyraf/full2d-reproduction-20261202T003251Z/Gr11_arc_identification_recovery.pdf`)
shows the same preprocessed lamp spectrum with the failed and recovered IDs.

### Remaining wavelength-accuracy limits

Three Gr11 arc lines absent from the fitted nine-line reference were measured
at three spatial positions. Gaussian-plus-linear-continuum checks within ±30 Å
give offsets approximately −0.66 to +0.16 Å at 4713/4922 Å, but **+2.06 to
+2.26 Å at 7065 Å**. These hold-out checks show why a 0.303-Å fitted-line RMS
must not be presented as full-range wavelength accuracy.

For the recovered Gr11 AT2026twd and SN2026aadx 2D images, median-slit sky-line
residuals are approximately −1.06 to −0.93 Å at 5577 Å and +0.94 to +1.03 Å
at 6300/6364 Å. The pipeline already uses sky information for its global
shift, so these are **internal residual checks**, not independent flexure
certification. The simple fit is a diagnostic without a full uncertainty model.
See wavelength checks (local evidence `runs/2026-10-29/pyraf/full2d-reproduction-20261202T003251Z/wavelength-checks.json`).
Review line blends, spatial consistency and broader wavelength residuals before
scientific acceptance. No extra empirical correction was applied to hide these
residuals. Manual graphical interaction and the colleague's exact environment
remain untested.

## Full-reduction follow-up

Run root: `runs/2026-10-29/pyraf/full2d-reproduction-20261202T003251Z/`.
This follow-up supersedes the earlier lack of a real-data reproduction in the
arc-only experiment described below.

- Both runs used 104 raw copies: all 18 science/standard exposures and their
  bias/flat/arc inputs. Batch mode accepts the automatic identification, reaching
  the same downstream path as answering yes; manual interactive edits were not
  replayed. Both return exit status 1 after completing 12 transformed 2D products.
- Failure: **vma2, Gr11/Free/slit1.5**, science/standard input
  `EFOSC.2026-10-30T03:22:51.503.fits`, with arc
  `EFOSC.2026-10-30T09:30:41.286.fits`.
- Both reproduce the two three-point warnings, empty-mean warnings and
  `SPEC_RES` NaN header exception. The transformed arc starts at
  **−624104.9375 Å**, with **670.916870117188 Å/pixel**: the wavelength
  calibration has already failed before resolution estimation.
- The saved initial arc section has only four blue IDs (3888.7, 4158.6,
  4471.5, 5015.7 Å). The other 84 sections retain only two IDs (4158.6,
  4471.5 Å). The subsequent 2D `fitcoords` surface is severely underconstrained
  along the dispersion direction and extrapolates far outside that support.
  A 50 Å profile-fitting interval on the resulting coarse grid cannot provide
  the required three pixels. This explains the downstream error in our run.
- The requested identification order is 5, but IRAF reduces the actual number
  of coefficients when fewer features survive. That does not make the broad
  wavelength solution adequately constrained; inspect saved coefficients as
  well as the requested `order` field.
- The installed run includes the previously added WCS-cache flush. It still
  fails. The reproduced error therefore does not require the absence of that
  repair or the colleague's Python 3.7 environment.

Evidence: installed log (local evidence `runs/2026-10-29/pyraf/full2d-reproduction-20261202T003251Z/installed/reduction.log`),
repository-baseline log (local evidence `runs/2026-10-29/pyraf/full2d-reproduction-20261202T003251Z/repo-baseline/reduction.log`),
verified summary (local evidence `runs/2026-10-29/pyraf/full2d-reproduction-20261202T003251Z/summary.json`),
baseline runner (local evidence `runs/2026-10-29/pyraf/full2d-reproduction-20261202T003251Z/repo_baseline_runner.py`).
The baseline runner imports this checkout's `trunk/src/ntt`, disables DS9
display and discards bplot graphics bytes; it does not change scientific
calculations or header handling. Both runs use local Python 3.11 / IRAF 2.18.
All 104 original raw hashes were reverified after both runs. The 12 completed
products are execution evidence, not wavelength/flux-validated deliveries;
the failed standard and five later exposures did not complete this invocation.

A bounded section experiment (local evidence `runs/2026-10-29/pyraf/full2d-reproduction-20261202T003251Z/section-probe/results.json`)
replayed the *preprocessed* failed arc in a fresh IRAF session. Starting at
column 420 retained six initial IDs, compared with four at column 10, but its
initial RMS remained about 4.62 Å. The fresh column-10 replay also propagated
more features than the full run and did not reproduce its extreme grid.
Thus changing the starting column is **not a verified fix**; preprocessing and
IRAF task/session state still need controlled separation to explain the line
loss completely. A reviewed, well-distributed identification must precede
any acceptance of a replacement wavelength solution.

## Screenshot evidence

Both supplied screenshots show the same failure after accepting the identification:

- `PESSTOEFOSC2dSPEC`, installed `ntt==3.0.1`, Python 3.7 on the colleague's Mac.
- Two `At least 3 points are required` messages, then NumPy's empty-mean warnings.
- `efoscspec2Ddef.py:846` attempts to write `SPEC_RES` through `util.updateheader`.
- Astropy rejects it: `Floating point nan values are not allowed in FITS headers.`
- The terminal directory is `2026-10-29`. Neither image contains the target,
  selected arc, grism, identification graph, or earlier reidentification log.

## Confirmed failure mechanism

The checked-in [caller](../../trunk/src/ntt/efoscspec2Ddef.py) invokes
`spectraresolution2(arcfile)` after tracing, fitting the 2D coordinate surface,
and transforming both object and arc. The [resolution function](../../trunk/src/ntt/util.py)
builds `new3.fits`, reads line wavelengths from `database/id<arc>`, and sends
paired cursor positions at each wavelength ±25 Å to IRAF `bplot`/`splot`.
It computes resolving power from the mean fitted line width without checking
that any widths were returned. `np.mean([])` is NaN, and `bool(np.nan)` is true,
so the caller's `if specred:` does not protect the FITS write.

The exact three-point message occurs in IRAF's Gaussian profile fitter:
[`gfit.x`](https://raw.githubusercontent.com/iraf-community/iraf/main/noao/onedspec/splot/gfit.x).
It counts **pixels inside one profile-fitting interval**, not identified arc
lines. Its coordinate conversion clips out-of-range intervals to the spectrum
edge. Therefore this message alone is not evidence that fewer than three arc
lines were marked.

The controlled probe (local evidence `runs/development/legacy-spec-res-20261202/probe_stdout_only.py`)
uses real IRAF `bplot`, two synthetic emission lines, identical cursor windows,
and the legacy stdout-width parsing. With a valid wavelength header, both
widths are measured. With that header absent, it produces exactly two
three-point messages, no widths, the empty-mean warnings and the same Astropy
exception. See result (local evidence `runs/development/legacy-spec-res-20261202/stdout-only/result.json`)
and log (local evidence `runs/development/legacy-spec-res-20261202/probe-stdout-only.log`).
Graphics bytes were discarded; no diagnostic figure was exported.

This establishes a reproducible failure mechanism, **not** that the colleague's
header was absent. Bad/stale wavelength coordinates, an erroneous dispersion
solution, or fitting intervals clipped to the edge remain alternatives to test.
Simply accepting the identification does not validate any of these quantities.

## Same-night diagnostic

Fresh IRAF arc-only diagnostics used four raw frames in `data/2026-10-29/`
and the setup-matched archived references. Inputs were trimmed to the legacy
sections, without bias subtraction or flat division. These are calibration
debugging copies, not complete reductions. The morning UTC date is 30 October;
the observing night remains 29 October.

- Gr11/Free/slit1.5: `EFOSC.2026-10-30T09:30:41.286.fits`.
  Initial reidentification retained 5/9 lines with a five-term Legendre fit.
  The almost-zero in-sample RMS is not an accuracy test: there are no residual
  degrees of freedom in that initial fit.
- Gr13/Free/slit1.0: `EFOSC.2026-10-30T09:37:05.083.fits`.
  Initial reidentification retained 10/14 lines.
- Gr13/Free/slit1.5: `EFOSC.2026-10-30T09:41:22.381.fits`.
  Initial reidentification retained 15/15 lines.
- Gr16/OG530/slit1.5: `EFOSC.2026-10-30T09:34:56.804.fits`.
  Initial reidentification retained 6/10 lines with approximately 5 Å RMS,
  warranting identification review.

All four subsequently ran through spatial reidentification, `fitcoords`,
`transform` and the baseline `spectraresolution2` function and returned finite
resolving powers. Thus the original crash was **not reproduced on these real
arcs**. Execution and finite resolution do not approve their wavelength solutions.
Runtime: local Python 3.11 / IRAF 2.18, not the colleague's Python 3.7 installation.
The baseline function was executed from its source with graphics output discarded;
its imported `ntt` helpers came from the local legacy environment, including its
previous WCS-cache repair. This is not a byte-identical environment replay.

Evidence: initial results (local evidence `runs/2026-10-29/pyraf/arc-identification-diagnostic-20261202/result.json`),
tracing results (local evidence `runs/2026-10-29/pyraf/arc-identification-diagnostic-20261202/trace-result.json`),
probe source (local evidence `runs/2026-10-29/pyraf/arc-identification-diagnostic-20261202/probe.py`),
tracing source (local evidence `runs/2026-10-29/pyraf/arc-identification-diagnostic-20261202/trace_probe.py`).
Input SHA-256 values are recorded. Original raw files and archived references
were unchanged. All new IRAF work is under `runs/2026-10-29/pyraf/`.

An additional source defect uses `NAXIS2/2` as a spatial-column index in
`spectraresolution2`. It should derive spatial bounds from `data.shape[1]`.
For all four tested transformed frames this selects existing columns, so it
does not explain an empty spatial slice here. It remains a separate robustness
problem. The function also assumes ascending wavelengths and `CRPIX2=1`;
the tested frames have positive dispersion and `CRPIX2=1`.

## Correct chart and interactive recovery

Use the **EFOSC2 He–Ar atlas matching the grism**, not a sky spectrum or another
instrument's lamp chart. The authoritative
[EFOSC2 manual v4.0](https://www.eso.org/sci/facilities/lasilla/instruments/efosc/doc/manual/EFOSC2manual_v4.0.pdf)
contains Appendix G and its recommended line list:

- Gr11: Figure 42, printed page 127, **PDF page 137**.
- Gr13: Figure 43, printed page 128, **PDF page 138**.
- Gr16: ESO's [lamp-identification page](https://www.eso.org/sci/facilities/lasilla/instruments/efosc/inst/Perf_HeAr.html)
  links the Gr12 reference for Gr16. Confirm the actual setup before choosing it.
- Match the filter and wavelength coverage too: GG495/OG530 exposures do not
  show the same blue spectrum as an unfiltered reference.

The pipeline uses `trunk/src/ntt/standard/ident/Lines_HgCdHeNeAr600.dat`.
That broad list includes other lamp species; its presence does not mean every
listed transition is present in an EFOSC2 He–Ar exposure. Keep the pipeline's
air-wavelength/Å convention consistent. Avoid saturated and unresolved blended
features as primary anchors; the ESO atlas discusses saturation and blends.

1. Preserve the failed directory and its `database/`. Work on raw copies in a
   new revision, with the correct grism, filter, slit and binning. For this
   checkout, `python scripts/prepare_iraf.py 2026-10-29` creates a fresh work
   directory and prints where to enter it. It does not start reduction.
2. In that directory and the legacy environment, capture the complete run:
   `PESSTOEFOSC2dSPEC -i -v 2>&1 | tee reduction.log`.
   Check the reported current arc and reference names before editing IDs.
3. If the IDs are wrong, do not accept them. In IRAF's identification plot,
   `d` deletes one feature, `m` marks a feature and requests its wavelength,
   `f` fits, and `l` finds additional line-list matches after an initial solution.
   Use several secure, well-separated anchors over the available wavelength
   range. Fit with more reliable lines than free coefficients.
4. If the entire initial solution is wrong, `i` resets both features and the
   coordinate fit. `a` followed by `d` deletes all features **but retains the
   old fit**, so it is not equivalent. Reset only in the new working copy.
   Review fit residuals, wavelength coverage and missed peaks, then save the
   database on exit. See the [IRAF identify documentation](https://iraf.readthedocs.io/en/latest/tasks/noao/onedspec/identify.html).
5. Propagate reviewed IDs across the slit and inspect the transformed arc.
   Check science sky lines across wavelength after reduction; a low fitted-arc
   RMS is insufficient to certify science wavelengths or flexure.

## Software repair and remaining evidence

The immediate defensive fix belongs around the resolution estimate, not in
Astropy or the generic FITS-header writer. If the fitted-width list is empty,
stop with a clear error while retaining `new3.fits`, `_cursor`, the arc database
and raw `bplot` output. Validate finite positive widths and a finite positive
resolving power before attempting `SPEC_RES`. Do not replace NaN with zero,
invent a resolving power, or interpret omission of the keyword as calibration
success. This change alone would improve failure handling, not repair wrong IDs.

For the actual repair, compare the transformed arc's `CRVAL2`, `CRPIX2`,
`CD2_2`, dimensions and coverage with the temporary 1D spectrum's coordinates
as **IRAF reads them**, not only as Astropy reads them. Check that the selected
line windows contain enough samples. Reused IRAF image-header caches are a
documented local failure mode, but are not established as this incident's cause;
a fresh process/`flprcache` is a diagnostic, not validation of the arc solution.

The smallest useful evidence package from the colleague is the full terminal
log from the last `REIDENTIFY` summary onward, its named raw/processed arc,
transformed arc if retained, corresponding `database/id*` and `database/fc*`,
and the identification-plot screenshot. `new3.fits` and `_cursor` are useful if
present, but this legacy function deletes them before returning the NaN.
No installed package, preserved `trunk/`, raw data, accepted product, or nightly
report was changed by this investigation.

## Pipeline integration follow-up

The supported [wavelength-recovery workflow](../guides/wavelength-recovery.md)
now replaces the experimental runtime source-rewriting runner. The preserved
`trunk/` engine and installed PESSTO checkout remain unchanged.

- Final adapter run: recovery manifest (local evidence `runs/2026-10-29/pyraf/arc-recovery-20261202T010044.541374Z/recovery.json`).
  All 18 transformed products completed from 104 raw copies; finite positive
  `SPEC_RES`, finite data, exit 0. No changed raw inputs, baseline source or adapter
  source; no plot failures. Eighteen PDF/JPG arc-diagnostic pairs were written.
- Four Gr11/slit1.5 exposures recovered 4 → 9 IDs; two Gr16/slit1.5 exposures
  recovered 1 → 10 IDs. Both recovered setups retained sufficient line support in
  all 85 spatial sections. Default attempts remain in the diagnostic packets.
- Real native rebuild of vma2 `EFOSC.2026-10-30T03:22:51.503.fits`:
  calibration record (local evidence `runs/2026-10-29/efospec/native-arc-recovery-20261202T005900Z/calibration.json`),
  17 IDs, fitted RMS 0.10975 pixel. New native plots use vacuum wavelengths.
  This is a successful native build, not evidence that native PypeIt previously
  suffered the IRAF failure.
- Regression checks cover failed support, deleted IDs, IRAF appended-record
  semantics, trimmed/filter-dependent grids, fresh identification fallback,
  ambiguity rejection and an 8.5-pixel shifted native template. Existing native
  master-building and end-to-end reduction tests pass as well.
- Integration trials caught and corrected guards that initially assumed an
  untrimmed detector and first-record IRAF database semantics. Those unsuccessful
  runs remain in separate revisions for provenance.

These runs verify execution and diagnostics, not science release. The earlier
independent-line/sky limitations above still apply; no empirical wavelength
adjustment or dummy resolution was introduced. Accepted nightly spectra and the
nightly HTML were not replaced by this integration exercise.
