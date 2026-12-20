"""Bounded arc-identification retries and persistent evidence, never relaxed gates."""
import json
from pathlib import Path
import numpy as np


class WavelengthAmbiguityError(ValueError):
    """Competing identifications require review, not another automatic attempt."""


def identify_with_recovery(spectrum, grism, output, *, primary=None, template=None, **kwargs):
    """Try physical consensus and, for unfiltered Gr11, isolated references on failure.

    Template input is a verified (fit, spectrum) pair. Invalid templates and
    ambiguous identifications stop immediately. Every accepted fit passes the
    existing physical, coverage and held-out gates; no thresholds are loosened.
    Raw-only callers never read an archive template.
    """
    from .native_wavelength import fit_raw_arc_spectrum, reidentify_raw_arc, validate_solution
    from .inventory import sha256
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    spectrum = np.asarray(spectrum, dtype=float)
    arrays = {'spectrum': spectrum}
    if template is not None:
        arrays['template_spectrum'] = np.asarray(template[1], dtype=float)
        arrays['template_wave_vacuum'] = np.asarray(template[0].wave_soln)
        arrays['template_pixels'] = np.asarray(template[0].pixel_fit)
        arrays['template_reference_vacuum'] = np.asarray(template[0].wave_fit)
    np.savez_compressed(output/'spectrum.npz', **arrays)
    record = dict(schema_version=1, grism=grism, filter=kwargs.get('filter_name','Free'),
                  medium='vacuum', unit='Angstrom', status='failed', attempts=[],
                  arrays_sha256=sha256(output/'spectrum.npz'),
                  independent_science_validation=False, settings=kwargs)
    fit = None
    try:
        if template is not None:
            # This is deliberately outside the retry loop: never hide an invalid seed.
            validate_solution(template[0], grism, filter_name=kwargs.get('filter_name','Free'))
            methods = [('native_template_reidentify', lambda: reidentify_raw_arc(
                spectrum, grism, template[0], template[1], **kwargs))]
        elif primary is not None:
            methods = [(primary.__name__ if hasattr(primary,'__name__') else 'primary',
                        lambda: primary(spectrum, grism, **kwargs))]
        else:
            methods = []
        methods.append(('bounded_physical_line_consensus',
                        lambda: fit_raw_arc_spectrum(spectrum, grism, **kwargs)))
        if (grism == 'Gr11' and kwargs.get('filter_name', 'Free') == 'Free'
                and template is None and 'fwhm' in kwargs):
            methods.append(('isolated_physical_line_consensus',
                            lambda: fit_raw_arc_spectrum(spectrum, grism, isolated_only=True, **kwargs)))
        for index, (method, execute) in enumerate(methods):
            attempt = dict(method=method, status='failed')
            record['attempts'].append(attempt)
            try:
                candidate, qa = execute()
                acceptance = validate_solution(candidate, grism,
                    filter_name=kwargs.get('filter_name','Free'))
            except ValueError as exc:
                attempt['error'] = str(exc)
                if isinstance(exc, WavelengthAmbiguityError) or index == len(methods)-1:
                    raise
                continue
            fit = candidate
            attempt.update(status='accepted', acceptance=acceptance)
            record.update(status='accepted', recovered=index > 0, selected_method=method)
            qa.update(shared_acceptance=acceptance,
                      reference_lines_vacuum=acceptance['reference_vacuum_angstrom'],
                      recovery=dict(attempts=record['attempts'], recovered=index > 0,
                                    diagnostic_file=str(output/'identification.json')))
            return fit, qa
    except Exception as exc:
        record['error'] = str(exc)
        raise
    finally:
        # Save useful evidence even if identification or figure rendering fails.
        path = output/'identification.json'
        path.write_text(json.dumps(record, indent=2, allow_nan=False)+'\n')
        try:
            from .arc_diagnostics import plot_native_arc
            record['figures'] = plot_native_arc(spectrum, fit, record, output)
        except Exception as exc:
            record['plot_error'] = str(exc)
            if record['status'] == 'accepted':
                record['status'] = 'diagnostic_failed'
                raise
        finally:
            path.write_text(json.dumps(record, indent=2, allow_nan=False)+'\n')
