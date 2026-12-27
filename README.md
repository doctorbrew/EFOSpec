<img src="docs/assets/efospec-ntt.svg" alt="EFOSpec" width="452">

# EFOSpec — EFOSC2 spectroscopy with PypeIt

[![python](https://img.shields.io/badge/python-3.11-blue)](environment.yml)
[![build](https://github.com/doctorbrew/EFOSpec/actions/workflows/build.yml/badge.svg?branch=master)](https://github.com/doctorbrew/EFOSpec/actions/workflows/build.yml)
[![tests](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fdoctorbrew%2FEFOSpec%2Fbadges%2Ftests.json)](https://github.com/doctorbrew/EFOSpec/actions/workflows/build.yml)
[![coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fdoctorbrew%2FEFOSpec%2Fbadges%2Fcoverage.json)](https://github.com/doctorbrew/EFOSpec/actions/workflows/build.yml)

**Experimental reduction for ePESSTO+ observers.** Start with a familiar night and
compare with your usual reduction. The native PypeIt workflow runs without IRAF.
It keeps the usable detector range, so **even a successful flux extraction is
provisional by default**. Check each spectrum before scientific use or delivery.

[One-night guide](docs/guides/epoch-workflow.md#new-night-folders) · [Online manual](https://doctorbrew.github.io/EFOSpec/manual_pessto.html#efospec) · [Desktop review](docs/guides/desktop.md) · [All documentation](docs/PROJECT_INDEX.md)

EFOSpec builds bias and flat calibrations, fits He–Ar arcs, masks cosmic rays,
checks the sky, traces sources and extracts optimal and boxcar spectra with local
backgrounds on both sides. A usable same-night standard with matching grism,
filter, slit, binning and readout supplies the flux response.

| Native nightly setup, 2×2 binning | Filter | Slit |
| --- | --- | --- |
| Gr11 or Gr13 | Free or GG495 | 1.0″ or 1.5″ |
| Gr16 | OG530 | 1.0″ or 1.5″ |
| Gr18 | Free | 1.0″ |

Each exposure has its own calibration checks. Start with Gr13/Free if possible.
Independently check the [Gr16 flux scale](docs/history/gr11-gr16-flux-2026-12-07.md).
The default reduction does not correct slit losses, tellurics or second-order light.

![Nightly log showing the Feige110 spectrum, the 2D image before and after sky subtraction, and the spatial profile](docs/assets/nightly-log.png)

## Install from a checkout

Use Git, Conda, gzip and [LaTeX with the plotting packages](docs/guides/commands.md#environment-and-report-options).
Keep this editable checkout in place for the plotting helper, scripts and references.
Use a separate environment from PESSTO. If `efospec` already exists, add
`-n efospec-pilot` to the creation command and activate that name instead.

```sh
git clone --depth 1 --single-branch https://github.com/doctorbrew/EFOSpec.git
cd EFOSpec
git rev-parse --short HEAD
conda env create -f environment.yml
conda activate efospec
python -m pip check
efospec night --help
latex --version
dvipng --version
kpsewhich type1cm.sty
kpsewhich type1ec.sty
```

Both TeX lookups should print paths. See [Linux Qt prerequisites](docs/guides/desktop.md)
for desktop libraries. Budget tens of GB for a full night and its history.

<details><summary>Try a synthetic reduction without ESO access</summary>

In a separate test environment created from the same environment file, run

```sh
python -m pip install -c constraints.txt 'pytest>=7,<9'
python -m pytest -q tests/test_native_end_to_end.py::test_full_raw_reduction_without_legacy_access
```

Expect one passing test. It generates nine synthetic frames (three biases,
three flats, one arc, one standard and one science exposure), supplies a known
reference spectrum and checks the extracted flux and replay. This exercises the
paired native engine. It does not create an observer report or validate real data.

</details>

## Prepare one night

Run from the checkout. Replace the example date with the start of your observing
night, from noon UTC inclusive to the next noon exclusive. No raw night ships here.

```sh
night=2024-11-14
```

**Local files** — Put uncompressed raw FITS in `data/$night/` with biases,
flats, arcs and a matching standard. Include acquisition images for field checks.
If there is a download manifest, the verified file list controls the inventory.

**ESO archive** — Use authorized access. Export `ESO_TOKEN` or both
`ESO_USERNAME` and `ESO_PASSWORD` privately. Protected metadata needs a token.
The default search covers all EFOSC2 programmes that night. Add
`--programme YOUR_PROGRAMME_ID` to **both** commands to restrict it. Inspect the
preview before downloading.

```sh
efospec download "$night" --with-calibrations --dry-run
efospec download "$night" --with-calibrations
```

Downloads use up to six simultaneous transfers and retry temporary failures twice.
Use `--workers 1` for a single transfer or `--retries 0` to disable retries.
The percentage counts each file once, including final failures. MB and
speed refer to completed transfers. The time remaining is an estimate.

Resolve missing or incomplete downloads before reducing. Repeating the command
verifies saved files and downloads missing ones. Narrowing a search can retain
earlier downloads. See [archive options](docs/guides/commands.md#download-raw-data).

## Reduce and check the exit code

```sh
efospec night "$night"
```

This runs inventory, reduction and reporting with [public photometry](docs/guides/lightcurves.md).
No photometry key is required. Fink supplies public ZTF alerts and Rubin
detections and forced fluxes. Full TNS photometry and ZTF forced histories
need matching public exports. For [ATLAS c/o forced photometry](docs/guides/lightcurves.md#atlas-forced-photometry),
place a difference-image export such as `data/2026-12-03/photometry/2026alet.atlas.txt`
before the run. Use `.atlas.direct.txt` for direct images. Add `--atlas-bin-nightly`
for nightly means or `--skip-lightcurves` to skip photometry imports and queries.
Acquisition matching uses Astrometry.net with local indexes and online catalogues.
Some standard references also need network access.

To inspect the observing log before reducing, run the three EFOSpec stages
separately in place of the command above.

```sh
python scripts/01_log_epoch.py "$night"
python scripts/02_reduce_epoch.py "$night"
python scripts/03_report_epoch.py "$night"
```

After 01, check the times, targets, setups and standards in `observing-log.csv`
in the printed revision. After 02, use the exit code to decide whether to build
the report with 03.

- **0** means the requested stages completed. Scientific review still matters.
- **1** means partial completion. Continue to 03 after a partial 02. Even 03
  can return 1 with a usable log, for example when acquisitions are missing.
- **2** means stop and read the transcript. Correct an input typo and retry.
  For an unfinished attempt, [preview recovery](docs/guides/epoch-workflow.md#recover-an-interrupted-night).
  Keep the pending record and the worker folder intact.

## Inspect the night

Open **`runs/$night/NightlyLog_*.html`** in a browser. The filename gives the UTC
build time. The stable entry point is `runs/$night/efospec/index.html` on new
publications and historical nights. Use **Jump to target** and check the selected
trace on the 2D image, both sky bands, sky residuals, arc and response coverage.
The brightest nearby peak can be a neighbour or host. Compare with the acquisition.
Gr11 and Gr13 host searches automatically check ten strips beside the trace.
Inspect tentative matches in [Deeper host-line review](docs/guides/host-emission-checks.md)
before using a redshift.

- **`QC/diagnostics/`** holds provisional spectra and review counts. Keep FITS,
  ASCII and quality files together. For calibrated flux inspect `VALID` **and**
  `CALIBRATION_FLAGS`. A valid bin can still carry calibration warnings.
  A sky check can pass while detector-wide `WAVEVAL` remains false.
- **`extraction/`** holds plots and eligible spectra. An empty delivery list is
  expected for an all-provisional night. Check `wavelength_calib/`, `flux_calib/`,
  `host_search_2Dspec/` and `acquisition_NEDCrossmatch/` for supporting evidence.
- **`QC/metadata/current.json`** selects the published generation. Preserve
  `history/` and `runs/development/engine-DATE/` for replay and recovery.
  Verified detector-wide calculations can be reused without changing their status.
  Use `--rerun-all` to deliberately reprocess the selection.
- Flux products use topocentric air Å. Native count spectra use vacuum Å.
  Statistical uncertainties omit response uncertainty, slit losses and covariance
  between resampled bins. See [scientific limits](docs/science/pipeline-stages.md).

Use **Spectra** to compare exposures and synthetic g/r with nearby ZTF points.
**Telluric checks** shows band coverage and available oxygen residuals.
**Host lines**, **Acquisition**, **Extraction**, **QC** and **Light curves**
show available evidence. **Downloads** opens the offline ZIP selector.
For repeat exposures, preview a [reviewed coadd](docs/guides/commands.md#reviewed-coaddition)
after checking alignment, flux scale and source identity.

For native desktop review of the trace, apertures, sky and saved revisions, run

```sh
efospec gui "runs/$night"
```

To rebuild a settled report from saved results, run `efospec night "$night" --stage report`.
See [repeat one step](docs/guides/epoch-workflow.md#repeat-one-step) for a scoped rerun.

**Share carefully.** A standalone log can exceed 1 GB and contain downloadable
spectra, other targets, logs and local paths. Confirm release permission before
sharing any example. Private delivery settings do not secure a public report.
Use [offline WISeREP tools](docs/guides/wiserep-delivery.md) only for eligible,
reviewed products. PESSTO packages need a calibrated 2D attachment per spectrum.

[Legacy IRAF/PyRAF](docs/legacy/legacy-installation.md) · [Contribute or report a problem](docs/development/contributing.md)
