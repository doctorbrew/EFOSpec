# Wavelength calibration recovery and arc plots

**Implemented:** new native calibration builds save arc-identification diagnostics;
failed matching can retry once using the existing physical-line consensus fitter.
The opt-in IRAF adapter also recovers the demonstrated reference-offset failure.
Neither path treats a completed fit as independent scientific approval.

## Native EFOSpec reductions

The normal raw-calibration workflow and `efospec calibrate-native` now write
`wavelength-diagnostics/` inside each new calibration directory:

- `identification.json`: attempted methods, rejection reasons, selected fit,
  wavelength convention and unchanged acceptance thresholds.
- `spectrum.npz`: the extracted arc, and template spectrum/coordinates if supplied.
- `arc-identification.pdf` and `arc-identification.jpg` (300 dpi): measured peaks,
  assigned vacuum wavelengths and fitted-line residuals. Failures retain the
  spectrum and an explicit no-solution panel. These residuals are not independent
  sky-line validation.

For Gr13, failure of the original restricted-atlas method triggers one attempt
with the full physical-line consensus. Gr11/Gr16 already use that consensus.
An explicitly supplied, hash-verified native template uses PypeIt's existing
cross-correlation/reidentification first, then fresh consensus if matching fails.
A raw-only reduction never searches archived IRAF templates. Invalid template
provenance, competing identifications and unexpected runtime errors stop rather
than being hidden by a retry.

Every candidate must still pass the shared physical range, monotonicity,
dispersion, line coverage and held-out residual checks. No fit order, line-count
threshold or residual tolerance is relaxed. Missing plotting dependencies cause
a diagnostic failure on otherwise successful fits; failed fits keep their original
error and record any plot error separately. Use the dedicated EFOSpec environment
with SciencePlots, pypalettes and LaTeX.

### Gr18/Free

- Native Gr18/Free processing is enabled for the inspected 2×2, slit1.0 mode.
  GG495 and slit1.5 remain disabled pending separate validation.
