# Host association and adopted redshift

EFOSpec edits annotations separately from reduction and classification. The
selected reduction's `typing-metadata.json` follows Spectypus's
`efospec-typing-metadata/1` contract. Saved metadata does not change a completed fit.

Run `efospec typing-metadata show runs/2024-11-14` to see the selected
science spectra. A selection spanning multiple reductions returns
`efospec-typing-selection/1` with the originating manifest for each spectrum.
For edits select a unique `--spectrum`. Open the original reduction for a full
document edit or an evidence import.

## TNS discovery dates in classification reports

Spectypus `night` and `run` fetch discovery metadata by default when
`TNS_API_KEY`, `TNS_BOT_ID` and `TNS_BOT_NAME` are exported to their process.
An `unconfigured` lookup means credentials were absent from that process, not
that TNS lacks a discovery date. Keep credentials outside this repository.

Settings in `~/.zshrc` load in interactive zsh sessions. A non-interactive
`zsh -lc` launch does not load that file. Launch classification from the configured
terminal, or use `zsh -ic` with the dedicated Spectypus environment; automated
launchers must explicitly supply the same environment. Do not print the values.

After fixing the launch environment, refresh an existing classification with
`spectypus summarize --output /path/to/saved/classification --refresh-tns`.
This updates display metadata and the report without rerunning classifiers or
reduction. Target days since discovery are observer-frame elapsed days, distinct
from template phases relative to maximum light.

## Fit or skip objects from the nightly HTML

Expand **Spectypus fitting choices** under the observing log. Uncheck private
or unwanted objects, optionally enter a skip reason, then **Save fitting choices**.
Choose `runs/YYYY-MM-DD/efospec` when the browser asks for a folder. This saves
`spectypus-selection.json`; it does not start reduction or classification,
remove spectra from the reduction report, or change sharing permissions.

The **Redshift z** column chooses the fit input independently of **Skip reason**.
Enter a finite, nonnegative z and **Save fitting choices**. Source, reference,
host name, your name and measurement details are optional. No confirmation
checkbox is required. A chosen fit input does not assert an accepted host
association or independently confirmed measurement.

The next `--mode auto` run uses your chosen z for fixed-z fits only. Your value
overrides other supplied redshifts, which remain recorded in the plan, and
persists across fresh reductions of that named object in this night. Blank z
keeps existing metadata/target z, or remains unknown if none exists. Clearing a
saved HTML z removes this override; it does not withdraw desktop acceptance.

New saves use selection schema 2 with `kind: user_input` and require the updated
Spectypus receiver. Old fit/skip-only files still load. Historical explicitly
reviewed measurement records keep their original science-file bindings until
resaved as chosen fit inputs. Optional uncertainty, frame and method remain
under **Measurement details**; no frame conversion is inferred.

If the browser cannot save to a folder, it downloads the JSON. Use the matching folder containing
`spectypus-selection-context.json`. For a new night this is normally
`runs/development/engine-DATE/runs/DATE/efospec/`. Historical nights use
`runs/DATE/efospec/`. Check the context and preserve the previous selection
before replacing `spectypus-selection.json` there. Downloads alone are not applied. For older reports, **Load saved
choices** reads the current JSON first. Direct folder saves reject stale edits
and keep prior snapshots under `spectypus-selection-revisions/`; manual download
replacement requires selecting the current file yourself.

Choices belong to exact object names within this observing night and survive
new reduction revisions. Every spectrum of a skipped object is excluded. Once a
selection exists, new/unlisted object names start unchecked until reviewed.
Without a selection file, Spectypus retains its previous fit-all behavior.
Keep the file at the nightly root; its folder/date binding deliberately rejects
copies to another night or relocated folder. Renamed objects require selection
under their new name; no aliases are guessed.

Use the updated Spectypus receiver:

```sh
spectypus night /path/to/EFOSpec/runs/YYYY-MM-DD/efospec --mode auto
```

It filters the selection before numerical staging, TNS lookups and fitting;
`--mode auto` fixes supplied redshifts and searches freely for other selected
objects. All unchecked is a valid zero-fit run. Previous attempts are retained.
The fit/skip selection is independent of final-log export checkboxes. HTML choices persist across reductions; desktop measurement acceptance below
remains reduction-bound. Existing HTML must be
rebuilt with `python scripts/build_epoch_fieldnotes.py YYYY-MM-DD` to add the
controls; report generation alone never creates an accepted selection.
Verification is recorded in the [9 December integration evidence](../history/spectypus-selection-2026-12-09.md).
The redshift extension is covered by the [HTML redshift checks](../history/spectypus-redshifts-2026-12-09.md).

## Desktop

Open `efospec gui runs/2026-10-28/efospec` and choose **Host & redshift**.

