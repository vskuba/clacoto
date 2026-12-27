"""The installed add-on inventory for the stats model: versions, release moments, service states.

Search: installed add-on stats, plugin services state, add-on release time, meta.plugins.
Documentation: tool_stats_engine

The base never names an add-on. The list comes from the `clacoto.extensions` entry-point group
(`clacoto_extensions_installed`), the service declarations from the `clacoto.services` group
(`systemd_service_record_discover`), their states from ONE `systemctl --user show` call over
every declared unit (`systemd_status_units_get`). Every release of the core switches all add-ons
again, so the release moment is the FIRST live switch to the installed version in the journal.
"""
import time

from clacoto.clacoto.clacoto_extensions import clacoto_extensions_installed
from clacoto.clacoto.clacoto_journal import clacoto_journal_load

# The ceiling of the one combined systemd poll, in seconds.
TOOL_STATS_PLUGINS_TIMEOUT = 5.0

# What systemd calls a state -> what the page calls it; any other word is `unknown`.
_STATES = {'active': 'running', 'activating': 'waiting', 'reloading': 'waiting',
           'inactive': 'stopped', 'deactivating': 'stopped', 'failed': 'failed'}
_SUB_STATES = {'waiting': 'waiting', 'exited': 'stopped'}


def tool_stats_plugins_collect(now: float = 0.0, journal_path: str = '', runner=None) -> list:
    """The `meta.plugins` list: installed add-ons sorted by id with versions and services.

    Search: meta plugins list, installed add-ons and service states, add-on release moments.

    Args:
        now: the `checked` moment in unix seconds; 0 — the current time.
        journal_path: the event journal file for tests; empty — the default one.
        runner: a replacement for `subprocess.run` of the one systemd poll, for tests.

    Returns:
        list[dict]: `{id, version, released, checked, services, releases}`; `released` is the unix
        second the installed version first became live, or None; each service is `{name, kind,
        state, since}`, state one of running/waiting/stopped/failed/unknown; `releases` are
        `{version, t}`, newest first: every version the journal remembers going live.
    """
    from clacoto_tools.systemd_.systemd_service_record import systemd_service_record_discover
    from clacoto_tools.systemd_.systemd_status import systemd_status_units_get

    now = float(now or time.time())
    addons = clacoto_extensions_installed()
    owners = systemd_service_record_discover(with_owners=True)['owners'] if addons else {}
    units = {addon['id']: [(record.name, kind) for record in owners.get(addon['id'], [])
                           for kind in ('service', 'timer') if kind == 'service' or record.schedule]
             for addon in addons}
    names = [f'{name}.{kind}' for rows in units.values() for name, kind in rows]
    states = systemd_status_units_get(names, user=True, timeout=TOOL_STATS_PLUGINS_TIMEOUT, runner=runner)
    released = _plugins_released(journal_path)
    return [{'id': addon['id'], 'version': addon['version'],
             'released': released.get((addon['id'], addon['version'])), 'checked': now,
             'services': [{'name': name, 'kind': kind, **_plugins_state(states[f'{name}.{kind}'])}
                          for name, kind in units[addon['id']]],
             'releases': [{'version': version, 't': t} for t, version in sorted(
                 ((t, version) for (package, version), t in released.items() if package == addon['id']),
                 reverse=True)]}
            for addon in addons]


def _plugins_state(unit: dict) -> dict:
    """One unit as the page shows it; a unit which systemd does not know has no moment either."""
    state = _STATES.get(unit['state'], 'unknown') if unit['load'] == 'loaded' else 'unknown'
    if state == 'running':
        state = _SUB_STATES.get(unit['sub'], state)
    return {'state': state, 'since': unit['since'] if state != 'unknown' else None}


def _plugins_released(journal_path: str) -> dict:
    """The first live switch of every (add-on, version) the journal still remembers."""
    first = {}
    for row in clacoto_journal_load(journal_path, kind='deploy.release'):
        fact = row.get('payload') or {}
        if fact.get('action') == 'switch' and fact.get('result') == 'live':
            key = (fact.get('package'), fact.get('version_to'))
            first[key] = min(first.get(key, row['t']), row['t'])
    return first
