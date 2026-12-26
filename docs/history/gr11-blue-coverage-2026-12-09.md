# Gr11 blue coverage: SN2026akcg, 7–8 December 2026

Delivered: new Gr11/Free nightly reductions retain the usable detector window
for science and standards. The former arc-bracket crop removed real blue
counts before response fitting. Export now preserves finite response-supported
flux outside the identified arc bracket with explicit calibration flags.

## Diagnosis and evidence

- Both saved science extractions started at detector row 160, although the
  optical extraction window starts at row 4. Their native wavelength solutions
  reach about 3362 Angstrom in vacuum.
- The earliest identified arc line is 3889.75 Angstrom in vacuum. Strict counts
  masking and response endpoints removed additional blue flux. This was an
  extraction/calibration-support cutoff, not a plot-axis limit.
- ESO lists nominal Gr11 coverage as 3380–7520 Angstrom in its
  [grism table](https://www.eso.org/sci/facilities/lasilla/instruments/efosc/inst/Efosc2Grisms.html).
  Actual export endpoints depend on detector, standard and mask support; the
  implementation does not impose a new hard 3400 Angstrom boundary.

Finite primary-flux endpoints below are observed **air** wavelengths on the
4 Angstrom export grid. Each comparison retains the originally selected
L745-46A standard and its raw calibration associations.

| Observing night | Previous finite range | New finite range | Newly retained blue span |
| --- | --- | --- | --- |
| 2026-12-07 | 4016–7472 Angstrom | 3384–7476 Angstrom | 632 Angstrom |
| 2026-12-08 | 3932–7468 Angstrom | 3372–7468 Angstrom | 560 Angstrom |

## Independent dated invocations

Run in the dedicated EFOSpec environment; each invocation processes one date.

```sh
efospec coverage-review 2026-12-07 \
  --run runs/2026-12-07/efospec/nightly/20261208T090555Z-18d4af/reduction \
  --target SN2026akcg --wavelength-coverage detector-review
```

```sh
efospec coverage-review 2026-12-08 \
  --run runs/2026-12-08/efospec/nightly/20261209T083302Z-db284d/reduction \
  --target SN2026akcg --wavelength-coverage detector-review
```

- 7 December manifest (local evidence `runs/2026-12-07/efospec/coverage/20261209T223429.950570Z/run.json`):
  `complete_review_only`, two standard transfers, no errors, protected inputs unchanged.
- 8 December manifest (local evidence `runs/2026-12-08/efospec/coverage/20261209T223622.521541Z/run.json`):
  `complete_review_only`, two standard transfers, no errors, protected inputs unchanged.
- The selected-standard products are under each revision's
  `response-comparisons/EFOSC.2026-12-08T05:03:19.772/products/` and
  `response-comparisons/EFOSC.2026-12-09T07:10:25.037/products/`, respectively.
- Selected-standard two-column ASCII: 7 December (local evidence `runs/2026-12-07/efospec/coverage/20261209T223429.950570Z/response-comparisons/EFOSC.2026-12-08T05:03:19.772/products/tSN2026akcg_20261207_Gr11_Free_slit1.0_1_f.asci`),
  8 December (local evidence `runs/2026-12-08/efospec/coverage/20261209T223622.521541Z/response-comparisons/EFOSC.2026-12-09T07:10:25.037/products/tSN2026akcg_20261208_Gr11_Free_slit1.0_1_f.asci`).
  The FITS and quality ASCII are beside each primary ASCII.
- Each revision contains PDF and 300 dpi JPG comparison plots under `plots/`.
  `FitBlueRecovery_SN2026akcg_DATE` compares the original selected standard;
  `FitCoverageSpectrum_SN2026akcg_air` shows both standards independently.
- Original FITS/ASCII, source manifests, raw inputs and nightly pointers remain
  unchanged. These dated review products are not automatically substituted into
  the accepted nightly delivery.

## Interpretation and verification

- Neither rerun extrapolates the sensitivity response: zero finite primary bins
  carry response-extrapolation bit 2. Science and standard wavelength flags
  (bits 4 and 8) identify the unanchored blue region separately.
- Blue wavelengths are not independently validated. Full-detector products are
  provisional, with `WAVEVAL=False`, FITS calibration flags and quality ASCII.
  Preserved numerical flux is not a certification of blue calibration accuracy.
- Feige110 and L745-46A disagree strongly at the blue edge on 8 December; the
  Feige110 transfer rises sharply. No alternative standard was substituted to
  select a preferred result, and no agreement across standards is claimed.
- Validation: 115 focused regression tests passed, followed by two Gr11/Gr13
  dispatch cases and two report-warning cases. CLI help and documentation links
  passed checks; both comparison JPGs are 300 dpi with PDF companions.
- Final checksum recheck: 1173 protected files on 7 December and 1014 on
  8 December, with no changes.
- Regression checks cover default Gr11 detector counts, invalid-pixel retention,
  standard response support metadata, calibrated export flags, historical strict
  replay, incompatible incremental reuse, and manual recovery policy inheritance.
- See the [current coverage policy](../science/spectral-coverage.md) for CLI
  settings and the distinction between detector, arc and response support.

## Follow-up: default across native reductions

The user subsequently requested this behavior for every fresh script invocation.
The default is now `wavelength_coverage=detector` across supported native setups,
including Gr13 and filtered/red count routes, paired native reductions and
backup-standard preparation. Existing Gr11-only settings remain interpretable
for exact historical replay. Saved-count rescue and backup flux exports carry
forward detector coverage and its calibration flags. The two dated reruns and
numbers above remain the original Gr11 verification evidence; they do not
constitute new scientific validation for other grisms.

Follow-up verification: 61 entry-point/nightly-policy tests and 44 engine,
backup and rescue tests passed. The updated filtered photon-to-counts/response/
portable-report test also passed, verifying retained wavelengths on both sides
of the arc bracket with matching FITS flags. The earlier recovery and incremental
checks passed; the two obsolete CLI/cropped-range expectations were updated and
rerun successfully. The final spectral-policy suite passed all 22 cases.
The dated script's help and local documentation links were checked.
