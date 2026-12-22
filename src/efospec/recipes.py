"""Validated extraction recipes; positions and widths are native image pixels."""
from copy import deepcopy
from dataclasses import dataclass
import math
import re

import numpy as np


@dataclass(frozen=True)
class DetectorWindow:
    """Shape and origin in [spectral, spatial] order, after detector binning."""
    shape: tuple
    origin: tuple

    def __post_init__(self):
        if (len(self.shape) != 2 or len(self.origin) != 2
                or any(type(v) is not int or v < 2 for v in self.shape)
                or any(type(v) is not int or v < 0 for v in self.origin)):
            raise ValueError('invalid detector window')

    def to_local(self, spec, spat):
        return float(spec)-self.origin[0], float(spat)-self.origin[1]

    def to_raw(self, spec, spat):
        return float(spec)+self.origin[0], float(spat)+self.origin[1]


def _fields(value, names, label):
    if not isinstance(value, dict) or set(value) != set(names):
        raise ValueError(f'{label} has missing or unsupported fields')


def _number(value, low, high, label):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or not low <= value <= high):
        raise ValueError(f'{label} must be a finite number in [{low}, {high}]')
    return float(value)


def sky_mask(recipe, window):
    """Select actual global-sky input pixels; source apertures remain excluded.

    Spatial bands span the saved spectral window. Bounds are half-open, in
    native detector pixels. None delegates mask construction to PypeIt.
    """
    if recipe['sky']['mode'] in ('automatic','bounded') or (recipe['sky']['mode']=='pypeit_local' and not recipe['sky']['include']):
        return None
    spatial = np.arange(window.shape[1])+window.origin[1]
    selected = np.zeros(window.shape[1], dtype=bool)
    for low, high in recipe['sky']['include']:
        selected |= (spatial >= low) & (spatial < high)
    for low, high in recipe['sky']['exclude']:
        selected &= ~((spatial >= low) & (spatial < high))
    for obj in recipe['objects']:
        # Protect both the geometric aperture and extended profile wings.
        guard = obj['radius']+.5 if recipe['sky']['mode']=='polynomial' else max(obj['radius'], 3*obj['fwhm'])
        if recipe['sky']['mode']=='pypeit_local':
            guard=max(obj['radius']+.5, 1.5*obj['fwhm'])
        selected &= abs(spatial-obj['spat']) > guard
    selected[[0, -1]] = False
    return np.broadcast_to(selected, window.shape).copy()


