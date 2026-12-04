"""An offline, editable AstroNote draft embedded in each nightly report."""
from datetime import date
from html import escape
from pathlib import Path
import re

from .retained_reductions import attempted, product_paths, raw_key


# User-supplied observing team, followed by the retained 2026-341 roster.
# Replaces Magill, Smith, Angus, Halder and Nicholl in that note's leading block;
# J. Sollerman is included once as Jesper Sollerman. This is a draft baseline,
# not a claim to enumerate all collaboration builders. Keep attribution separate
# from observer/reducer metadata used for spectrum delivery.
AUTHORS = (
    'Yang Hu, Claudia Skoglund, Avinash Singh, Konstantinos Tsalapatas, '
    'Jesper Sollerman (Stockholm Uni.), Anjasha Gangopadhyay (IIA), '
    'S. Srivastav (Oxford), G. Pignata (UT), A. Dutta (NCU), '
    'T. Petrushevska (UNG), M. Gromadzki (Warsaw), R. Lunnan (Stockholm), '
    'R. Santos (ESO), J. Anderson (ESO), T.-W. Chen (NCU), C. Inserra (Cardiff), '
    'E. Kankare (Turku), T. Müller Bravo (Trinity), P. Pessi (Warsaw), '
    'A. Badash, O. Yaron (Weizmann), D. Young (QUB)'
)

TEMPLATE = """Title: ePESSTO+ spectroscopic classification of optical transients

Type: Object/s-Discovery/Classification
Source Group: ePESSTO+
Keywords: Spectroscopy, Transient, Supernova, Optical

Authors: {{AUTHORS}}

Abstract:
{{REDUCED_SAMPLE_SUMMARY}} {{OPTIONAL_NOTABLE_RESULT_OR_UNRESOLVED_OBJECTS}}

Body:
ePESSTO+, the advanced Public ESO Spectroscopic Survey for Transient Objects (Smartt et al. 2015, 2015A&A...579A..40S), reports the following supernova classifications.

{{KEEP_ONLY_THE_FEEDING_SURVEYS_AND_BROKERS_RELEVANT_TO_THE_REPORTED_OBJECTS}}

Targets were supplied by the Pan-STARRS Survey for Transients (Chambers et al. 2016, 2016arXiv161205560C), the ATLAS survey (Smith et al. 2020, 2020PASP..132h5002S), the Zwicky Transient Facility (ZTF; Bellm et al. 2019, 2019PASP..131a8002B), with its data stream processed through the Lasair broker (Williams et al. 2024, 2024RASTI...3..362W) and the ALeRCE broker (Förster et al. 2021, 2021AJ....161..242F), the All Sky Automated Survey for SuperNovae (ASAS-SN; Shappee et al. 2014, 2014ApJ...788...48S), the PMO-Tsinghua Transient Survey (PTSS), the Gravitational-wave Optical Transient Observer survey (GOTO; Steeghs et al. 2022, 2022MNRAS.511.2405S), and the ESA Gaia Photometric Science Alerts Team DPAC.

{{KEEP_ONLY_THE_SETUPS_AND_CLASSIFICATION_PROGRAMS_USED_FOR_THE_REPORTED_OBJECTS}}

Observations were performed on the ESO New Technology Telescope (NTT) at La Silla on the night of {{OBSERVING_NIGHT}}, using EFOSC2 and {{RECORDED_SETUPS}}. Classifications were obtained using SNID (Blondin & Tonry 2007, 2007ApJ...666.1024B), SNID-SAGE (Stoppa & Smartt 2026, 2026MNRAS.549g1066S), GELATO (Harutyunyan et al. 2008, 2008A&A...488..383H), Superfit (Howell et al. 2005, 2005ApJ...634.1190H), and NGSF (Next Generation SuperFit; AstroNote 2022-191; Howell et al. 2005, 2005ApJ...634.1190H).

{{SPECTRA_AVAILABILITY_STATEMENT_AFTER_VERIFYING_WISEREP_AND_TNS_ACCESS}}

The classified objects are listed in the Related Objects table below.

Related Objects (tab-separated; one reviewed object per row):
Catalog\tName\tReported RA\tReported DEC\tReported Obj-Type\tReported Redshift\tHost Name\tHost Redshift\tSource\tPhase (days)\tRemarks
TNS\t{{TNS_NAME_AND_ALIAS}}\t{{RA}}\t{{DEC}}\t{{REVIEWED_TYPE}}\t{{ADOPTED_Z_OR_BLANK}}\t{{HOST_OR_BLANK}}\t{{HOST_Z_OR_BLANK}}\t\t{{PHASE_OR_BLANK}}\t{{REDSHIFT_EVIDENCE_PHASE_REFERENCE_AND_CAVEATS}}
"""

