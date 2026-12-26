"""Install changed service units and restart the services allowed to restart.

Search: restart release services, install changed service units, service restart timeout.
Documentation: pipeline
"""
from clacoto.deploy_ import deploy_service
from clacoto.deploy_ import deploy_service_apply
from clacoto.deploy_ import deploy_ship_release
from clacoto.pipeline_.pipeline import PipelineSkip, PipelineStop


def pipeline_step_restart(run) -> str:
    """Apply the stored service records and restart the services of this release.

    Search: restart release services, install changed service units, service restart timeout.
    """
    if run.skip_steps.get('restart'):
        _ship_load_records(run)
        reason, detail = run.skip_steps['restart']
        raise PipelineSkip(reason, detail)
    if run.dry_run:
        run.records = None
        raise PipelineSkip(
            'dry-run', 'install changed service units and restart services with may_restart')
    _ship_restart_begin(run)
    detail = _ship_restart_step(run)
    deploy_ship_release._ship_after_mark(run.data_dir, run.payload, 'restart')
    if detail is None:
        raise PipelineSkip('not_declared', 'no services declared by the packages')
    return detail


def _ship_stored_records(payload):
    """The stored service records of a release list, or None when none are readable."""
    services = deploy_service._ship_stored_services(payload)
    try:
        return deploy_service._ship_records(services.get('records'))
    except (TypeError, ValueError):
        return None


def _ship_load_records(run, discover=True):
    """Fill `run.records` from the release list, optionally discovering the live ones."""
    records = _ship_stored_records(run.payload)
    if records is None and discover:
        records, _error = deploy_service._ship_service_discover(
            deploy_ship_release._ship_current_python(run.data_dir),
            deploy_ship_release._ship_timeout(run.profile, 'service'), run.log)
    run.records = records


def _ship_restart_begin(run):
    """First thing after the switch: remember the stored records before any restart work."""
    _ship_load_records(run, discover=False)


def _ship_restart_step(run):
    """Run one apply/restart step; return its detail, None when no services are declared."""
    records, error = deploy_service_apply._ship_service_apply(
        run.res, run.log, run.main, run.profile, run.data_dir, run.payload)
    run.records = records
    if error:
        reason = ('service_records_failed' if error.startswith(('service record', 'no environment'))
                  else 'restart_timeout' if 'timed out' in error else 'restart_failed')
        run.res['error'] = error
        raise PipelineStop(error, reason=reason)
    try:
        previous_records = deploy_service._ship_records(
            deploy_service._ship_stored_services(run.payload).get('previous_records'))
    except (TypeError, ValueError):
        previous_records = []
    replaced, removed = deploy_service._ship_units_leaving(records, previous_records)
    if not records and not removed:
        return None
    still = [f'{record.name}.service' for record in records
             if not record.may_restart and not record.schedule]
    restartable = [record for record in records if record.may_restart and not record.schedule]
    timers = [record for record in records if record.schedule]
    detail = f'{len(restartable)} service(s) restarted'
    if timers:
        detail += f'; {len(timers)} timer(s) managed'
    if replaced:
        detail += f'; replaced: {", ".join(replaced)}'
    if removed:
        detail += f'; removed: {", ".join(removed)}'
    if still:
        detail += f'; still old (may not restart): {", ".join(still)}'
    return detail
