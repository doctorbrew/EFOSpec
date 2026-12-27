# EFOSpec project index

This index routes readers to the existing owners of each topic.

| Folder | Contents |
| --- | --- |
| `guides/` | Current observing, desktop, review and delivery workflows |
| `science/` | Calibration, extraction policies and scientific limitations |
| `development/` | Contribution, testing and the retained browser prototype |
| `history/` | Dated investigations and validation evidence |
| `assets/` | README images and pipeline diagram |
| `legacy/` | Original PESSTO/IRAF installation and compatibility |
| `manual/` | Authored standalone reduction manual and its assets |
| `references/` | External reference material |
| `roadmap/` | Local plans and design requirements |

Keep one guide per distinct workflow. Link to scientific policies rather than
copying them into each guide; retain dated evidence separately from instructions.

| Task | Start here |
| --- | --- |
| Install and reduce an observing date | [README](../README.md) |
| Combine reviewed sub-exposures | [Coaddition](guides/commands.md#reviewed-coaddition) |
| Check atmospheric absorption | [Optional telluric trial](science/telluric-correction.md#trial-on-a-new-night) |
| Read the illustrated instructions | [Online manual](https://doctorbrew.github.io/EFOSpec/manual_pessto.html#efospec) · [Offline manual](../manual_pessto.html) |
| Inspect an unfinished night | [Recovery and retry](guides/epoch-workflow.md#recover-an-interrupted-night) |
| Migrate from PESSTO | [Observer migration](guides/adoption.md) |
| Find CLI options | [Command reference](guides/commands.md) |
| Find the current log, repeat one step or retrieve an earlier version | [New night folders](guides/epoch-workflow.md#new-night-folders) |
| Download, reduce, publish and locate nightly outputs | [Epoch workflow](guides/epoch-workflow.md) |
| Finish a spectrum, apply provisional flux and keep earlier spectra in the nightly HTML | [Reduction cookbook](guides/reduction-cookbook.md) |
| View or download all nightly spectra in one collage | [Daily spectrum collage](guides/epoch-workflow.md#daily-spectrum-collage) |
| Package public/private spectra for WISeREP | [Delivery guide](guides/wiserep-delivery.md) |
| Share a clean spectrum ZIP from the nightly log or a prepared folder | [Collaborator sharing](guides/spectrum-downloads.md) |
| Copy the Slack handover and selected SNID/NGSF plots | [Nightly sharing](guides/epoch-workflow.md#copy-a-slack-handover-and-match-images) |
| Edit source/aperture/background in the desktop app | [Desktop guide](guides/desktop.md) |
| Public light curves, ATLAS and TNS inputs, synthetic g/r | [Light curves](guides/lightcurves.md) |
| Review host association and adopted redshift | [Typing metadata](guides/typing-metadata.md) |
| Check narrow-line spatial origin, 2D host emission and paired apertures | [Host emission checks](guides/host-emission-checks.md) |
| Investigate nearby galaxy light with optional matched spatial apertures | [Nearby-light diagnostic](guides/nearby-light.md) |
| Understand calibration and extraction responsibilities | [Pipeline stages](science/pipeline-stages.md) |
| Understand raw masters and same-night flux responses | [Raw calibration](science/native-raw-run.md), [daily standards](science/daily-standard-calibration.md) |
| Review response extrapolation and wider spectral coverage | [Coverage policy and command](science/spectral-coverage.md), [Detector coverage and Gr11 evidence](history/gr11-blue-coverage-2026-12-09.md), [4 December evidence](history/spectral-coverage-2026-12-04.md) |
| Check detector gain and the 3 December standard disagreement | [Count units and replay](science/detector-gain.md), [standard audit](history/standard-calibration-audit-2026-12-04.md) |
| Investigate the Gr11 and Gr16 flux difference | [7 December comparison](history/gr11-gr16-flux-2026-12-07.md) |
| Understand background geometry and its limitations | [Bounded backgrounds](science/local-pypeit-background.md) |
| Understand acquisition markers, WCS and catalogue evidence | [Acquisition catalogues](science/acquisition-catalogues.md) |
| Assess what is scientifically validated | [Validation](history/validation-2026-10.md), [PypeIt 3 migration](history/pypeit3-migration-2026-11-10.md) |
| Work on the package and run checks | [Contributor guide](development/contributing.md), [CI](development/ci.md) |
| Understand tracked/local folders and compatibility shortcuts | [Repository layout](repository-layout.md) |
| Understand the design of flat night folders and selective reruns | [Approved design](development/nightly-output-design.md) |
| Maintain legacy IRAF installation | [Legacy guide](legacy/legacy-installation.md) |
| Diagnose the reported 29 October legacy arc/SPEC_RES crash | [2 December investigation](history/legacy-arc-identification-2026-12-02.md) |
| Recover failed arc matching and inspect identification plots | [Wavelength recovery](guides/wavelength-recovery.md) |
| Automatically retry failed backgrounds or compare explicit extraction trials | [Recovery workflow](guides/recovery-workflow.md), [8 December evidence](history/recovery-workflow-2026-12-08.md) |
| Apply explicitly labelled off-night backup flux calibration | [Backup flux calibration](guides/wavelength-recovery.md#backup-flux-calibration-with-an-off-night-standard) |

The active package lives in `src/efospec/`. `trunk/` is an independent preserved
legacy engine and a reference-data dependency, not a second active implementation.
Scientific limitations belong in their existing validation documents; this index does not redefine them.

- [Pipeline progress and spectral diagnostics](guides/pipeline-diagnostics.md): saved terminal output, sky shifts, O₂ wavelength trials and pre-trace cosmic masks.
- [4 December integration evidence](history/pipeline-diagnostics-2026-12-04.md): completed tasks and remaining scientific validation limits.

- [Separate PyRAF development branch](guides/pyraf-pipeline.md) and [14 November validation record](history/pyraf-validation-2026-11-14.md): proposed legacy modernization, pending a decision to integrate into the preserved baseline.