- The instrument prior is 4700–6770 Å with 2 Å per binned pixel, from the
  [ESO grism table](https://www.eso.org/sci/facilities/lasilla/instruments/efosc/inst/Efosc2Grisms.html).
  Gr18 uses PypeIt's identified NIST HeI/ArI lines, including weak resolved ArI
  lines absent from the broad-grism ESO subset. Unknown lines are excluded.
- The measured FWHM is retained for resolution; the detection envelope rounds
  up to a whole pixel to avoid losing weak peaks with narrow detection windows.
  Both widths are recorded. The existing 10-line minimum, two lines per detector
  third, 70% span, 0.25-pixel RMS and held-out gates remain unchanged.
- Raw bias, flat and arc associations remain mandatory. No halogen-flat skip,
  archived IRAF solution or borrowed flux response is introduced. Wavelength
  support ends at the accepted reference-line bracket. Failed science-sky
  validation retains explicitly unvalidated arc-only review counts.
- Reprocess one target in a **new** dated output directory, for example:

  ```sh
  python -m efospec reduce-daily data/2026-12-03 --night 2026-12-03 \
    --target SN2026ahvu --output runs/2026-12-03/efospec/gr18-review-NEW_REVISION
  ```

  Flux delivery still requires a successful same-night standard in the identical
  setup; a Gr18/GG495 standard cannot calibrate Gr18/Free science.

## Reproduced IRAF/PESSTO failure

From the repository root, using the existing scientific environments:

```sh
/Users/avinash/Softwares/miniconda3/envs/pessto/bin/python \
  scripts/reduce_iraf_recovery.py 2026-10-29 \
  --plot-python /Users/avinash/Softwares/miniconda3/envs/efospec/bin/python
```

This selects raw spectrum/bias frames from `data/2026-10-29/`, copies them into a
fresh `runs/2026-10-29/pyraf/arc-recovery-TIMESTAMP/`, and runs the preserved
repository engine through a process-local adapter. `--source DIRECTORY` selects
another raw directory; `--inputs LIST` selects raw basenames within it. Each
invocation processes exactly one observing date. The ordinary installed
`PESSTOEFOSC2dSPEC` command remains unchanged. This batch entry point does not
provide interactive IRAF cursor editing or perform 1D extraction/flux calibration.

For **Gr11/Free/slit1.5** and **Gr16/OG530/slit1.5**:

1. Save the default identification. If it lacks line support, retry reference
   matching with `shift=INDEF, search=INDEF` (peak cross-correlation).
2. Reset `shift=0, search=0, trace=no` for propagation along the slit.
3. Require at least `order + 2` positive-weight IDs spanning 70% of the spectral
   pixels in every spatial identification before `fitcoords`. IRAF's appended
   replacement records are read using the latest record for each section.
4. Check the transformed arc's grism/filter range and dispersion, accounting for
   trimmed rows, before resolution measurement. Reject non-finite/non-positive
   resolution before it can reach `SPEC_RES`.

Other setups retain default reference matching and receive grid/resolution
checks. Automatic reference alignment has only been exercised on the above two
setups, on 29 October. A failure outside this scope remains a failure requiring
inspection; these checks do not certify every possible bad identification.

Each arc has a `wavelength-diagnostics/arc_.../` packet with before/after line IDs,
IRAF output and **air-wavelength** labels. The runner also saves `recovery.json`,
`reduction.log`, source snapshots and raw/baseline/product checksums. Earlier runs,
raw frames, `trunk/`, the installed PESSTO checkout and the approved nightly report
are preserved. Failed attempts also keep their diagnostic packets.

## Interpreting a result

- A completed 2D reduction establishes that the computational failure is resolved.
- Inspect line identities and wavelength coverage, then use independent arc/sky
  checks before accepting science. Never accept a visually wrong identification
  merely to continue or replace invalid `SPEC_RES` with a dummy number.
- For a persistent failure, retain the packet, full log, raw filename, grism,
  filter and slit. The original screenshots alone do not identify those inputs.
- The [dated investigation](../history/legacy-arc-identification-2026-12-02.md)
  records the actual reproduction and remaining wavelength-validation limits.

## Backup flux calibration with an off-night standard

**Implemented, explicit opt-in:** `python -m efospec.backup_flux`. The normal daily
route retains its same-night rule. The backup requires an explicitly selected
standard with identical grism, filter, slit, binning and readout. It applies the
response to hash-verified saved science counts without re-extraction or changing
the science wavelength correction. Science sky and two-sided background checks
must have passed. Response support limits remain masked; no extrapolation.

1. `standard INPUT_DIR --night STANDARD_NIGHT --raw STANDARD_FITS --output NEW_DIR`
   builds a raw-standard response on the standard's own night. If its associated
   calibrations are from another observing night, name the arc with `--arc FITS`
   and each flat with repeated `--flat FITS`. At least three distinct compatible
   flats in one observing group are required; all selections retain dates/hashes.
2. `apply SCIENCE_RUN --night SCIENCE_NIGHT --standard-run STANDARD_RUN --raw SCIENCE_FITS --output NEW_DIR`
   writes a new backup revision. Use `runs/DATE/efospec/` for each output, or the
   science revision's `QC/` when selecting it for the nightly report.
3. Retain the **Provisional flux calibration - off-night standard** label on the
   FITS, ASCII, plot and source card. FITS keywords include `FLXPOL=OFFNIGHT`,
   `STDNIGHT`, `STDNAME`, `STDGAP`, `STDWVAL`, `FLXVALID=False`; `WAVEVAL` retains
   the science result. The label includes standard date, setup and time separation.

A standard with a failed independent sky check keeps its unshifted arc wavelengths
under the existing standard policy. Its response is explicitly labelled with that
additional uncertainty; a failed standard shift is never applied to the science.
The response fit's training closure does not establish accuracy on another night.
Slit losses, transparency changes and response-transfer uncertainties remain
outside the statistical error array. Absolute flux remains unvalidated pending
independent photometric/standard comparisons.

**2026-12-03 trial:** SN2026ahvu used L745a from observing night 2026-11-25,
Gr18/Free/slit1.0, with its explicitly selected November 26 daylight arc and flats.
The backup retains the science sky correction and flags the standard's failed sky
check. The standard response and every failed attempt remain separate revisions.
