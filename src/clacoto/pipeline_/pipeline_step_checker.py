"""Check the new release environment before the switch.

Search: check release environment, package checks, service snapshot check.
Documentation: pipeline
"""
from clacoto.pipeline_ import pipeline_switch_time
from pathlib import Path
from clacoto.deploy_ import deploy_package_checks
from clacoto.deploy_ import deploy_service
from clacoto.deploy_ import deploy_service_live
from clacoto.deploy_ import deploy_service_snapshot
from clacoto.deploy_ import deploy_ship_release
from clacoto.deploy_.deploy_ship_release import (
    DEPLOY_SHIP_RELEASE_DIR,
    _ship_current_python,
    _ship_read_release,
    _ship_timeout,
)
from clacoto.pipeline_.pipeline import PipelineSkip, PipelineStop


def pipeline_step_checker(run) -> str:
    """Check the built environment, installed launchers, package commands and unit snapshot.

    Search: check release environment, package checks, service snapshot check.
    """
    if run.skip_steps.get('check'):
        reason, detail = run.skip_steps['check']
        raise PipelineSkip(reason, detail)
    if run.dry_run:
        raise PipelineSkip('dry-run', f'check new environment for {run.payload["stamp"]}')
    return _ship_check_step(run)


def _ship_check_step(run):
    """Run the release checks and write the services snapshot into the release list."""
    started = pipeline_switch_time.pipeline_switch_time_monotonic()
    error, records = deploy_service_live._ship_check_environment(
        run.env_python, run.payload, run.profile, run.main, run.log)
    if not error:
        error = deploy_service_live._ship_installed_launcher_check(
            run.env_python, run.claude_home, run.profile, run.log)
    if not error:
        error = deploy_service._ship_dropin_check(records)
    package_result = {'error': '', 'checks': [], 'data': [], 'no_baseline': [], 'sec': 0.0}
    if not error:
        old_python = _ship_current_python(run.data_dir)
        if not Path(old_python).is_file():
            old_python = ''
        package_result = deploy_package_checks.deploy_package_checks_step(
            run.env_python, old_python, run.main, _ship_timeout(run.profile, 'check'), run.log)
        error = package_result.get('error') or ''
    if error:
        deploy_ship_release._ship_release_mark(run.data_dir, run.payload, 'failed', error)
        run.res['error'] = error
        run.res['release'].update(result='failed')
        raise PipelineStop(error, reason='check_failed')
    # A snapshot is taken in every run that has not switched yet: a run killed after the
    # check and a unit edited by hand in between must not roll back to the older day.
    previous_stamp = deploy_ship_release._ship_current_stamp(run.data_dir)
    previous_records = []
    if previous_stamp:
        previous = _ship_read_release(
            Path(run.data_dir) / DEPLOY_SHIP_RELEASE_DIR / f'{previous_stamp}.json')
        prev_services = previous.get('services') if isinstance(previous, dict) else None
        if isinstance(prev_services, dict):
            previous_records = [one for one in prev_services.get('records') or []
                                if isinstance(one, dict)]
    units = []
    for record in records:
        units.extend([f'{record.name}.service', f'{record.name}.timer'])
    for one in previous_records:
        name = str(one.get('name') or '')
        if name:
            units.extend([f'{name}.service', f'{name}.timer'])
    for record in records:
        units.extend(record.replaces)
    snapshot, snapshot_error = deploy_service_snapshot._ship_service_snapshot(
        units, run.main, run.log, _ship_timeout(run.profile, 'service'),
        masked_units={f'{record.name}.service' for record in records}
        | {f'{record.name}.timer' for record in records if record.schedule})
    if snapshot_error:
        deploy_ship_release._ship_release_mark(run.data_dir, run.payload, 'failed', snapshot_error)
        run.res['error'] = snapshot_error
        run.res['release'].update(result='failed')
        raise PipelineStop(snapshot_error, reason='check_failed')
    run.payload['services'] = {
        'records': [deploy_service._ship_record_payload(record) for record in records],
        'previous_records': previous_records,
        'snapshot': snapshot,
    }
    deploy_ship_release._ship_release_mark(run.data_dir, run.payload, 'checked', '')
    run.records = records
    return deploy_service_live._ship_check_detail(run.env_python, records, package_result)