CSS = """
#astronote{margin-top:28px;padding-top:20px;border-top:1px solid #c2cabf}
#astronote label{display:block;margin-bottom:8px}
#astronote textarea{display:block;width:100%;min-width:0;box-sizing:border-box;
 min-height:28rem;resize:vertical;padding:14px;border:1px solid #c2cabf;
 border-radius:5px;background:#fffef9;color:#24342b;font:inherit;line-height:1.55}
#astronote .astronote-actions{display:flex;flex-wrap:wrap;gap:12px;margin:12px 0}
#astronote button{font:inherit;border:1px solid #244d3d;border-radius:5px;
 padding:10px 16px;cursor:pointer;background:#244d3d;color:#fffef9}
#astronote :focus-visible{outline:3px solid #a78d63;outline-offset:3px}
#astronote details{margin-top:14px}#astronote summary{cursor:pointer}
#astronote li{overflow-wrap:anywhere}#astronote-status{min-height:1.5em}
"""

SCRIPT = """
(() => {
  const draft = document.getElementById('astronote-text');
  const status = document.getElementById('astronote-status');
  const copy = document.getElementById('astronote-copy');
  copy.hidden = false;
  copy.addEventListener('click', async () => {
    copy.disabled = true;
    const text = draft.value;
    let copied = false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        copied = true;
      }
    } catch (_) { /* Local/offline reports may not have clipboard permission. */ }
    if (!copied) {
      draft.focus();
      draft.select();
      try { copied = document.execCommand('copy'); } catch (_) { /* Manual copy below. */ }
    }
    status.textContent = copied ? 'AstroNote copied.' :
      'Text selected — press ⌘C or Ctrl+C to copy.';
    copy.disabled = false;
  });
})();
"""

GUIDANCE = """
<details><summary>Drafting notes and reference clauses</summary>
<p>Reorder the six observing-team authors for this night as needed. The remaining
names follow the supplied <a href="https://www.wis-tns.org/astronotes/astronote/2026-341">2026-341</a>
baseline, with Jesper Sollerman included once. Confirm run-specific additions;
this is not a verified complete builder-membership list.</p>
<ul>
<li>The automatic total counts unique reduced SN/AT targets, not exposures or reviewed spectral classes.
SN/AT are catalogue designations; add the reviewed subtype breakdown yourself. Report unresolved spectra separately.
Remove the optional abstract sentence if unnecessary; explain any follow-up request.</li>
<li>The survey and broker paragraph supplies reference options from the collaboration template,
not verified contributors for this night. Keep only the relevant Pan-STARRS, ATLAS, ZTF,
ASAS-SN, PTSS, GOTO and Gaia clauses. Retain Lasair or ALeRCE only when the supplying
broker is established; a survey alias alone does not identify it.
The supplied ALeRCE bibcode gives the publication year 2021, used here consistently.</li>
<li>The classifier paragraph likewise supplies options: SNID, SNID-SAGE, GELATO,
Superfit and NGSF. Keep only programs actually used for the submitted classifications.
A listed program or an automated fit does not certify a reviewed classification.</li>
<li>Grism, filter, slit and detector binning come from the observing log. Setups with
no selected reduced transient spectrum are marked explicitly. Standard-star-only setups
are omitted. No wavelength coverage or resolution is inferred from a grism number.
The date above is the observing-night start date.</li>
<li>Use exact TNS names and transient coordinates. Distinguish adopted redshift
from host redshift; name the catalogue, narrow-line or template evidence in Remarks.
Unknown fields stay blank. Photometric redshifts and uncertain host associations
remain explicitly qualified.</li>
<li>Give the phase reference (maximum, explosion or discovery), filter where relevant,
and rest/observer frame. Do not equate time since discovery with phase from maximum.
Leave the Source column blank unless its meaning in the TNS editor is established.
The tab-separated rows are a drafting aid, not a verified TNS upload format.</li>
<li>A featureless continuum does not establish a subtype or SLSN classification.
For luminosity claims, state the band, photometry and redshift basis. Preserve
uncertainties and the reviewed spectrum's limitations.</li>
<li>State that spectra are available from WISeREP and TNS only after verifying
public access. Once verified, replace the availability placeholder with: “The classification spectra and additional details can be obtained from http://www.pessto.org (via WISeREP) and the IAU Transient Name Server.” Otherwise describe their actual submission status.
Copying this draft does not upload spectra or publish a classification.</li>
</ul>
<p>Style references:
<a href="https://www.wis-tns.org/astronotes/astronote/2026-342">2026-342</a>,
<a href="https://www.wis-tns.org/astronotes/astronote/2026-339">2026-339</a> and
<a href="https://www.wis-tns.org/astronotes/astronote/2026-313">2026-313</a>.
Reviewed through indexed TNS content on 2 December 2026; the live submission
form was not inspected.</p>
</details>
"""