- Select the exact science spectrum. Edit the host, separation in arcseconds,
  redshift, uncertainty, method, reference frame and catalogue reference.
- Candidate galaxies and provenance are editable JSON lists. Keep full catalogue
  records, alternative candidates and measurement references; the closest galaxy
  is never selected or accepted automatically.
- Choose `host_catalogue`, `host_lines`, `narrow_lines` or `transient_spectral`
  for an adopted z. Both host kinds require an accepted host association and
  identical host/adopted z. Use `narrow_lines` for a measured line system whose
  host association remains unresolved.
- **Refresh evidence choices** reads the current host fields and redshift
  evidence list. **Use selected evidence for adopted z** copies the chosen value,
  reference, uncertainty, method and frame into the draft. It clears redshift
  acceptance; review and accept before saving. Unknown details remain blank.
  Host z source kind distinguishes catalogue measurements from host lines.
  Conflicting values remain separate choices; none is ranked or averaged.
- Enter the reviewer identity and explicitly check the host/redshift acceptance
  boxes. Saving an accepted field change requires renewed acceptance. UTC review
  times are recorded separately for host, redshift and metadata edits.
- **Save metadata revision** writes annotations only. **Refresh nightly HTML**
  then renders compact tags below acquisition plots and a bottom verification
  section without running
  reduction, plotting, catalogue queries or classification.
- To withdraw adoption, clear adopted z and change redshift status. To withdraw a
  catalogue host, also withdraw its adopted z or adopt a separately reviewed source.
- Blank uncertainty, frame or method remains unknown; zero redshift is valid.
  Unaccepted redshift measurements belong in the candidate/provenance lists,
  rather than `adopted_redshift`.
- Enter a spectrum URL only for a genuine published product. Without one the
  existing local FITS/ASCII download remains available; no URL is fabricated.

## CLI

```sh
# Inspect without writing (also supplies a full editable document):
efospec typing-metadata show runs/2026-10-28/efospec
# Initialize unreviewed records, preserving the reduction and spectra:
efospec typing-metadata init runs/2026-10-28/efospec --reviewer 'Reviewer identity'
# Example candidate annotation; values below are placeholders, not identifications:
efospec typing-metadata edit runs/2026-10-28/efospec \
  --spectrum EXACT_SPECTRUM.asci --reviewer 'Reviewer identity' \
  --set 'host_status=candidate' --set 'host_name=Reviewed galaxy name' \
  --set 'host_source=Catalogue record/reference' --candidates candidates.json
# Refresh the current dated HTML from saved data:
efospec typing-metadata report runs/2026-10-28/efospec
```

- `--set FIELD=VALUE` accepts a JSON value or plain text; `null` clears an
  optional value. `--accept-host` and `--accept-redshift` explicitly accept the
  selected spectrum's association and adopted z respectively.
- Set `host_redshift`, `host_redshift_uncertainty`, `host_redshift_method`,
  `host_reference_frame`, `host_separation_arcsec`, `adopted_redshift`,
  `adopted_redshift_uncertainty`, `adopted_redshift_kind`,
  `adopted_redshift_source`, `adopted_redshift_method` and
  `adopted_redshift_reference_frame` as applicable.
- `--input edited.json` reads a full document previously emitted by `show`.
  Keep its reduction identity, spectrum identities/hashes and revision ID.
  Accepted changes still need the explicit flags and `--spectrum` selection.
- `--evidence PATH/redshifts.json` imports saved line/catalogue measurements only
  when their parent manifest matches this exact reduction. It retains every NED
  candidate and the complete measurement record without accepting a host or z.
- Changed spectra, mismatched objects, copied older-reduction metadata and stale
  editor revisions fail before saving. An old `redshifts.json` cannot be rebound
  by importing it into a newer reduction.

## Storage and provenance

The optional `redshift_evidence` list contains objects with `redshift`, `kind`
and `source`, plus optional `uncertainty`, `reference_frame`, `method` and `label`.
It retains alternative measurements without adopting them. Importing verified
line evidence adds its explicit nonnegative z as a `narrow_lines` candidate;
diagnostic solutions from a failed search are not promoted. Full measurement
records and catalogue alternatives remain in provenance. A host association still
needs its own review, including when a line measurement is selected.

After saving accepted metadata, explicitly run Spectypus to obtain fixed/free-z
comparisons. Spectypus's editable five-column final log can select sourced z or
retain custom text such as `0.02756(host)`. Its JSON stores the selected evidence;
CSV and copied text preserve the five-column format. Log edits do not change this
metadata or trigger fits. Use the updated Spectypus receiver for `host_lines`;
older receivers reject that newly supported kind.

