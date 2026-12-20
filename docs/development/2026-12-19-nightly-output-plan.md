# EFOSpec nightly outputs and selective reruns implementation plan

> **For agentic workers** — REQUIRED SUB-SKILL. Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task by task. Check off each completed step.

**Goal** — Give observers one timestamped HTML and flat science folders per new night. A rerun refreshes dependent products and keeps unrelated exposures intact.

**Architecture** — Keep the shared Python/PypeIt engine. Record which inputs produced each file, use those links to select work, then publish the verified results and report together. Keep the existing workflow for historical nights.

**Tech stack** — Dedicated EFOSpec Python 3.11 environment, PypeIt 3.0.0, Astropy, PySide6, pytest, pytest-qt and offline Playwright. Standard-library JSON, file locking and filesystem operations suffice.

**Spec** — [Approved nightly output design](nightly-output-design.md). Read it alongside the [current workflow](../guides/epoch-workflow.md). The [epoch workflow](../guides/epoch-workflow.md#new-night-folders) documents the implemented commands.

## Global constraints

- One observing date per invocation. Use `runs/DATE/` for the new layout. Keep raw inputs in `data/DATE/`, IRAF in `runs/DATE/pyraf/` and temporary validation under `runs/development/`.
- Preserve existing nights, absolute references, shortcuts, original filenames, accepted bytes, recipes and `trunk/`. No migration, deletion of historical files, network publication or repository cleanup.
- Preserve detector coverage, flags, units, uncertainties, selection and [recovery rules](../guides/recovery-workflow.md). Keep the existing plot helper, LaTeX, 23.4 pt ticks from the 18 pt base, PDF and 300 dpi JPG.
- Keep the read-only nightly template, AT/SN/other order, red warnings, plot filters and downloads. Extraction controls stay in Qt.
- Enable the new path only in tests until Task 9. Use isolated temporary projects. Never run fault injection against a real night.

## Review focus

1. A legacy shortcut redirects output into an older revision. Reject the write before creating anything (Task 1).
2. Two exposures of one target collide on a case-insensitive volume. Preserve both identities or fail before publication (Task 2).
3. An unchanged target shares a response with a rerun. Keep its exact calibration unless the operator replaces the shared response (Task 3).
4. Power loss during a failed rerun makes an older success appear current. Recover the pending failure and block stale delivery (Task 6).
5. A previously opened report or classification refers to superseded bytes. Preserve historical downloads and reject stale attachments (Tasks 5 and 8).

---

## Work order and file map

Paths below are relative to the repository. Python module names in the task lists are relative to `src/efospec/`. New test modules go in `tests/`. Each milestone can be tested independently before enabling the next.

| Milestone | New modules | Responsibility |
| --- | --- | --- |
| 1–2 | `night_layout.py`, `night_records.py` | Read old and new paths, identify files and dependencies |
| 3–4 | `rerun_plan.py`, `rerun_steps.py` | Select exposures and run only affected science steps |
| 5–6 | `night_publish.py` | Render one offline document, commit a recoverable generation |
| 7–9 | `night_workflow.py` | Coordinate CLI, desktop, classification and delivery, then switch defaults |

Use `Path` for filesystem locations. In these signatures `Record` means a JSON-compatible dictionary, `Files` a map from relative destination strings to staged source paths. Keep the original run records intact. Commit only the named files at the end of each passing task, using explicit paths. Do not push automatically.

### Task 1 — Resolve a night without changing it

**Files** — Create `night_layout.py` and `tests/test_night_layout.py`. Extend `paths.py`. Keep `efospec_root` for old callers.

**Interfaces** — `resolve_night(project: Path, night: str) -> NightLayout`, with fields `date_root: Path`, `mode: str`, `current: Path | None`. Produce `latest_log(layout: NightLayout) -> Path`.

- [x] Write the following tests with temporary date directories. Give the legacy fixture a real `efospec/nightly/current.json` and a date-root QC shortcut. Also test a broken symlink, an invalid date, mixed markers and a pointer escaping the date.

```python
def test_layout_preserves_legacy(legacy):
    layout = resolve_night(legacy, "2026-10-29")
    assert layout.mode == "legacy"
    assert latest_log(layout) == layout.date_root / "efospec/index.html"

def test_new_is_read_only(tmp_path):
    layout = resolve_night(tmp_path, "2026-10-29")
    assert layout.mode == "new" and not layout.date_root.exists()
```

- [x] Run `python -m pytest -q tests/test_night_layout.py`. Expect a missing module.
- [x] Implement the resolver. A valid `QC/metadata/current.json` selects `flat`. A validated `QC/metadata/pending.json` alone identifies an unfinished flat first run. Resume that attempt or require recovery before reading. Check for legacy markers **before** traversing links. Reserve `new` for an unused date or one containing only independent `pyraf/`. Reject ambiguous mixed trees and unsafe destinations. A valid legacy selection stays legacy. Validate the date, relative report path and checksum on read.
- [x] Run `python -m pytest -q tests/test_{night_layout,paths,run_paths,desktop_session}.py`. Expect all tests to pass without creating any observer files.
- [x] Commit `Resolve flat and historical observing nights safely`.

### Task 2 — Catalogue one generation and map flat filenames

**Files** — Create `night_records.py` and `tests/test_night_records.py`. Extend `run_paths.py` and `retained_reductions.py` for flat reads. Use `inventory.sha256`, the existing naming rules and the saved product selection.

**Interfaces** — `collect(revision: Path, generation: str) -> tuple[Record, Files]`, `verify(record: Record, files: Files) -> None`, `resolve_artifact(root: Path, record: Record, key: str) -> Path`.

- [ ] Build a two-exposure fixture with repeated setup, a standard, a provisional rescue, review counts and two files called `response.fits`. Pin these results and reject case-folded or Unicode-equivalent destination collisions, changed product bytes and mismatched raw associations.

```python
def test_bulk_selection(revision):
    record, files = collect(revision, "g1")
    assert {p for p in files if p.startswith("extraction/") and p.endswith(".fits")} == {
        "extraction/tSN2026aadx_20261029_Gr11_Free_slit1.5_1_f.fits",
        "extraction/tSN2026aadx_20261029_Gr11_Free_slit1.5_2_f.fits",
    }
    assert len([p for p in files if p.startswith("flux_calib/") and p.endswith("response.fits")]) == 2
    assert all(p.count("/") == (2 if p.startswith("QC/") else 1) for p in files)
    verify(record, files)
```

- [x] Run `python -m pytest -q tests/test_night_records.py`. Expect a missing collector.
- [x] Implement schema version 1. Record night, generation, parent, reduction and report UTC times, `outcomes` and `artifacts` keyed by job ID, and the `deliverable` job IDs. Each artifact group carries its role, raw name and SHA-256, setup, source ID, recipe, settings, software version, producing revision, parent keys and digests, calibration associations, status, warnings and files keyed by original name with relative paths and digests. Separate identity from display name. Keep one stable exposure sequence across reruns and late arrivals.
- [x] Map the five science folders and six QC categories exactly as in the spec. Reuse existing product eligibility checks. Keep incomplete, provisional and counts-only products in `QC/diagnostics/`. Qualify repeated internal filenames with exposure and setup. Resolve paths through the record, never by newest modification time. Fail on unclassified required files or broken links. Reconstruct only the worker paths required for replay from verified files, preserving original path strings in saved records.
- [x] Run `python -m pytest -q tests/test_{night_records,run_paths,retained_reductions}.py`. Expect both versions to resolve their own bytes after another generation is saved.
- [x] Commit `Record exposure dependencies and flatten nightly products`.

### Task 3 — Plan selective reruns without executing them

**Files** — Create `rerun_plan.py` and `tests/test_rerun_plan.py`. Extend `incremental.py` using its current `plan_reduction` and `load_plan` checks.

**Interfaces** — `plan_rerun(current: Record, *, step: str, exposure: str | None = None, calibration: str | None = None) -> Record`. Return ordered `jobs`, `retain`, `review`, `blocked`, `affected`, `parent` and a digest over the plan and input hashes. Job IDs use `step/key`.

- [ ] Use a fixture with raw IDs A and B on response S, C on a different response, A's dependent host search and B's independent one. Include a reviewed redshift and cached classifications. Test unknown dependencies, a cycle, a changed input on replay and a new standard during ordinary incremental work.

```python
def test_shared_response_scope(linked):
    local = plan_rerun(linked, step="extraction", exposure="A")
    assert local["affected"] == ["A"]
    assert "host/A" in local["jobs"] and "acquisition/A" in local["retain"]
    shared = plan_rerun(linked, step="flux", calibration="S")
    assert set(shared["affected"]) == {"A", "B", "S"}
    assert "host/B" in shared["retain"] and "classification/A" in shared["review"]
```

- [x] Run `python -m pytest -q tests/test_rerun_plan.py`. Expect missing planner.
- [x] Walk the reverse dependency links in stable topological order. Resolve only selected raw IDs for targeted work, retaining other response versions. Follow every consumer of an explicitly replaced shared calibration. Include an automatic child only when a consumed input changes. Treat the displayed plan as the maximum scope and prune unchanged outputs during execution. Block cycles and uncertain associations. Flag manual decisions and external fits for review. A `report` request has no science jobs.
- [x] Run `python -m pytest -q tests/test_{rerun_plan,incremental,retained_reductions}.py`. Expect no changes in ordinary late-exposure selection, successful product reuse or reviewed recipe precedence.
- [x] Commit `Plan reruns from recorded exposure and calibration dependencies`.

### Task 4 — Execute affected steps and classify outcomes

**Files** — Create `rerun_steps.py` and `tests/test_rerun_steps.py`. Adapt `daily_reduction.py`, `native_reduction.py`, `products.py`, `nightly_host.py`, `redshift_run.py` and `acquisition_catalogues.py`.

**Interfaces** — `execute_plan(plan: Record, current: Record, work: Path) -> tuple[Record, Files]`. Consume Task 3's verified plan and return the complete candidate generation, including retained files. Use `merge_attempt(current: Record, attempt: Record) -> Record` for each step.

- [ ] Use recorded call lists and actual small FITS/ASCII fixtures. Inject a missing response, unavailable catalogue, changed trace, unchanged independent 2D inputs, optional host failure and a failed replacement of a successful extraction.

```python
def test_new_failure_blocks_delivery(previous, failed_extraction):
    view = merge_attempt(previous, failed_extraction)
    assert view["outcomes"]["extraction/A"]["status"] == "failed"
    assert "flux/A" not in view["deliverable"]
    assert view["artifacts"]["flux/B"] == previous["artifacts"]["flux/B"]
```

- [x] Run `python -m pytest -q tests/test_rerun_steps.py`. Expect missing executor.
- [x] Recheck parent and input digests before running. Adapt the existing `prepare`, `fit_standard_response`, `select_response` and `export_spectrum` paths. Refit a changed wavelength solution before dependent sky, extraction and standard steps. For response-only changes, separate the calibration part of `products.export_spectrum` and test replay from saved counts, variance, masks, wavelength grid and gain against a fresh export. If a necessary input is unavailable, record a blocked step. Do not silently substitute a standard, relax validation or refit unrelated traces.
- [x] Scope host and acquisition workers by recorded raw identities. Split saved-query reuse from explicit retrieval. Preserve independent host measurements, matching redshift evidence and unchanged warnings. Withhold affected descendants of failed steps and stale external products. Do not promote reviewed trials or run classification implicitly.
- [x] Run `python -m pytest -q tests/test_{rerun_steps,daily_reduction,native_end_to_end,nightly_host,acquisition_catalogues,redshift_workflow,recovery_workflow}.py`. Require unchanged spectra and masks for an identical recipe, no unexpected network calls and preserved valid spectra on host failure.
- [x] Commit `Execute selective reduction steps and withhold stale results`.

### Task 5 — Render one portable log per publication

**Files** — Modify `epoch_report.py`, `report_assets.py`, `redshift_report.py`, `catalogue_report.py`, `spectrum_download.py` and `scripts/validation/verify_report_bundle.py`. Add `tests/test_flat_report.py`.

**Interfaces** — `render_night(record: Record, files: Files) -> bytes` in `epoch_report.py`. `report_names(utc: datetime, taken: set[str]) -> tuple[str, str]` in `report_assets.py` returns the visible and history basenames.

- [ ] Extend the existing epoch-page fixture with a failed exposure, provisional flux and verified prior figures. Test a copied standalone file in an offline browser at 1440 and 390 px, including plot tabs, target jumps, warnings, zoom and downloaded bytes. Open collapsed details before clicking their links.

```python
def test_clock_names():
    stamp = datetime(2026, 12, 19, 13, 46, 56, 123456, tzinfo=timezone.utc)
    visible, archive = report_names(stamp, set())
    assert visible == "NightlyLog_2026-12-19T13-46-56.html"
    assert archive == "NightlyLog-2026-12-19T13-46-56.123456Z.html"
    assert report_names(stamp, {visible})[0].endswith("56.123456.html")
```

- [x] Run `python -m pytest -q tests/test_flat_report.py`. Expect missing rendering interfaces.
- [x] Separate rendering from writing. Use the existing portable HTML before asset relocation. Resolve selected evidence from Task 2, embed offline downloads and remove required sibling scripts. Keep the existing legacy bundle writer. Show observing date, reduction times and UTC report time separately. Generate the collage only from saved panels. Preserve provisional source cards with warnings, plus the current selection and delivery exclusions.
- [x] Resolve a second collision by advancing one microsecond until both names are unused. Test two reports in the same second and historical download hashes after replacement. Extend the verifier to accept a flat date folder with no sibling assets.
- [x] Run `python -m pytest -q tests/test_{flat_report,epoch_report,report_assets,nightly_collage,redshift_report,spectrum_download}.py`. Require zero unexpected requests and no science worker calls on refresh.
- [x] Commit `Render self-contained nightly snapshots from selected results`.

### Task 6 — Publish and recover a generation

**Files** — Create `night_publish.py` and `tests/test_night_publish.py`. Extend `night_records.py` with historical lookup.

**Interfaces** — `night_writer(layout: NightLayout) -> ContextManager[Path]` yields an isolated work directory. `publish(layout: NightLayout, record: Record, files: Files, html: bytes) -> Path` returns the visible log. `recover(layout: NightLayout) -> str` returns `clean`, `completed`, `rolled_back` or `blocked`.

- [x] Test simultaneous writers, mismatched parent, insufficient storage, interruption before and after the current pointer swap, corrupt history, and a report-only refresh. Use a temporary project and inject filesystem exceptions.

```python
def test_recovery_after_interruption(interrupted_publish):
    layout, old_log, old_hash = interrupted_publish
    assert recover(layout) == "rolled_back"
    assert sha256(old_log) == old_hash
    assert recover(layout) == "clean"
```

- [x] Run `python -m pytest -q tests/test_night_publish.py`. Expect missing publisher.
- [x] Acquire one per-date OS lock for every writer. Stage on the same filesystem under `runs/development/`. Write an intent log with the base revision, attempt status, verified hashes, pending file changes and rollback locations before replacement. Reject destinations outside the date or through shortcuts. Keep work files until the published state is verified.
- [x] Store the new immutable HTML and complete file inventory under `history/<UTC>/`. Archive superseded bytes by category before replacing current copies. Resolve older inventories by digest from unchanged current files or archived versions. Append the changelog once per generation with time, action, reason, affected targets, outcome and relative snapshot link. Never hard-link mutable files to accepted history.
- [x] Switch files by atomic rename and replace `QC/metadata/current.json` last. Block readers during an incomplete transaction. On restart finish a verified commit or restore the previous publication. Preserve failed attempts separately and bar stale delivery until their failure state is published. Test idempotent recovery and refuse ambiguous damage. Only one visible log remains after a completed switch.
- [x] Run `python -m pytest -q tests/test_{night_publish,night_records,flat_report}.py`. Require identical hashes for both HTML copies and every unchanged file, working old downloads and no duplicate changelog rows.
- [x] Commit `Publish recoverable nightly generations with immutable history`.

### Task 7 — Connect one-date commands and finalise once

**Files** — Create `night_workflow.py` and `tests/test_flat_workflow.py`. Modify `nightly.py`, `__main__.py`, `progress.py`, `epoch_report.py` and `scripts/build_epoch_fieldnotes.py`.

**Interfaces** — `run_flat(project: Path, night: str, *, stage: str, options: Record) -> Record` and `rerun(project: Path, night: str, *, step: str, exposure: str | None = None, calibration: str | None = None, apply: str | None = None) -> Record`. Reuse Tasks 1–6. Return existing workflow status and `daily_log` plus generation and affected IDs.

- [ ] Exercise the installed CLI in a temporary project. Use a synthetic 2026-10-29 exposure and response S. Test preview, application, a changed parent after preview, a partial run, staged log/reduce/report and a missing raw folder on saved-report refresh.

```python
def test_preview_is_read_only(project, inventory_hashes):
    before = inventory_hashes(project)
    preview = rerun(project, "2026-10-29", step="flux", calibration="S")
    assert preview["affected"] and preview["digest"]
    assert inventory_hashes(project) == before
```

- [x] Run `python -m pytest -q tests/test_flat_workflow.py`. Expect missing workflow.
- [x] Add `efospec rerun DATE --step extraction|wavelength|flux|host|acquisition|report`. Accept one `--exposure RAW_BASENAME` or `--calibration ID` as appropriate, neither for report. Default to a read-only preview. Explicit science reruns use `--apply DIGEST` from that preview. Recompute the digest under lock and reject a changed plan. Normal `efospec night DATE` retains incremental defaults and requires no extra interaction.
- [x] Resolve the layout before `progress.supervised` creates a log directory. Otherwise its existing `efospec/logs` write makes a fresh date look historical. For flat runs capture the transcript in staging, then put the final log in `QC/logs/`. Keep previews free of night writes. Test a real supervised entry point as well as direct Python calls.
- [ ] Give the outermost workflow one writer lock and one final render after transcript closure. Persist unfinished stages in `QC/metadata/pending.json` and verified working files separately from published results. Preserve `--target`, `--rerun-all`, reviewed recipes and saved coverage policy. Use the existing log, reduction and report workers with explicit workspace paths. Feed the first reduction through `collect` and later jobs through `execute_plan`. Verify and publish the candidate before releasing the workspace. Skip intermediate `_index` and post-transcript duplicate renders for flat nights only.
- [x] Publish settled failures and partial results once, retaining the command exit status. Keep display-only builds independent of scientific workers and live services. A missing raw file may permit viewing previously verified saved products with a warning. Never claim a fresh raw check or use an unverified input to recompute science.
- [x] Run `python -m pytest -q tests/test_{flat_workflow,nightly,incremental,progress,retained_reductions}.py`. Require one new log per settled run, no writes on preview and no changes to legacy CLI behavior.
- [x] Commit `Connect staged nightly commands and explicit rerun previews`.

### Task 8 — Use the same generation across tools

**Files** — Modify `desktop_session.py`, `desktop.py`, `jobs.py`, `revisions.py`, `typing_metadata.py`, `spectypus_sync.py`, `slack_report.py`, `delivery_report.py`, `wiserep_pessto.py` and `report_assets.py`. Add `tests/test_night_consumers.py`.

**Interfaces** — In `night_records.py`, `selected_night(layout: NightLayout) -> Record` reads a verified, committed selection. In `report_assets.py`, `export_compat(layout: NightLayout, destination: Path) -> Path` creates a version-bound compatibility package with stable `index.html` in isolated publication staging.

- [ ] Test the same fixture via CLI, Qt, compatibility export, Spectypus refresh and delivery. Mutate the chosen product between opening and adopting a trial. Reject stale classifications, unresolved 2D associations and cross-night pointers.

```python
def test_compat_snapshot(flat, destination):
    index = export_compat(flat, destination)
    assert index.name == "index.html"
    assert sha256(index) == sha256(latest_log(flat))
    assert not (flat.date_root / "index.html").exists()
```

- [x] Run `python -m pytest -q tests/test_night_consumers.py`. Expect missing shared reader.
- [x] Add a flat branch to desktop session resolution. Use the verified record to materialise a private worker view for existing path-based readers. Bind jobs and review actions to a generation. Cancellation or an unselected trial leaves the current selection unchanged. Adoption rechecks inputs and uses the same planner. Metadata edits only refresh presentation.
- [x] Export legacy reader inputs with their expected names and valid checksums, including the selected run and product associations needed by Spectypus. Preserve original records. Resolve returned classifications using the originating generation and exact spectrum bytes. Refresh local HTML without sidecar dependence. Enforce existing WISeREP calibrated 2D checks. Rehearse locally with a saved campaign, without external fits, sending or uploads.
- [ ] Run `python -m pytest -q tests/test_{night_consumers,desktop_session,desktop,desktop_cli,revisions,typing_metadata,slack_report,delivery_report,wiserep}.py`. Verify native selection, trial, cancel, replay and adoption on macOS Cocoa and Linux XCB before claiming support. Record any unavailable platform as unverified.
- [x] Commit `Bind desktop review and exports to the selected night`.

### Task 9 — Rehearse and enable the new default

**Files** — Modify `nightly.py`, `paths.py`, `cleanup.py`, `tests/test_nightly.py`, `tests/test_cleanup.py`, `README.md`, `docs/guides/commands.md`, `docs/repository-layout.md`, `docs/guides/epoch-workflow.md` and `docs/PROJECT_INDEX.md`. Add `tests/test_night_rollout.py`.

**Interfaces** — Existing `run_epoch` and dated scripts select the workflow through Task 1. Keep the current user-facing invocation. Legacy cleanup must refuse a flat tree it does not understand.

- [x] Write the final routing check using fixture projects for the same date, one fresh and one prepopulated with legacy records. Adapt `tests/test_nightly.py`'s worker fixture to produce hash-bound products. Pin tests of historical paths to explicit legacy fixtures. Cover a PyRAF-only date, a failed first reduction and a rejected cleanup request.

```python
def test_default_rollout(fresh, historical):
    assert run_epoch("2026-10-29", project_root=fresh)["daily_log"].split("/")[-1].startswith("NightlyLog_")
    assert run_epoch("2026-10-29", project_root=historical)["daily_log"].endswith("/efospec/index.html")
```

- [x] Run `python -m pytest -q tests/test_night_rollout.py`. Expect fresh dates to use the old path before the switch.
- [x] Switch new and marked flat dates to Task 7. Preserve historical entry points. Document flat products, QC eligibility, timestamps, failure states, preview/apply, the compatibility export and retrieval from history. Keep older commands labelled by layout.
- [x] Run `python -m pytest -q tests/test_{night_rollout,cleanup,nightly,flat_workflow,night_consumers}.py`, then `python -m pytest --cov=efospec --cov-report=term-missing`. Require no failures and at least 85% coverage in the configured environment. Check all changed documentation links.
- [x] Rehearse one explicitly named date at a time in disposable projects under `runs/development/`. Use complete verified inputs for a fresh run and a separate copy of a historical night for report refresh. Never point a rehearsal at live outputs. Verify raw hashes, affected lists, current and archived downloads, HTML count, changelog, unchanged independent outputs and desktop behavior. Compare FITS data, masks, wavelength arrays and uncertainties with the same engine and recipe. Report any missing evidence separately.
- [x] Commit `Enable flat outputs for fresh observing nights` only after the release checks pass. On a failed rehearsal leave default routing unchanged, retain diagnostics and fix the failing task. Never fall back to writing a legacy tree inside a marked flat night.