def validate_recipe(value, window, expected_inputs):
    """Validate and copy a recipe without silently ignoring edited controls."""
    top_fields=('schema_version', 'engine_version', 'coordinates', 'input_sha256','source_mode','objects','sky')
    if isinstance(value,dict) and 'spatial_padding_pixels' in value:
        top_fields+=('spatial_padding_pixels',)
        if type(value['spatial_padding_pixels']) is not int or not 0<=value['spatial_padding_pixels']<=100:
            raise ValueError('spatial padding must be an integer from 0 to 100 pixels')
    _fields(value, top_fields, 'recipe')
    recipe = deepcopy(value)
    if type(recipe['schema_version']) is not int or recipe['schema_version'] != 1:
        raise ValueError('unsupported recipe schema version')
    if recipe['engine_version'] != '3.0.0':
        raise ValueError('recipe requires PypeIt 3.0.0')
    if recipe['coordinates'] != 'raw_detector_pixels_zero_based':
        raise ValueError('recipe coordinates must be zero-based native detector pixels')
    hashes = recipe['input_sha256']
    if (not isinstance(hashes, dict) or not {'raw', 'images', 'manifest'} <= set(hashes)
            or any(not isinstance(v, str) or not re.fullmatch(r'[0-9a-f]{64}', v)
                   for v in hashes.values()) or hashes != expected_inputs):
        raise ValueError('recipe input hashes do not match this exposure')
    mode, objects = recipe['source_mode'], recipe['objects']
    if mode not in ('automatic', 'manual') or not isinstance(objects, list):
        raise ValueError('invalid source selection mode or objects')
    if mode == 'automatic' and objects:
        raise ValueError('automatic selection cannot silently ignore manual objects')
    if mode == 'manual' and not 1 <= len(objects) <= 2:
        raise ValueError('manual selection requires one or two objects')
    ids = set()
    for obj in objects:
        _fields(obj, ('id', 'label', 'kind', 'spec', 'spat', 'fwhm', 'radius'), 'object')
        identity = obj['id']
        if (not isinstance(identity, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}', identity)
                or identity in ids):
            raise ValueError('object IDs must be unique simple identifiers')
        ids.add(identity)
        if (not isinstance(obj['label'], str)
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 ._+-]{0,59}', obj['label'])):
            raise ValueError('object labels must be plain names, up to 60 characters')
        if obj['kind'] not in ('point', 'galaxy'):
            raise ValueError('object kind must be point or galaxy')
        obj['spec'] = _number(obj['spec'], window.origin[0],
                              window.origin[0]+window.shape[0]-1, 'spectral anchor')
        obj['spat'] = _number(obj['spat'], window.origin[1]+1,
                              window.origin[1]+window.shape[1]-2, 'spatial anchor')
        obj['fwhm'] = _number(obj['fwhm'], 1., 30., 'FWHM in pixels')
        obj['radius'] = _number(obj['radius'], .5, 30., 'boxcar half-width in pixels')
        _, local = window.to_local(obj['spec'], obj['spat'])
        if local-obj['radius'] < 1 or local+obj['radius'] > window.shape[1]-2:
            raise ValueError('object aperture extends outside the saved detector window')
    if objects and objects[0]['id'] != 'primary':
        raise ValueError('the first object must have the stable ID primary')
    if len(objects) == 2 and abs(objects[0]['spat']-objects[1]['spat']) < 5*max(o['fwhm'] for o in objects):
        raise ValueError('two-source mode requires separated traces: at least five FWHM')
    sky = recipe['sky']
    if not isinstance(sky,dict):raise ValueError('sky selection must be an object')
    fields=('mode','include','exclude','degree','sigma_clip') if sky.get('mode') in ('polynomial','pypeit_local') else ('mode','include','exclude')
    if sky.get('mode')=='pypeit_local' and not sky.get('include'):
        fields += ('width_pixels',)
        if 'minimum_width_pixels' in sky:fields+=('minimum_width_pixels',)
    _fields(sky, fields, 'sky selection')
    if sky['mode'] not in ('automatic', 'bounded', 'regions', 'polynomial', 'pypeit_local'):
        raise ValueError('invalid sky selection mode')
    for key in ('include', 'exclude'):
        if not isinstance(sky[key], list) or len(sky[key]) > 32:
            raise ValueError('sky selections must contain at most 32 spatial bands')
        for index, pair in enumerate(sky[key]):
            if not isinstance(pair, (tuple, list)) or len(pair) != 2:
                raise ValueError('each sky band requires lower and upper bounds')
            low, high = [_number(v, window.origin[1], window.origin[1]+window.shape[1],
                                 'sky band') for v in pair]
            if low >= high:
                raise ValueError('sky band bounds must increase')
            sky[key][index] = [low, high]
    if sky['mode'] in ('automatic','bounded') and (sky['include'] or sky['exclude']):
        raise ValueError('automatic sky selection cannot ignore edited background bands')
    if sky['mode']=='bounded' and mode!='automatic':
        raise ValueError('automatic bounded background requires automatic source selection')
    if sky['mode'] in ('regions','polynomial','pypeit_local') and mode != 'manual':
        raise ValueError('selected background requires manual source anchors')
    if sky['mode']=='polynomial':
        if len(objects)!=1:raise ValueError('polynomial background requires one explicitly selected source')
        if not objects[0]['spec'].is_integer():raise ValueError('polynomial background anchor must use an integer detector row')
        if type(sky['degree']) is not int or not 0<=sky['degree']<=3:
            raise ValueError('polynomial degree must be an integer from 0 to 3')
        sky['sigma_clip']=_number(sky['sigma_clip'],3.,8.,'background clipping sigma')
        mask=sky_mask(recipe,window)[0];x=np.arange(window.shape[1])+window.origin[1]
        if min(np.sum(mask&(x<objects[0]['spat'])),np.sum(mask&(x>objects[0]['spat'])))<5:
            raise ValueError('polynomial background needs at least five samples on each side of the aperture')
    if sky['mode']=='pypeit_local':
        if len(objects)!=1:
            raise ValueError('bounded PypeIt background requires one explicit source')
        if type(sky['degree']) is not int or not 1<=sky['degree']<=3:
            raise ValueError('bounded PypeIt background degree must be 1, 2 or 3')
        sky['sigma_clip']=_number(sky['sigma_clip'],3.,8.,'background clipping sigma')
        if sky['include']:
            from .local_sky import validate_bounded_mask
            validate_bounded_mask(sky_mask(recipe,window),
                np.full(window.shape[0],objects[0]['spat']-window.origin[1]),objects[0]['radius'])
        elif type(sky['width_pixels']) is not int or not 5<=sky['width_pixels']<=50:
            raise ValueError('background width must be 5–50 spatial detector pixels per side')
        if 'minimum_width_pixels' in sky and (type(sky['minimum_width_pixels']) is not int
                or not 15<=sky['minimum_width_pixels']<=sky['width_pixels']):
            raise ValueError('adaptive background minimum must be 15 pixels or more, no larger than the requested width')
    minimum = max(8, math.ceil(.21*window.shape[1]))
    if sky['mode'] == 'regions' and np.min(sky_mask(recipe, window).sum(axis=1)) < minimum:
        raise ValueError(f'background selection needs at least {minimum} sky pixels per row (PypeIt sky-fit gate)')
    return recipe


def check_new_bands(regions, objects):
    """Check nominal GUI geometry separately from surviving fit samples."""
    if len(regions) == 2 and objects:
        left, right = sorted(regions)
        if (all(15 <= hi-lo <= 50 for lo,hi in regions)
                and left[1] <= min(obj['spat'] for obj in objects)
                and right[0] > max(obj['spat'] for obj in objects)):
            return
    raise ValueError('Choose two 15–50 pixel bands, one on each side of the source.')