- `reduction/run.json` and the original FITS/ASCII products are unchanged.
- `reduction/typing-metadata.json` is the current Spectypus export, with the
  reduction SHA256, per-ASCII SHA256, exact object identity, candidate evidence,
  accepted fields and reviewer identity/time.
- `reduction/typing-metadata-revisions/*.json` retains immutable full snapshots;
  the current export is replaced atomically. Concurrent saves are rejected.
- The HTML reads this validated export and shows association evidence once under
  **Potential host galaxies** in Source QC. There is no separate Host verification
  section, metadata download or review-history display. Saved provenance remains
  on disk. AstroNote links, published-template redshifts and AstroNote-based
  corroboration are excluded from the report. Both the observing log and galaxy
  tables separate `z (NED)` from `z (Host Emission)`; a target line system is not
  assigned to unrelated catalogue neighbours.
  Stale metadata stops rendering;
  it is never presented as current.
- Metadata belongs to one selected science spectrum in one reduction. Rescue
  products and older reductions are not silently merged or promoted.
- This implementation binds the absolute manifest path as well as its hash;
  relocation needs a deliberate provenance review, not automatic hash rebinding.

The consumer contract is **“EFOSpec typing metadata”** in the adjacent
Spectypus checkout's `docs/USAGE.md`. Its reader is exercised in the local
2026-10-28 validation; no classification is run.

## Validation on 2026-10-28

- Selected reduction: `nightly/20261110T170405Z-b97078/reduction`.
- Exported four science-spectrum records, all unreviewed. No genuine published
  spectrum URL was recorded in these reduction results, so local downloads remain.
- The saved `QC/host-redshifts-20261109-v4/redshifts.json` belongs to an older
  reduction; import was rejected, and the exclusion reason/reference was retained.
  Its old galaxy/line measurements were not adopted or relabelled as current.
- All 504 protected reduction manifests, products and selection files were
  hash-identical after export and HTML refresh. No real reduction or classification
  ran. Previous opening reports remain in `archive/before-typing-metadata-20261111`.
- Direct checks against Spectypus's implemented reader passed for this export,
  synthetic examples of all three accepted kinds, candidate non-adoption and stale
  metadata rejection. Native macOS Cocoa launch opened all three tabs successfully.
- Retained local evidence: `runs/archive/repository-maintenance-20261127/development-evidence/archive/pre-consolidation-20261127/typing-metadata-validation-2026-10-28/`.

## Proposed cross-matches in the nightly log

On 2026-11-11, fresh NED queries at the named observing-block target coordinates
were compared with public TNS records. These queries are bound to the selected
reduction; the older line-measurement revision remains excluded.

| Target | Preferred cross-match for verification | Evidence / limitation |
| --- | --- | --- |
| AT2026agwm | ESO 339- G 013 | 2.86 arcsec; spectroscopic catalogue z=0.020404 agrees with [ePESSTO+ AstroNote 2026-300](https://www.wis-tns.org/astronotes/astronote/2026-300). |
| SN2026aebl | SDSS J004353.77-040920.1 | 28.75 arcsec; spectroscopic z=0.0232399 is broadly consistent with the [published narrow-line z=0.0224](https://www.wis-tns.org/object/2026aebl). Association remains ambiguous: nearer MCG -01-03-004 has photometric z=0.074716 and is retained for comparison. |
| AT2024afzf | WISEA J073235.28-171815.6 | Positional counterpart only, 0.90 arcsec from the OB position. [ePESSTO+ AstroNote 2025-33](https://www.wis-tns.org/astronotes/astronote/2025-33) describes a likely Galactic transient; no galaxy host assigned. |
| AT2026aeul | WISEA J022243.26-473303.5 | Coincident NED galaxy, 0.20 arcsec; catalogue z unavailable. The published z=0.073 is from transient template matching, not the host. |

- `preferred_crossmatch` retains the chosen record, separation, coordinate basis,
  rationale and caveat. `host_candidates` preserves galaxy alternatives;
  `catalogue_sources` also retains unclassified positional neighbours.
- `redshift_candidates` keeps published narrow-line/template estimates separate
  from `host_redshift` and accepted `adopted_redshift`.
- Tags link to bottom-of-page verification with NED, TNS, supporting reports and
  the PESSTO Marshall portal. Marshall requires login and is a portal link, not
  an invented object URL. Catalogue cards without a saved acquisition plot still
  show the proposal beside their existing unavailable-astrometry notice.
- These are explicit proposals, not automatic nearest-galaxy acceptances.
  No accepted host or adopted redshift was introduced. No reduction or fit ran.
- Query responses, selection script, previous reports and validation are retained
  under `runs/2026-10-28/efospec/QC/typing-crossmatch-20261111/`.
