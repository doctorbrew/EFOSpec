<img src="docs/assets/efospec-ntt-spectrum.png" alt="EFOSpec: stylized NTT enclosure above a spectral trace" width="420">

# EFOSpec — EFOSC2 spectroscopy with PypeIt

[![python](https://img.shields.io/badge/python-3.11-blue)](environment.yml)
[![build](https://github.com/doctorbrew/EFOSpec/actions/workflows/build.yml/badge.svg?branch=master)](https://github.com/doctorbrew/EFOSpec/actions/workflows/build.yml)
[![tests](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fdoctorbrew%2FEFOSpec%2Fbadges%2Ftests.json)](https://github.com/doctorbrew/EFOSpec/actions/workflows/build.yml)
[![coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fdoctorbrew%2FEFOSpec%2Fbadges%2Fcoverage.json)](https://github.com/doctorbrew/EFOSpec/actions/workflows/build.yml)

EFOSpec turns a night of **NTT/EFOSC2 observations** into extracted spectra and a
single HTML report. Use the report to inspect each spectrum alongside its 2D
image and spatial profile, then download the FITS or ASCII files.

[Reduction manual](https://doctorbrew.github.io/EFOSpec/manual_pessto.html) · [Desktop guide](docs/guides/desktop.md) · [All documentation](docs/PROJECT_INDEX.md)

![Nightly log showing the Feige110 spectrum, the 2D image before and after sky subtraction, and the spatial profile](docs/assets/nightly-log.png)

## Reduce your first night

### 1. Install EFOSpec

You’ll need Git, Conda and [LaTeX with the plotting packages](docs/guides/commands.md#environment-and-report-options).
Run the commands below from the same terminal.

```sh
git clone https://github.com/doctorbrew/EFOSpec.git
cd EFOSpec
conda env create -f environment.yml
conda activate efospec
```

### 2. Get the observations

Replace `2024-11-14` with your observing date. If your raw exposures, standards
and calibrations are already in `data/2024-11-14/`, skip this step.

For an ESO download, set `ESO_TOKEN` or both `ESO_USERNAME` and `ESO_PASSWORD`.

```sh
efospec download 2024-11-14 --with-calibrations
```

### 3. Reduce and review

```sh
efospec night 2024-11-14
```

Open **`runs/2024-11-14/NightlyLog_*.html`** in your browser. Use **Jump to target**
to find an object. To adjust the extraction, run `efospec gui runs/2024-11-14`.

**EFOSpec is experimental.** Check the target, background, wavelength and flux
calibration before using a spectrum for science. A partial run still produces a
report with warnings for the affected exposures.

## Where your results go

Each observing night has its own folder. The HTML filename records when the
report was built in UTC. The report also shows when the data were reduced.

```text
runs/
└── 2024-11-14/
    ├── NightlyLog_2024-11-15T10-30-00.html   # Open this file first
    ├── extraction/                           # Spectra and extraction plots
    ├── wavelength_calib/                     # Arc fits and sky-line checks
    ├── flux_calib/                           # Standard-star responses
    ├── host_search_2Dspec/                   # Host emission and redshift checks
    ├── acquisition_NEDCrossmatch/            # Acquisition images and galaxy matches
    ├── QC/                                   # Diagnostics, logs and intermediate files
    └── history/                              # Earlier reports and change log
```

Look in `QC/diagnostics/` for provisional and counts-only spectra.

[Repeat a step](docs/guides/epoch-workflow.md#repeat-one-step) · [Prepare a WISeREP upload](docs/guides/wiserep-delivery.md) · [Legacy IRAF/PyRAF](docs/legacy/legacy-installation.md) · [Contribute](docs/development/contributing.md)