def _target(name):
    match = re.fullmatch(r'(SN|AT)\s*(\d{4}[a-z]+)', str(name).strip(), re.I)
    return (match[1].upper(), match[2].lower()) if match else None


def _setup(frame):
    setup = frame.get('setup', {})
    grism = str(setup.get('grism') or 'grism unrecorded')
    grism = re.sub(r'^Gr#?(\d+)$', r'Grism \1', grism)
    filter_name = str(setup.get('filter') or 'filter unrecorded')
    slit = str(setup.get('slit') or 'slit unrecorded')
    slit = re.sub(r'^slit#?([0-9.]+)$', r'\1 arcsec slit', slit)
    label = f'{grism} / {filter_name} / {slit}'
    if setup.get('binx') and setup.get('biny'):
        label += f" / {setup['binx']} × {setup['biny']} binning"
    return label


def sample_summary(frames, groups):
    """Count saved current products; newer failures suppress earlier successes."""
    science = {f['path']: f for f in frames if f.get('role') == 'science'
               and not f.get('duplicate_of') and _target(f.get('metadata', {}).get('OBJECT'))}
    targets, reduced_setups, seen = {}, set(), set()
    for folder, manifest in groups:
        for result in manifest.get('results', []):
            raw = raw_key(result)
            if raw in seen or raw not in science:
                continue
            product = product_paths(Path(folder), result, 'results')[0]
            if not product.is_file():
                continue
            frame = science[raw]
            prefix, designation = _target(frame['metadata']['OBJECT'])
            # AT/SN aliases of one designation count once; prefer the SN label.
            if targets.get(designation) != 'SN':
                targets[designation] = prefix
            reduced_setups.add(_setup(frame))
        seen.update(attempted(manifest))
    sn = sum(prefix == 'SN' for prefix in targets.values())
    at = len(targets) - sn
    summary = (f'This report presents reduced spectra of {len(targets)} distinct transients '
               f'({sn} SN-designated and {at} AT-designated targets).')
    if not targets:
        summary = 'No reduced SN/AT transient spectra are available in the current report selection.'
    setups = sorted({_setup(frame) for frame in science.values()})
    labels = [setup if setup in reduced_setups else setup +
              ' (no reduced transient spectrum in the current selection)' for setup in setups]
    return summary, '; '.join(labels) if labels else 'no recorded SN/AT science setup'


def render_astronote(night, frames=(), groups=()):
    """Prefill sample totals and recorded setups; leave scientific classes for review."""
    observed = date.fromisoformat(night)
    night_label = f'{observed.year} {observed:%B} {observed.day}'
    summary, setups = sample_summary(frames, groups)
    draft = (TEMPLATE.replace('{{AUTHORS}}', AUTHORS).replace('{{OBSERVING_NIGHT}}', night_label)
             .replace('{{REDUCED_SAMPLE_SUMMARY}}', summary).replace('{{RECORDED_SETUPS}}', setups))
    return (
        '<style>' + CSS + '</style><div id="astronote">'
        '<h3>TNS AstroNote draft</h3>'
        '<p>Edit the draft below, replace the {{placeholders}}, and copy it to TNS. '
        'The date, authors, reduced-target counts and recorded setups are filled in. The survey and classifier paragraphs are reference options, not verified usage; prune them and verify spectrum availability before submission. '
        'Edits stay in this page until you reload or close it. Copy them before leaving.</p>'
        '<label for="astronote-text">AstroNote draft text</label>'
        '<textarea id="astronote-text" rows="24" spellcheck="false" autocomplete="off">'
        + escape(draft) + '</textarea>'
        '<div class="astronote-actions"><button type="button" id="astronote-copy" hidden>'
        'Copy AstroNote</button></div>'
        '<p id="astronote-status" role="status" aria-live="polite"></p>'
        '<noscript>Select the draft text and press ⌘C or Ctrl+C to copy.</noscript>'
        + GUIDANCE + '</div><script>' + SCRIPT + '</script>'
    )
