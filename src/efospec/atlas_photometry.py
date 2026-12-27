"""Read local ATLAS forced-photometry exports without a service account."""

from collections import Counter, defaultdict
import csv
import hashlib
import math
import re

from .public_photometry import position, separation

REQUIRED = {'mjd', 'ujy', 'dujy', 'f', 'ra', 'dec', 'err', 'obs'}


def parse(content, coords, radius, mode):
    """Check all forced positions, including flagged rows, before accepting a file."""
    columns = None
    rejected = Counter()
    accepted = {}
    for line in content.decode('utf-8-sig').splitlines():
        line = line.strip()
        if not line:
            continue
        fields = line.lstrip('#').lower().split()
        if fields and fields[0] == 'mjd':
            if columns or not REQUIRED <= set(fields) or len(set(fields)) != len(fields):
                raise ValueError('missing, duplicate or repeated ATLAS columns')
            columns = fields
            continue
        if line.startswith('#'):
            continue
        if not columns:
            raise ValueError('missing ATLAS MJD header')
        values = line.split()
        if len(values) != len(columns):
            raise ValueError('inconsistent ATLAS row width')
        row = dict(zip(columns, values))
        try:
            ra, dec = position(row['ra'], row['dec'])
        except ValueError:
            raise ValueError('invalid forced coordinates') from None
        offset = separation(*coords, ra, dec)
        if offset > radius:
            raise ValueError('forced coordinates outside target match radius')
        try:
            mjd, flux, error, flag = (float(row[k]) for k in ('mjd', 'ujy', 'dujy', 'err'))
        except ValueError:
            rejected['invalid number'] += 1
            continue
        obs, band = row['obs'], row['f']
        if flag != 0:
            rejected['fit error'] += 1
        elif band not in ('c', 'o'):
            rejected['unsupported filter'] += 1
        elif not (0 < mjd < 100000 and math.isfinite(flux) and 0 < error < math.inf):
            rejected['invalid time, flux or uncertainty'] += 1
        elif not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.+-]*', obs):
            rejected['invalid observation ID'] += 1
        else:
            try:
                chi = float(row.get('chi/n', 'nan'))
            except ValueError:
                chi = math.nan
            point = dict(
                survey='atlas',
                mode=mode,
                observation_id=obs,
                band=band,
                kind='forced',
                mjd_utc=mjd,
                flux_ujy=flux,
                error_ujy=error,
                ra_deg=ra,
                dec_deg=dec,
                separation_arcsec=offset,
                err=0,
                chi_per_dof=chi if math.isfinite(chi) else None,
            )
            if obs in accepted:
                if point != accepted[obs]:
                    raise ValueError('conflicting measurements for one ATLAS exposure')
                rejected['duplicate'] += 1
            else:
                accepted[obs] = point
    if not columns:
        raise ValueError('missing ATLAS MJD header')
    return list(accepted.values()), dict(rejected)


def nightly_bins(points):
    """Independent statistical errors only. Use EFOSpec's noon-to-noon UTC nights."""
    groups = defaultdict(list)
    for p in points:
        key = (math.floor(p['mjd_utc'] - 0.5), p['mode'], p['band'])
        groups[key].append(p)
    bins = []
    for (day, mode, band), members in sorted(groups.items()):
        # Scale the weights by a common factor to avoid squaring large precisions.
        scale = min(p['error_ujy'] for p in members)
        weights = [(scale / p['error_ujy']) ** 2 for p in members]
        total = math.fsum(weights)

        def mean(key):
            return math.fsum(p[key] * (w / total) for p, w in zip(members, weights))

        bins.append(
            dict(
                survey='atlas',
                mode=mode,
                band=band,
                kind='forced',
                start_mjd_utc=day + 0.5,
                mjd_utc=mean('mjd_utc'),
                flux_ujy=mean('flux_ujy'),
                error_ujy=scale / math.sqrt(total),
                count=len(members),
                observation_ids=' '.join(p['observation_id'] for p in members),
            )
        )
    return bins


def write_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def import_atlas(data, exports, folder, target, coords, radius, bin_nightly):
    """Keep local imports independent of broker availability and failures."""
    tns = re.fullmatch(r'(?:AT|SN)?\s*([12]\d{3}[a-z]+)', target.strip(), re.I)
    stem = tns[1].lower() if tns else target.strip()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.+-]*', stem):
        return
    sources = []
    points = []
    for mode, suffix in [('difference', '.atlas.txt'), ('direct', '.atlas.direct.txt')]:
        path = exports / (stem + suffix)
        if not path.exists() and not path.is_symlink():
            continue
        source = dict(filename=path.name, mode=mode, accepted=0)
        sources.append(source)
        try:
            if path.is_symlink() or not path.is_file():
                raise ValueError('expected a regular file')
            content = path.read_bytes()
            source['sha256'] = hashlib.sha256(content).hexdigest()
            rows, rejected = parse(content, coords, radius, mode)
        except (OSError, UnicodeError):
            source['error'] = 'unreadable text file'
        except ValueError as exc:
            source['error'] = str(exc)
        else:
            points.extend(rows)
            source.update(accepted=len(rows), rejected=rejected)
            if rejected:
                reasons = ', '.join(f'{k}: {v}' for k, v in rejected.items())
                data['warnings'].append(f'ATLAS {mode} rows omitted ({reasons}).')
            if not rows:
                source['error'] = 'no usable c/o measurements'
        if 'error' in source:
            data['warnings'].append(f"ATLAS {mode} withheld: {source['error']}.")
    if not sources:
        return
    data['atlas'] = dict(sources=sources, bin_nightly=bin_nightly)
    if not points:
        return
    points.sort(key=lambda p: p['mjd_utc'])
    data['atlas']['points'] = points
    write_csv(folder / 'atlas.csv', points)
    if bin_nightly:
        bins = nightly_bins(points)
        data['atlas']['bins'] = bins
        write_csv(folder / 'atlas-nightly.csv', bins)


def add_bin_argument(parser):
    parser.add_argument(
        '--atlas-bin-nightly',
        action='store_true',
        help='Plot inverse-variance ATLAS means per band and image type '
        '(noon to noon UTC), keeping individual measurements',
    )
