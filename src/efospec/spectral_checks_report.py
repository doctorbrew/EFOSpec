"""Read-only spectral diagnostics matched to the displayed spectrum bytes."""
import json
from pathlib import Path
from html import escape
from .inventory import sha256
from .plot_views import plot_attrs


def spectral_check_cards(page, run, retained=()):
    products={}
    for saved in [run, *(r for _,r in retained)]:
        for row in saved.get('results', []):
            if row.get('product'):
                products[str(Path(row['product']).resolve())]=row.get('object')
    selected={}
    for path in sorted((page.root/'diagnostics').glob('telluric-*/result.json')):
        # Incomplete writes and older unregistered experiments are not published.
        if not path.with_suffix('.sha256').is_file():
            continue
        result=json.loads(path.read_text())
        if result.get('night')!=page.night or result.get('kind')!='telluric':
            continue
        matches=set(result.get('input_sha256',{})) & products.keys()
        if not matches:
            continue
        if sha256(path)!=path.with_suffix('.sha256').read_text().strip():
            raise ValueError('spectral check result changed')
        for name in matches:
            if products[name]!=result.get('object'):
                raise ValueError('spectral check object differs from displayed product')
        for name,digest in result['input_sha256'].items():
            if sha256(Path(name))!=digest:
                raise ValueError('spectral check input changed')
        recipe=path.with_name('recipe.json')
        if sha256(recipe)!=result['recipe_sha256']:
            raise ValueError('spectral check recipe changed')
        for name in matches:
            selected[name]=(path,result)
    cards=[]
    for _,(path,result) in sorted(selected.items()):
        rows=[]
        for band in result['bands']:
            value=(f"{band['delta_angstrom']:+.3f} +/- {band['sigma_angstrom']:.3f} Angstrom (formal)"
                   if 'delta_angstrom' in band else band.get('reason',band['status']))
            rows.append('<li>'+escape(band['band']+': '+value)+'</li>')
        cards.append(f'<article class="exposure" {plot_attrs(result["object"], "qc")}><h3>'+escape(result['object'])+' / Telluric wavelength check</h3>'
            '<p class="qc-status-bad">'+escape(result['status'].replace('_',' '))+'</p>'
            '<p>No wavelength correction applied. Atmospheric-template and resolution systematics are not included in formal errors.</p>'
            '<ul>'+''.join(rows)+'</ul><p>'+page.download(path,'Diagnostic JSON')+' · '
            +page.download(path.with_name('recipe.json'),'Replay recipe')+'</p></article>')
    return ''.join(cards)


def cosmic_check_cards(page, run, retained=()):
    cards=[];seen=set()
    for index,saved in enumerate([run, *(r for _,r in retained)]):
        retained_raws={r.get('raw',r.get('path')) for group in ('results','review_counts','errors','skipped')
                       for r in saved.get(group,[])}
        for row in saved.get('counts', [])+saved.get('review_counts', []):
            record=row.get('cosmic_evidence')
            if not record or record['raw'] in seen or (index and record['raw'] not in retained_raws):
                continue
            seen.add(record['raw'])
            mask=Path(record['mask_file']).resolve();mask.relative_to(page.root.resolve())
            if sha256(mask)!=record['mask_sha256']:
                raise ValueError('cosmic-ray mask changed')
            path=mask.with_suffix('.json')
            if json.loads(path.read_text())!=record:
                raise ValueError('cosmic-ray evidence changed')
            cards.append(f'<details class="qc-unvalidated" {plot_attrs(row["object"], "qc")}>'
                '<summary>'+escape(row['object'])+' / Cosmic-ray mask · '+escape(Path(record['raw']).name)
                +' · '+str(record['flagged_pixels'])+' / '+str(record['total_pixels'])+' flagged · under review</summary>'
                '<p>Flagged before source finding. Cosmic-ray identification awaits scientific acceptance.</p>'
                '<p>'+page.download(path,'Mask details (JSON)')+' · '+page.download(mask,'Mask and detector arrays')+'</p></details>')
    return ''.join(cards)
