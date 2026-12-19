<img src="docs/brand/efospec-ntt-spectrum.png" alt="EFOSpec: stylized NTT enclosure above a spectral trace" width="580">

# EFOSpec — EFOSC2 spectroscopy with PypeIt

[![python](https://img.shields.io/badge/python-3.11-blue)](environment.yml)
[![build](https://github.com/doctorbrew/EFOSpec/actions/workflows/build.yml/badge.svg?branch=master)](https://github.com/doctorbrew/EFOSpec/actions/workflows/build.yml)
[![tests](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fdoctorbrew%2FEFOSpec%2Fbadges%2Ftests.json)](https://github.com/doctorbrew/EFOSpec/actions/workflows/build.yml)
[![coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fdoctorbrew%2FEFOSpec%2Fbadges%2Fcoverage.json)](https://github.com/doctorbrew/EFOSpec/actions/workflows/build.yml)

Reduce NTT/EFOSC2 spectra for ePESSTO with **PypeIt**, review extractions in the
PySide6 desktop app, and share a saved nightly report. Legacy IRAF/PyRAF workflows
remain available alongside the main Python pipeline.

## Three ways to reduce

| Route | Use it for | Commands |
| --- | --- | --- |
| **EFOSpec / PypeIt — primary workflow** | Raw calibration, extraction, desktop review and nightly reports | `efospec night`, `efospec gui` |
| IRAF/PyRAF — fast | A quick-look spectrum using archived calibrations | `PESSTOFASTSPEC` |
| IRAF/PyRAF — full | Bias/flat/arc processing, interactive extraction and standard-based calibration | `PESSTOEFOSC2dSPEC`, then `PESSTOEFOSC1dSPEC` |

**[Open the Reduction Manual](https://doctorbrew.github.io/EFOSpec/manual_pessto.html)** —
all three routes, frame lists, IRAF keyboard shortcuts, inspection plots and
WISeREP packaging. [Offline HTML/source](manual_pessto.html).

IRAF routes use a separate PESSTO/PyRAF environment. The modernized legacy engine
lives on [pyraf-pipeline](https://github.com/doctorbrew/EFOSpec/tree/pyraf-pipeline);
keep its checkout beside EFOSpec. The PypeIt environment does not require IRAF.

## PypeIt quick start

```sh
git clone https://github.com/doctorbrew/EFOSpec.git
cd EFOSpec
conda env create -f environment.yml
conda activate efospec
```

Uses Python 3.11 and PypeIt 3.0.0. Scientific plots also require LaTeX, `dvipng`
and `type1cm`/`cm-super`. Retain the checkout for its calibration references.
[Installation details](EFOSPEC.md) · [Existing-user migration](docs/guides/adoption.md).

Run one observing night at a time; replace the example date throughout:

```sh
efospec download 2024-11-14 --with-calibrations
python scripts/01_log_epoch.py 2024-11-14
python scripts/02_reduce_epoch.py 2024-11-14
python scripts/03_report_epoch.py 2024-11-14
efospec gui runs/2024-11-14
```

ESO access uses `ESO_USERNAME` and `ESO_PASSWORD`, or `ESO_TOKEN`.
Inspect the inventory before reducing.
Run the report after a partial reduction (exit 1); resolve input/operational errors
(exit 2). New reductions use same-night raw calibrations and standards.

To check the same night for files uploaded later, repeat the download command:

```sh
# Preview the difference between ESO and verified local files.
efospec download 2026-12-07 --with-calibrations --dry-run
# Download only new or missing files; reuse verified local FITS.
efospec download 2026-12-07 --with-calibrations
```

Each run refreshes ESO's exposure list and requested calibration associations.
The summary reports new, reused, missing and blocked files; existing raw files
are never overwritten. The preview preserves the download manifest and raw files.
Calibration-association warnings can still give `incomplete`/exit 1 even when
every selected file is downloaded. Downloading does not rerun reduction.
See [late-upload checks and diff records](docs/guides/epoch-workflow.md#check-for-late-archive-uploads).

Normal nightly reductions automatically retry eligible failed backgrounds with
nearby two-sided linear/quadratic fits. If that still fails, a previously selected,
hash-verified recipe for the exact raw exposure can be replayed automatically.
Successful defaults stay unchanged; retries retain the original failure and must
pass the existing extraction, wavelength and same-night response checks.

For explicit review, use `efospec compare-background-extractions` and
`efospec use-extraction-in-report`. `refit-arc-from-template` rebuilds an arc fit;
`check-standard-flux-scale` diagnoses differences between standards. The earlier
command names remain aliases. See the [recovery workflow](docs/guides/recovery-workflow.md).

For bounded response extrapolation and wider wavelength experiments, use
[`efospec coverage-review`](docs/guides/reduction-cookbook.md#review-wider-spectral-coverage).
These are separate, flagged provisional revisions; nightly coverage remains
strict. The [detector-gain correction](docs/science/detector-gain.md) applies to
fresh processing and requires rebuilding incompatible old masters/responses.

For a fresh date, open or copy `runs/DATE/NightlyLog_*.html`. See the
[folder map and step reruns](docs/guides/epoch-workflow.md#new-night-folders).
For an existing historical reduction, open `runs/2024-11-14/efospec/index.html`
and share its sibling `index-portable.html`. GUI edits create new revisions. Publishing them
to the nightly report requires the [reviewed-geometry workflow](docs/guides/epoch-workflow.md#gui-revisions-and-nightly-publication).

Optional nearby-light comparison: `efospec nearby-light DATE --run RUN --target OBJECT --offset PIXELS`.
Saves a separate diagnostic revision; never runs automatically. [Usage](docs/guides/nearby-light.md).

## Restart a historical PypeIt reduction

From the EFOSpec directory with `conda activate efospec`, stop pipeline jobs and
close desktop reduction workers, then run:

```sh
# Show which PypeIt outputs would be moved, without changing any files.
python scripts/cleanup_epoch.py 2024-11-14
# Move all PypeIt outputs for this date into a recovery folder, preserving raw data and IRAF reductions.
python scripts/cleanup_epoch.py 2024-11-14 --apply
# Start a fresh reduction for this date using the original raw data.
python scripts/reduce_epoch.py 2024-11-14
```

The recovery copy is saved under
`runs/DATE/archive/cleanup-TIMESTAMP-ID/efospec/`; no products are deleted and
no disk space is reclaimed. Other observing dates are unchanged.
Equivalent command: `efospec cleanup-night DATE` (add `--apply` to move files).
See [lock handling and recovery instructions](docs/guides/epoch-workflow.md#clean-restart-after-a-corrupt-reduction).

## Files and outputs

[Open published nightly logs, IRAF comparisons and Spectypus fitting logs](OUTPUTS_PIPELINE.md).

[Package reviewed spectra for WISeREP](docs/guides/wiserep-delivery.md) using
`python scripts/package_wiserep.py`: separate public/private `.tgz` files with FITS,
ASCII, metadata and optional related files. Packaging does not upload data.

| Location | Contents |
| --- | --- |
| `data/DATE/` | Original inputs |
| `runs/DATE/` | Current log, five science folders, QC and history for new dates |
| `runs/DATE/efospec/` | Historical PypeIt reductions, calibrations, QA, logs and HTML |
| `runs/DATE/pyraf/` | IRAF working copies, products, lists and logs |
| `runs/development/` | Temporary build/test staging, created only when needed |
| `runs/publication/` | Temporary publishing copies, created only when needed |
| `runs/archive/` | Retained maintenance evidence and receipts |

Original inputs and previous revisions are preserved. Local observing data and
outputs are ignored by Git. Code lives in `src/efospec/`; `trunk/` retains the
legacy engine and reference calibrations. **All generated outputs use `runs/`;
there is no separate `outputs/` folder.** See the [repository layout](docs/repository-layout.md).

## Create the public and private upload tarballs

Open the [2026-11-10 observing log](https://doctorbrew.github.io/EFOSpec/2026-11-10/#delivery),
or a newly generated local `runs/YYYY-MM-DD/efospec/index.html`. **Science delivery**
is directly below the observing log:

1. Choose **Public**, **Private**, or **Do not export** for each target, and check
   **Object / Host**. The choice covers all eligible setups listed for that target.
2. Open **Observer / reducer names and delivery details**. Enter names, the UTC
   reduction date. Source and private groups are prefilled with **ePESSTO+**;
   private spectra also need an embargo end. Both group fields remain editable.
3. Confirm your review, click **Prepare public / private tarballs**, then download
   each populated archive. Observer/reducer names go into both the FITS headers
   and the upload table. Choices start unset and are cleared on reload.

This works offline, uses saved flux products and performs no upload. Standards,
count-only and failed products are excluded. Private delivery settings do not
make a publicly hosted observing log private. Use a local report for unpublished data.

For a saved review manifest and audit files, use the command line in the `efospec`
environment. Select the accepted PypeIt-derived `_f.fits`
products from one revision; replace the paths below with your selected files:

```sh
python scripts/package_wiserep.py init 2026-11-10 \
  runs/2026-11-10/efospec/nightly/REVISION/reduction/products/TARGET1_f.fits \
  runs/2026-11-10/efospec/nightly/REVISION/reduction/products/TARGET2_f.fits \
  --output runs/2026-11-10/efospec/delivery-review.json
```

Edit the JSON: set each spectrum's `visibility` to `public` or `private`, fill
observer/reducer attribution and review fields, and supply the private embargo
end time. Source group defaults to **ePESSTO+**; private entries without an override
inherit **ePESSTO+** from `private_defaults.associated_groups`. Public entries keep
`associated_groups: []`. Confirm the exact product hashes and review/release flags.
Then one command builds both tarballs and checks their contents:

```sh
python scripts/package_wiserep.py build \
  runs/2026-11-10/efospec/delivery-review.json \
  runs/2026-11-10/efospec/delivery/review-001

python scripts/package_wiserep.py validate \
  runs/2026-11-10/efospec/delivery/review-001/*.tgz
```

Share `pessto_YYYYMMDD_HH_MM_Rapid_upload_public.tgz` and
`pessto_YYYYMMDD_HH_MM_Rapid_upload_private.tgz` with the respective recipients.
The timestamp is the **UTC packaging time**, and `Rapid` is the reviewed quality.
Only populated access classes are produced; existing destinations are never
overwritten. Both classes must be present in the manifest to produce two tars.

The tarballs match the supplied `data/reference-deliveries/` examples: a flat archive,
one `pessto_…_upload.txt` with the original header/defaults line, four-band
primary FITS and tab-separated two-column `.asci` spectra. Optional plots and
calibrated 2D products occupy the same related-file columns. Local masks, JSON,
error sidecars and checksums stay outside the upload tars. Native PypeIt `spec2d`
files are not relabelled as calibrated `_2df.fits`.
[Metadata fields and compatibility details](docs/guides/wiserep-delivery.md).

## Status and documentation

**Experimental:** inspect source identity, extraction, wavelength and flux QA
before using spectra scientifically. Recent-night reductions can be partial;
real SN/host separation and absolute-flux accuracy remain unvalidated. Products
are not ESO Phase 3 certified. [Telluric correction](docs/science/telluric-correction.md)
is an explicit optional revision, not an automatic correction to every spectrum.

[Workflow and IRAF comparisons](docs/guides/epoch-workflow.md) ·
[Desktop guide](docs/guides/desktop.md) · [Calibration limits](docs/science/native-raw-run.md) ·
[Documentation index](docs/PROJECT_INDEX.md) ·
[Contributing](docs/development/contributing.md) · [Tests and CI](docs/development/ci.md).
