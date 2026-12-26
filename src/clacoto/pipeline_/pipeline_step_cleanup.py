"""Cleanup old release environments after the release is green.

Search: cleanup old plugin environments, release cleanup report.
Documentation: pipeline
"""
from clacoto.deploy_ import deploy_ship_release
from clacoto.deploy_.deploy_service_live import _ship_after_release_next
from clacoto.pipeline_.pipeline import PipelineSkip, PipelineStop


def pipeline_step_cleanup(run) -> str:
    """Report old release environments; a cleanup failure never turns a green release red.

    Search: cleanup old release environments, release cleanup skipped.
    """
    if run.pinned_library:
        raise PipelineSkip('pinned_library', 'library pinned by an installed consumer')
    if run.dry_run:
        raise PipelineSkip('dry-run', 'cleanup old release environments')
    run.res['next'] = _ship_after_release_next(run.records or [])
    return _ship_cleanup_generations(run)


def _ship_cleanup_generations(run):
    """Report old generations; keep failures non-fatal, a non-dict report as the old outer answer."""
    try:
        report = deploy_ship_release.claude_plugin_venv_release_cleanup(
            str(run.data_dir), previous=str(run.payload.get('previous') or ''))
    except Exception as bad:                         # noqa: BLE001 — cleanup never turns a green release red
        report = {'ok': False, 'error': str(bad) or type(bad).__name__}
    if not isinstance(report, dict):
        typename = 'NoneType' if report is None else type(report).__name__
        run.cleanup_bad = ('AttributeError', f"'{typename}' object has no attribute 'get'")
        raise PipelineStop(run.cleanup_bad[1], reason='cleanup_failed')
    if report.get('ok') is not True:
        message = f'skipped: {report.get("error") or "unknown"}'
        run.log.write(f'# release cleanup {message}')
        raise PipelineSkip('cleanup_skipped', message)
    old = list(report.get('old') or [])
    sizes = report.get('sizes') if isinstance(report.get('sizes'), dict) else {}
    names = ', '.join(f'{name} ({sizes.get(name, 0)} bytes)' for name in old)
    line = str(report.get('line') or '')
    run.log.write('# release cleanup kept: ' + ', '.join(report.get('kept') or []))
    if old:
        run.log.write('# release cleanup old: ' + names)
        if line:
            run.log.write('# release cleanup: ' + line)
    else:
        run.log.write('# release cleanup: no old plugin environments')
    if old:
        return f'old: {names}; {line}'
    return 'no old plugin environments'
