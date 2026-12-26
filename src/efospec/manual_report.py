"""Bundle the project's reduction manuals with a dated nightly report."""
from pathlib import Path
from .inventory import sha256


MANUALS = (
    ('manual_pessto.html', 'Reduction manual — all workflows (HTML)'),
    ('docs/references/pessto/PESSTO-Handbook-V1.39.pdf', 'PESSTO Handbook v1.39 (PDF)'),
    ('docs/references/pessto/ePESSTO_NTT_pipeline_user_manual_draft.pdf',
     'ePESSTO NTT pipeline user manual — draft (PDF)'),
)


def reduction_manuals(page, revision, project):
    """Snapshot available manuals by content hash; never replace older copies."""
    from .epoch_report import _text
    rows = []
    for relative, label in MANUALS:
        source = Path(project)/relative
        # A flat worker owns the revision but has no checkout of its own.
        # Only the public HTML manual may fall back to the installed sources.
        if (relative == 'manual_pessto.html' and not source.is_file()
                and getattr(page, 'generation', None)):
            source = Path(__file__).resolve().parents[2]/relative
        if not source.is_file():
            rows.append('<li>'+_text(label)+' — not installed in this project.</li>')
            continue
        digest = sha256(source)
        destination = revision/'documentation'/digest/source.name
        destination.resolve().relative_to(page.root)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            if sha256(destination) != digest:
                raise ValueError('saved reduction manual changed: '+source.name)
        else:
            payload = source.read_bytes()
            from hashlib import sha256 as hash_bytes
            if hash_bytes(payload).hexdigest() != digest:
                raise ValueError('reduction manual changed while copying: '+source.name)
            with destination.open('xb') as stream:
                stream.write(payload)
        rows.append('<li>'+page.download(destination, label)+'</li>')
    return ('<h3 id="reduction-manuals">Reduction manuals</h3>'
            '<ul>'+''.join(rows)+'</ul>')
