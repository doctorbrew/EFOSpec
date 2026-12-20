"""One legacy-compatible exporter for automatic and manual EFOSC2 extraction."""
from dataclasses import dataclass
from pathlib import Path
import json

import numpy as np
from astropy import units as u
from astropy.io import fits

from .archive_calibration import sensitivity_factor, rebin_density
from .inventory import sha256


@dataclass(frozen=True)
class PreparedExposure:
    """Fixed input/calibration context; image values are electrons and air Angstroms."""
    frame: dict
    reference_root: Path
    detector: object
    data: np.ndarray
    waveair: np.ndarray
    spatial_origin: int
    raw_y_origin: int
    hint: float
    hint_info: dict
    arc_qa: dict
    sensitivity: Path
    shift: float
    sky_qa: dict
    calibration: dict = None
    processed: dict = None


def export_spectrum(context, engine, identity, output, basename, *, label=None, primary_extraction='optimal'):
    """Write one requested source; retain primary naming and all four flux bands."""
    import pypeit
    from pypeit.specobjs import SpecObjs
    from pypeit.core.wave import vactoair
    from .pypeit_adapter import EFOSpecEFOSC2Spectrograph

    if Path(basename).name != basename or not basename or basename in {'.', '..'}:
        raise ValueError('product basename must be a plain filename')
    output = Path(output)
    filename = basename+'_f.fits'
    if (output/'products'/filename).exists():
        raise FileExistsError('product already exists; choose a fresh revision directory')
    native_calibration = context.calibration is not None
    from .spectral_coverage import (CoveragePolicy, INVALID,
        SCIENCE_WAVE_EXTRAPOLATED, FLAG_DEFINITIONS, project_flags)
    coverage_record=context.calibration.get('coverage_policy') if native_calibration else None
    coverage=CoveragePolicy(**coverage_record) if coverage_record is not None else CoveragePolicy()
    backup_label = (context.calibration.get('backup_label') if native_calibration
                    and context.calibration.get('flux_policy') == 'provisional_offnight_standard' else None)
    if primary_extraction not in {'optimal','boxcar'}:
        raise ValueError('primary extraction must be optimal or boxcar')
    primary = 0 if primary_extraction=='optimal' else 1
    secondary = 1-primary
    provisional = native_calibration and context.calibration.get('wavelength_policy')=='provisional_arc_only'
    if provisional and (context.shift!=0 or context.sky_qa.get('held_out_6363_pass') is not False):
        raise ValueError('provisional arc-only export requires zero shift and an explicit failed sky check')
    joint = engine.get('method') == 'fixed_profile_joint_extraction'
    frame = context.frame
    path = Path(frame['path'])
    h, setup = dict(frame['metadata']), frame['setup']
    if label is not None:
        h['OBJECT'] = label
    reference_root, sensitivity = Path(context.reference_root), Path(context.sensitivity)
    det, data, w = context.detector, context.data, context.waveair
    from .detector_units import gain_e_per_adu, require_matching_response_gain
    count_gain=float(det['gain'][0])
    legacy_gain=not np.isclose(count_gain,gain_e_per_adu(h),rtol=1e-8,atol=0)
    if native_calibration:require_matching_response_gain(sensitivity,count_gain)
    xlo, ymin = context.spatial_origin, context.raw_y_origin
    xhi = xlo+data.shape[1]
    hint, hint_info = context.hint, context.hint_info
    arc_qa, shift, sky_qa = context.arc_qa, context.shift, context.sky_qa
    inst = EFOSpecEFOSC2Spectrograph()
    replay = engine.get('saved_extraction')
    if replay:
        candidates = replay['target']['candidates']
    else:
        result, sky_selection = engine['arrays'], engine['selection']
        candidates = [{'name':s.NAME, 'trimmed_spatial_pixel':float(s.SPAT_PIXPOS+xlo)}
                  for s in engine['found']]
    objects = engine['objects'][identity]
    target_name = objects[0].NAME
    s = objects[0]
    s.DETECTOR = det
    native = output/'native'/('spec1d_'+basename+'.fits')
    subheader = {k:h[k] for k in ('RA','DEC','EXPTIME','DATE-OBS','INSTRUME','MJD-OBS')}
    subheader.update({'TARGET':h['OBJECT'],'PYP_SPEC':inst.name,'PYPELINE':'MultiSlit',
                     'WAVEMED':'vacuum','SPECSYS':'TOPOCENT','EPSTATUS':'EXPERIMENTAL',
                     'EXTRACT':'JOINTFIX' if joint else 'PYPEIT',
                     'GAINEPAD':count_gain,'GAINLEG':bool(legacy_gain)})
    trace_qa=engine.get('trace_geometry',{})
    trace_header={}
    if trace_qa.get('departure_policy')=='warning_only':
        trace_header=dict(TRCDEV=trace_qa['maximum_nonpolynomial_departure_pixels'],
                          TRCWARN=bool(trace_qa['warnings']),TRCPOL='WARNING')
    subheader.update(trace_header)
    if legacy_gain:
        subheader.update(EPSTATUS='PROVISIONAL',FLXVALID=False)
        subheader['HISTORY']='Legacy saved gain convention replayed; electron count scale and noise model need raw reprocessing.'
    if coverage_record is not None:
        subheader.update(EPSTATUS='PROVISIONAL',COVPOL=coverage.wavelength,FLXVALID=False,
                         EXTRBLUE=coverage.extrap_blu,EXTRRED=coverage.extrap_red)
    if sky_qa.get('validation_policy') in {'two-anchor','full-spectrum'}:
        from .native_sky import wavelength_accepted
        subheader.update(WAVEPOL=sky_qa['validation_policy'], WAVEVAL=wavelength_accepted(sky_qa),
                         SKY6363=bool(sky_qa['held_out_6363_pass']))
        subheader['HISTORY']=sky_qa.get('policy','5577/6300 quality and agreement required; 6363 diagnostic only.')
    if provisional:
        subheader.update(EPSTATUS='PROVISIONAL',WAVEVAL=False,FLEXURE='UNVALIDATED')
    if backup_label:
        response = context.calibration['sensitivity']
        from .native_sky import wavelength_accepted
        subheader.update(EPSTATUS='PROVISIONAL', FLXVALID=False, FLXPOL='OFFNIGHT',
                         STDNAME=response['standard_name'], STDNIGHT=response['night'],
                         STDGAP=response['separation_days'],
                         STDWVAL=wavelength_accepted(response['standard_wavelength_status']), COMMENT=backup_label)
    if coverage_record is not None and coverage.wavelength=='detector-review':
        subheader['WAVEVAL']=False
    red_review = native_calibration and setup.get('grism') == 'Gr16' and not provisional
    if red_review:
        from .native_sky import red_flux_eligible
        standard_sky = context.calibration['sensitivity'].get('standard_wavelength_status', {})
        if not red_flux_eligible(sky_qa) or not red_flux_eligible(standard_sky):
            raise ValueError('Gr16 flux needs passing red sky checks on both target and standard')
        subheader.update(EPSTATUS='PROVISIONAL', WAVEVAL=False, FLXVALID=False)
    if replay:
        from shutil import copyfile
        copyfile(replay['native_spec1d'], native)
    else:
        objects.write_to_fits(subheader,str(native),overwrite=False)
    check = SpecObjs.from_fitsfile(str(native))
    if len(check)!=1 or not np.array_equal(check[0].OPT_COUNTS,s.OPT_COUNTS,equal_nan=True):
        raise ValueError('native spectrum did not round-trip')
    diagnostic_path=None
    if 'diagnostic_context' in engine:
        from .pypeit_diagnostics import write_spec2d
        from pypeit.core.wave import airtovac
        diagnostics=engine['diagnostic_context']
        diagnostic_path=write_spec2d(output/'native'/('spec2d_'+basename+'.fits'),
            diagnostics['science'],diagnostics['slits'],airtovac(w*u.AA).value,
            diagnostics['tilts'],result[0],arrays=result,raw_origin=(ymin,99+xlo),
            stage='extracted')
    images_path=output/'native'/(basename+'_images.npz')
    if replay:
        copyfile(replay['images'], images_path)
        diagnostic_path = str(output/'native'/Path(replay['native_spec2d']).name)
        copyfile(replay['native_spec2d'], diagnostic_path)
    else:
        np.savez_compressed(images_path,data=data,
        sky=result[0],object_model=result[1],ivar=result[2],mask=result[3].mask, waveair=w,
        trace=s.TRACE_SPAT,spatial_origin=xlo,raw_y_origin=ymin, **sky_selection,
        **({('processed_'+k):v for k,v in context.processed.items()} if context.processed else {}))
    extinction = (Path(context.calibration['extinction']['path']) if native_calibration
                  else Path(reference_root)/'standard/extinction/extinction_lasilla.dat')
    wave = vactoair(s.OPT_WAVE*u.AA).value
    # Stay inside the fitted reference-line bracket (shifted to this science exposure).
    low, high = np.min(arc_qa['reference_lines'])+shift, np.max(arc_qa['reference_lines'])+shift
    step = 5.5 if setup['grism']=='Gr13' else 4.0
    grid = np.arange(np.ceil(low/step)*step,high-step,step)
    if coverage.wavelength=='detector-review':
        if not np.isfinite(wave).all() or np.any(np.diff(wave)<=0):
            raise ValueError('detector coverage review requires finite increasing native wavelengths')
        grid=np.arange(np.ceil(wave.min()/step)*step,np.floor(wave.max()/step)*step+step/2,step)
    bands, variances, masks, calibration_flags = [],[],[],[]
    for kind in ('OPT','BOX'):
        kw = vactoair(s[kind+'_WAVE']*u.AA).value
        if native_calibration:
            from .native_flux import response_factor
            factor, valid, flags = response_factor(kw,sensitivity,h['EXPTIME'],h['ESO TEL AIRM START'],
                                                   coverage_policy=coverage,return_flags=True)
        else:
            factor, valid = sensitivity_factor(kw,sensitivity,extinction,h['EXPTIME'],
                                              h['ESO TEL AIRM START'],count_gain)
            flags=np.zeros(kw.shape,np.uint16)
        ivar = s[kind+'_COUNTS_IVAR']
        var = np.divide(1,ivar,out=np.full_like(ivar,np.nan),where=ivar>0)
        outside=(kw<low)|(kw>high)
        flags[outside] |= SCIENCE_WAVE_EXTRAPOLATED
        good = valid & s[kind+'_MASK'] & (ivar>0)
        if coverage.wavelength=='arc-bracket':good &= ~outside
        flags[~good] |= INVALID
        flux, variance, mask = rebin_density(kw,s[kind+'_COUNTS']*factor,var*factor**2,good,grid)
        bands.append(flux); variances.append(variance); masks.append(mask)
        calibration_flags.append(project_flags(kw,flags,grid,mask))
        if kind==('OPT' if primary==0 else 'BOX'):
            sky_flux,_,sky_mask = rebin_density(kw,s[kind+'_COUNTS_SKY']*factor,var*factor**2,good,grid)
    products = np.array([bands[primary],bands[secondary],sky_flux,np.sqrt(variances[primary])])[:,None,:]
    header = fits.Header(subheader)
    header['ORIGOBJ']=frame['metadata']['OBJECT']
    header['OBJECT']=h['OBJECT']; header['CRVAL1']=float(grid[0]); header['CRPIX1']=1.
    header['CD1_1']=step; header['CDELT1']=step; header['CTYPE1']='LINEAR'
    header['CUNIT1']='Angstrom'; header['WAVEMED']='air'; header['DC-FLAG']=0
    header['BUNIT']='erg / (s cm2 Angstrom)'; header['GRISM']=setup['grism']
    header['FILTER']=setup['filter'];header['SLIT']=setup['slit'];header['FILETYPE']=22208
    header['ARCFILE']=h['ARCFILE'];header['EXPTIME']=h['EXPTIME'];header['AIRMASS']=h['ESO TEL AIRM START']
    header['PROV1']=h['ARCFILE'];header['TRACE1']=native.name
    header['QUALITY']='Rapid';header['PYPEITV']=pypeit.__version__
    header['SENSFUN']=sensitivity.name;header['ARCREF']=Path(arc_qa['arc']).name
    header.update(trace_header)
    header['WAVSHIFT']=shift;header['FLUXCAL']='NATIVE' if native_calibration else 'ARCHIVE';header['TELLURIC']='NONE'
    if backup_label:
        header['QUALITY']='Provisional'
        header['HISTORY']=backup_label
    other='boxcar' if primary==0 else 'optimal'
    header['EXTRPRI']=primary_extraction.upper()
    header['BANDID1']=primary_extraction+' flux';header['BANDID2']=other+' flux'
    header['BANDID3']='sky flux in '+primary_extraction+' aperture';header['BANDID4']=primary_extraction+' flux uncertainty'
    if provisional:
        header['QUALITY']='Provisional';header['FLXVALID']=False
        header['HISTORY']='Science wavelength validation incomplete or failed. Arc-only wavelengths; no flexure applied.'
        header['HISTORY']='Flux calibration applied provisionally; wavelength systematic error unquantified.'
    if coverage_record is not None:
        header['QUALITY']='Provisional'
        header['HISTORY']='Calibration coverage review; inspect CALIBRATION_FLAGS and companion quality ASCII.'
        header['HISTORY']='Finite flux is not calibration validation; response and wavelength systematics omitted.'
        if coverage.wavelength=='detector-review':header['WAVEVAL']=False
    if red_review:
        header.update(QUALITY='Provisional', WAVEVAL=False, FLXVALID=False)
        header['HISTORY']='Gr16 sky residuals checked. Absolute wavelength and flux unvalidated.'
    center = float(np.nanmedian(s.TRACE_SPAT)+xlo)+1  # IRAF one-based aperture coordinates
    header['APNUM1']=f'1 1 {center-float(s.BOX_R_PIX):.3f} {center+float(s.BOX_R_PIX):.3f}'
    if native_calibration:
        header['HISTORY']='Experimental raw bias/flat/HeAr and observed standard response.'
        header['HISTORY']='No telluric or slit-loss correction. Response uncertainty not propagated.'
    else:
        header['HISTORY']='Experimental archive calibration bridge.'
        header['HISTORY']='No bias/flat/dark/overscan or telluric correction. Not a certified ESO product.'
    header['HISTORY']=('Fixed-profile joint solver; conditional source covariance saved separately.' if joint
                       else 'PypeIt sky, trace, optimal and boxcar extraction.')
    header['HISTORY']='Bin-overlap resampling; inter-wavelength covariance not stored.'
    final = output/'products'/filename
    hdus=[fits.PrimaryHDU(products,header),
                  fits.ImageHDU(np.array([masks[primary],masks[secondary],sky_mask,masks[primary]],dtype=np.uint8),name='VALID')]
    quality_file=None
    if coverage_record is not None:
        projected=np.array([calibration_flags[primary],calibration_flags[secondary],
                            calibration_flags[primary].copy(),calibration_flags[primary]])
        projected[2,~sky_mask] |= INVALID
        flag_header=fits.Header({f'BIT{bit}':text for bit,text in FLAG_DEFINITIONS.items()})
        hdus.append(fits.ImageHDU(projected,header=flag_header,name='CALIBRATION_FLAGS'))
        quality_file=final.with_name(final.stem+'.quality.asci')
        np.savetxt(quality_file,np.column_stack([grid,projected.T]),fmt=['%.8e','%d','%d','%d','%d'],
            header='air_wavelength_A primary_flags secondary_flags sky_flags sigma_flags\n'+
                   '; '.join(f'{bit}={text}' for bit,text in FLAG_DEFINITIONS.items()))
    fits.HDUList(hdus).writeto(final,checksum=True)
    np.savetxt(final.with_suffix('.asci'),np.column_stack([grid,bands[primary]]),fmt='%.8e',
        **({'header':'PROVISIONAL calibration coverage review; pixel flags: '+quality_file.name+
                    '\nair_wavelength_A flux_erg_s-1_cm-2_A-1; calibration systematics not included.'} if quality_file else
           {'header':backup_label+'\nair_wavelength_A flux_erg_s-1_cm-2_A-1; statistical errors exclude off-night response systematics.'} if backup_label else
           {'header':'PROVISIONAL: unshifted arc wavelengths; science wavelength validation incomplete or failed.\nair_wavelength_A flux_erg_s-1_cm-2_A-1; statistical errors exclude wavelength and response systematics.'} if provisional else
           {'header':'Wavelength acceptance: 5577/6300 anchors; 6363 diagnostic only. Absolute flux unvalidated.\nair_wavelength_A flux_erg_s-1_cm-2_A-1'} if sky_qa.get('validation_policy')=='two-anchor' else
           {'header':f"Wavelength acceptance: {sky_qa.get('quality_policy','full-sky-v1')} correlation quality and regional residual checks; {len(sky_qa.get('warnings',[]))} localized warnings. Absolute flux unvalidated.\nair_wavelength_A flux_erg_s-1_cm-2_A-1"} if sky_qa.get('validation_policy')=='full-spectrum' else {}))
    prefix='OPT' if primary==0 else 'BOX'
    snmask = s[prefix+'_MASK'] & (s[prefix+'_COUNTS_IVAR']>0) & (wave>4000)&(wave<8500)
    qa = {'raw':str(path),'raw_sha256':frame['sha256'],'object':h['OBJECT'],
          'role':frame['role'],'grism':setup['grism'],'slit':setup['slit'],
          'date_obs':h['DATE-OBS'],'exptime_s':h['EXPTIME'],
          'arc':arc_qa,'sky_flexure':sky_qa,
          'sensitivity':{'path':str(sensitivity),'sha256':sha256(sensitivity),
                         'mjd':fits.getheader(sensitivity)['MJD-OBS'],
                         'selection':'nearest archived MJD, matching grism/filter; slit ignored as legacy'},
          'extinction':{'path':str(extinction),'sha256':sha256(extinction)},
          'target':{**hint_info,'hint_trimmed_pixel':hint,'candidates':candidates,
                    'selected':target_name,'median_trace_trimmed_pixel':float(np.median(s.TRACE_SPAT)+xlo)},
          'native_spec1d':str(native),'product':str(final),
          'images':str(images_path),'images_sha256':sha256(images_path),
          'processing':{'trim_numpy_yx':[ymin,ymin+data.shape[0],99,950],
                        'spatial_crop_in_trim':[xlo,xhi], 'gain_e_per_adu':count_gain,
                        'gain_convention':'legacy saved count scale' if legacy_gain else 'ESO CONAD or reciprocal GAIN',
                        'read_noise_e':h['ESO DET OUT1 RON'], 'airmass':h['ESO TEL AIRM START'],
                        'bias':False,'flat':False,'overscan':False,'dark':False,'cosmic_ray_premask':False,
                        'spectral_flexure':'two-line sky offset before native extraction',
                        'sky_bspline_spacing':1.0,'findobj_snr_threshold':5.,'findobj_maxnumber':3,
                        'trace_geometry':engine.get('trace_geometry'),
                        'native_counts_unit':'electrons per spectral pixel',
                        'output_step_angstrom':step},
          'median_native_snr_4000_8500':float(np.median(s[prefix+'_COUNTS'][snmask]*np.sqrt(s[prefix+'_COUNTS_IVAR'][snmask]))),
          'valid_flux_fraction':float(np.mean(masks[primary])), 'flux_band_order':[primary_extraction,other,'sky','sigma'],
          'primary_extraction':primary_extraction,
          'output_wavelength_medium':'air','native_wavelength_medium':'vacuum','reference_frame':'topocentric',
          'status':'EXPERIMENTAL','raw_unchanged':sha256(path)==frame['sha256']}
    if provisional:
        qa.update(status='PROVISIONAL',wavelength_validated=False,independent_flux_validation=False,
            wavelength_warning='Science wavelength validation incomplete or failed; unshifted arc wavelengths. Wavelength systematic uncertainty is not quantified.')
    if backup_label:
        from .native_sky import wavelength_accepted
        qa.update(status='PROVISIONAL', flux_policy='provisional_offnight_standard',
                  flux_warning=backup_label, interpretation=backup_label,
                  wavelength_validated=wavelength_accepted(sky_qa), independent_flux_validation=False)
    if diagnostic_path:
        qa['native_spec2d']=diagnostic_path
        qa['native_spec2d_sha256']=sha256(Path(diagnostic_path))
    if native_calibration:
        qa['calibration'] = context.calibration
        qa['sensitivity'] = context.calibration['sensitivity']
        qa['extinction'] = context.calibration['extinction']
        qa['processing'].update(bias=True,flat=True,cosmic_ray_premask=True,
            trim_numpy_yx=[ymin,ymin+data.shape[0],99+xlo,99+xhi],
            variance='PypeIt raw processing propagated variance',
            spectral_flexure=sky_qa.get('policy','unmeasured'))
    if coverage_record is not None:
        qa.update(status='PROVISIONAL',independent_flux_validation=False,
                  calibration_coverage=dict(policy=coverage.record(),quality_ascii=str(quality_file),
                    flag_definitions=FLAG_DEFINITIONS,finite_primary_bins=int(masks[primary].sum()),
                    flagged_primary_bins={text:int(np.sum(masks[primary] & ((projected[0]&bit)!=0)))
                                          for bit,text in FLAG_DEFINITIONS.items()},
                    science_arc_support_air_angstrom=[float(low),float(high)],
                    limitations='Extrapolation systematics are not included in statistical errors.'))
    if coverage_record is not None and coverage.wavelength == 'detector-review':
        qa['wavelength_validated'] = False
        coverage_warning = ('Full detector coverage retained; wavelengths outside the identified arc-line bracket '
                              'are extrapolated and unvalidated. Inspect CALIBRATION_FLAGS and the quality ASCII; '
                              'no response extrapolation is implied by detector coverage.')
        qa['flux_warning'] = ' '.join(filter(None, [qa.get('flux_warning'), coverage_warning]))
    if red_review:
        qa.update(status='PROVISIONAL', wavelength_validated=False, independent_flux_validation=False)
        qa['flux_warning'] = ' '.join(filter(None, [
            'Gr16 provisional flux. Extinction fixed above 9000 Å. Slit losses, centering, fringes and telluric absorption remain uncertain.',
            qa.get('flux_warning')]))
    qa['processing']['sky_policy'] = engine['sky_policy']
    if 'source_selection' in engine:
        qa['target']['selection_policy'] = engine['source_selection']
    if 'background_fit' in engine:
        qa['processing']['background_fit'] = engine['background_fit']
    if not qa['raw_unchanged']:
        raise ValueError('raw input changed during processing')
    (output/'qa'/(basename+'.json')).write_text(json.dumps(qa,indent=2,allow_nan=False)+'\n')
    return qa

