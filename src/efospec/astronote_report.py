"""An offline, editable AstroNote draft embedded in each nightly report."""
from datetime import date
from html import escape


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
This report includes classifications of {{CLASSIFICATION_COUNTS}}. {{OPTIONAL_NOTABLE_RESULT_OR_UNRESOLVED_OBJECTS}}

Body:
ePESSTO+, the advanced Public ESO Spectroscopic Survey for Transient Objects (Smartt et al. 2015, 2015A&A...579A..40S), reports the following transient classifications.

Targets were supplied by {{TARGET_PROVIDERS_AND_REFERENCES}}.

Observations were performed on the ESO New Technology Telescope (NTT) at La Silla on the night of {{OBSERVING_NIGHT}}, using EFOSC2 and {{GRISM_AND_VERIFIED_SETUP}}. Classifications were obtained using {{CLASSIFICATION_METHOD_AND_REFERENCES}}.

{{DATA_AVAILABILITY_SENTENCE}}

The objects and their classification details are listed in the Related Objects table below.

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
<li>Count reviewed objects, not exposures. Report unresolved spectra separately.
Remove the optional abstract sentence if unnecessary; explain any follow-up request.</li>
<li>Credit only the actual providers: ZTF (Bellm et al. 2019, 2019PASP..131a8002B);
Lasair (Williams et al. 2024, 2024RASTI...3..362W); GOTO (Steeghs et al. 2022,
2022MNRAS.511.2405S); ATLAS (Smith et al. 2020, 2020PASP..132h5002S);
ALeRCE (Förster et al. 2021, 2021AJ....161..242F).
A survey alias alone does not identify the supplying broker.</li>
<li>Use the actual classifier: SNID (Blondin &amp; Tonry 2007, 2007ApJ...666.1024B),
SNID-SAGE (Stoppa &amp; Smartt 2026, 2026MNRAS.549g1066S), or both if both were used.
Do not infer the classifier from a pipeline wrapper.</li>
<li>The source note's setup was Grism 13 (3985–9315 Å, approximately 18 Å
resolution). Check the night's grism, slit and useful coverage before using it.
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
public access. Otherwise describe their actual submission status.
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


def render_astronote(night):
    """Prefill only the observing night and supplied authors, never science claims."""
    observed = date.fromisoformat(night)
    night_label = f'{observed.year} {observed:%B} {observed.day}'
    draft = TEMPLATE.replace('{{AUTHORS}}', AUTHORS).replace('{{OBSERVING_NIGHT}}', night_label)
    return (
        '<style>' + CSS + '</style><div id="astronote">'
        '<h3>TNS AstroNote draft</h3>'
        '<p>Edit the draft below, replace the {{placeholders}}, and copy it to TNS. '
        'The observing date and author list are filled in; scientific results need review. '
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
