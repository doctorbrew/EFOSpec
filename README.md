<img src="docs/assets/efospec-ntt-spectrum.png" alt="EFOSpec: stylized NTT enclosure above a spectral trace" width="420">

# EFOSpec — EFOSC2 spectroscopy with PypeIt

[![python](https://img.shields.io/badge/python-3.11-blue)](environment.yml)
[![build](https://github.com/doctorbrew/EFOSpec/actions/workflows/build.yml/badge.svg?branch=master)](https://github.com/doctorbrew/EFOSpec/actions/workflows/build.yml)
[![tests](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fdoctorbrew%2FEFOSpec%2Fbadges%2Ftests.json)](https://github.com/doctorbrew/EFOSpec/actions/workflows/build.yml)
[![coverage](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fdoctorbrew%2FEFOSpec%2Fbadges%2Fcoverage.json)](https://github.com/doctorbrew/EFOSpec/actions/workflows/build.yml)

EFOSpec uses **PypeIt** to reduce optical long-slit spectra from **NTT/EFOSC2**.
It derives the wavelength solution from He–Ar arc spectra, subtracts the sky
background and extracts one-dimensional spectra. When a suitable spectrophotometric
standard is available, EFOSpec uses it to calibrate the flux scale.

The nightly HTML report shows each 1D spectrum alongside the spatial profile
and the 2D spectrum before and after sky subtraction. Inspect the source trace,
sky residuals and calibration checks, then download the spectra in FITS or ASCII
format.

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

### 2. Reduce one observing night

Replace `2024-11-14` throughout with your observing date. Run the commands one
at a time from the EFOSpec checkout. For ESO downloads, set `ESO_TOKEN` or both
`ESO_USERNAME` and `ESO_PASSWORD`.

```sh
# Download the observations and associated calibrations from ESO.
# Skip this if all raw frames are already in data/2024-11-14/.
efospec download 2024-11-14 --with-calibrations

# Build the observing log and check the science, standard and calibration frames.
python scripts/01_log_epoch.py 2024-11-14

# Reduce the 2D frames, extract the 1D spectra and apply available calibrations.
python scripts/02_reduce_epoch.py 2024-11-14

# Build the nightly HTML report from the saved reductions and diagnostics.
python scripts/03_report_epoch.py 2024-11-14

# Open the desktop app to review the trace, aperture and background regions (optional).
efospec gui runs/2024-11-14
```

For a full run, use `efospec night 2024-11-14` in place of scripts 01–03.
The full run also attempts to retrieve [ARGUS light curves](docs/guides/lightcurves.md).

### 3. Review the spectra

Open **`runs/2024-11-14/NightlyLog_*.html`** in your browser. Use **Jump to target**
to find an object. For an existing night with the older directory
layout, open `runs/2024-11-14/efospec/index.html`.

**EFOSpec is experimental.** Check the target, background, wavelength and flux
calibration before using a spectrum for science. If script 02 returns exit code 1,
run script 03 to review the warnings for affected exposures. For exit code 2,
resolve the error before continuing.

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
