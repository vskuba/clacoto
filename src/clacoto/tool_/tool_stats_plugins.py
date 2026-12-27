"""The installed add-on inventory for the stats model: versions, release moments, service states.

Search: installed add-on stats, plugin services state, add-on release time, meta.plugins.
Documentation: tool_stats_engine

The base never names an add-on. The list comes from the standard `clacoto.extensions`
entry-point group (`clacoto_extensions_installed`), the service declarations from the
`clacoto.services` group (`systemd_service_record_discover`), and their states from ONE
`systemctl --user show` call covering every declared unit (`systemd_status_units_get`).
The release moment is the latest live switch of the installed version in the journal or in
the release lists the release pipeline writes. Every lookup is failure-soft: a missing
systemd, a broken metadata backend or an unreadable release record yields an unknown state
or a null moment, never an exception.
"""
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from clacoto.clacoto.clacoto_extensions import clacoto_extensions_installed
from clacoto.clacoto.clacoto_journal import clacoto_journal_load
from clacoto_tools.systemd_.systemd_service_record import systemd_service_record_discover

try:
    from clacoto_tools.systemd_.systemd_status import systemd_status_units_get
except ImportError:  # an older clacoto-tools has no combined reader; states stay unknown
    systemd_status_units_get = None

# The ceiling of the one combined systemd poll, in seconds.
TOOL_STATS_PLUGINS_TIMEOUT = 5.0


def tool_stats_plugins_collect(now: float = 0.0, journal_path: str = '',
                               data_dir: str = '', runner=None) -> list:
    """The `meta.plugins` list: installed add-ons sorted by id with versions and services.

    Search: meta plugins list, installed add-ons and service states, add-on release moments.

    Args:
        now: "now" in unix seconds; 0 — the current time. Also the `checked` moment.
        journal_path: the unified event journal file for tests; empty — the default layout.
        data_dir: a plugin data directory holding `releases/` for tests; empty — resolve the
            core data directory and the machine's plugin data directories.
        runner: a replacement for `subprocess.run` used by the one systemd poll; tests inject a
            recording fake and never call the real systemctl.

    Returns:
        list[dict]: sorted by `id`; each row carries `{id, version, released, checked,
        services}` and each service `{name, kind, state, since}`. `released` is the latest
        unix second the installed version was made live, or None; `checked` is `now`;
        `state` is running/waiting/stopped/failed/unknown; `since` is the last state change
        in unix seconds or None.
    """
    now = float(now or time.time())
    try:
        raw_addons = clacoto_extensions_installed()
    except Exception:  # noqa: BLE001 — a broken metadata backend lists no add-ons
        raw_addons = []
    addons = []
    seen = set()
    for row in raw_addons or []:
        if not isinstance(row, dict):
            continue
        addon_id = str(row.get('id') or '').strip()
        if not addon_id or addon_id in seen:
            continue
        seen.add(addon_id)
        addons.append({'id': addon_id, 'version': str(row.get('version') or '')})
    addons.sort(key=lambda row: row['id'])
    if not addons:
        return []

    owners = {}
    try:
        discovered = systemd_service_record_discover(with_owners=True)
        if isinstance(discovered, dict):
            owners = discovered.get('owners') or {}
    except TypeError:
        try:
            systemd_service_record_discover()
        except Exception:  # noqa: BLE001 — a broken service registry means no services
            pass
    except Exception:  # noqa: BLE001 — a broken service registry means no services
        owners = {}

    specs = []
    for addon in addons:
        for record in owners.get(addon['id']) or []:
            name = str(getattr(record, 'name', '') or '').strip()
            if not name:
                continue
            specs.append((addon['id'], name, 'service', f'{name}.service'))
            if str(getattr(record, 'schedule', '') or '').strip():
                specs.append((addon['id'], name, 'timer', f'{name}.timer'))

    units = []
    for _addon_id, _name, _kind, unit in specs:
        if unit not in units:
            units.append(unit)
    states = {}
    if units and callable(systemd_status_units_get):
        try:
            states = systemd_status_units_get(
                units, user=True, timeout=TOOL_STATS_PLUGINS_TIMEOUT, runner=runner) or {}
        except Exception:  # noqa: BLE001 — a broken poll leaves every unit unknown
            states = {}

    releases = _tool_stats_plugin_release_moments(addons, journal_path, data_dir)
    by_addon = {addon['id']: [] for addon in addons}
    for addon_id, name, kind, unit in specs:
        state, since = _tool_stats_plugin_service_state(states.get(unit))
        by_addon[addon_id].append({'name': name, 'kind': kind,
                                   'state': state, 'since': since})
    plugins = []
    for addon in addons:
        plugins.append({'id': addon['id'], 'version': addon['version'],
                        'released': releases.get(addon['id']),
                        'checked': now,
                        'services': by_addon.get(addon['id']) or []})
    return plugins


def _tool_stats_plugin_service_state(row) -> tuple:
    """Map a systemd row to the contract state and its unix-since moment."""
    if not isinstance(row, dict):
        return 'unknown', None
    if row.get('code') not in (0, None):
        return 'unknown', None
    load = str(row.get('load') or '')
    if load in ('not-found', 'masked', 'error'):
        return 'unknown', None
    active = str(row.get('state') or 'unknown')
    sub = str(row.get('sub') or 'unknown')
    if active in ('', 'unknown'):
        return 'unknown', None
    since = row.get('since')
    try:
        since = float(since) if since is not None else None
    except (TypeError, ValueError):
        since = None
    if active == 'failed' or sub == 'failed':
        return 'failed', since
    if active == 'active':
        if sub == 'waiting':
            return 'waiting', since
        if sub in ('exited', 'dead'):
            return 'stopped', since
        return 'running', since
    if active in ('activating', 'reloading'):
        return 'waiting', since
    if active in ('inactive', 'deactivating', 'maintenance'):
        return 'stopped', since
    return 'unknown', None


def _tool_stats_plugin_release_moments(addons, journal_path: str = '',
                                       data_dir: str = '') -> dict:
    """Latest unix second each installed version was made live, from journal or release lists."""
    versions = {row['id']: row['version'] for row in addons}
    moments = {}

    def offer(addon_id: str, version: str, when) -> None:
        if addon_id not in versions or versions[addon_id] != str(version or ''):
            return
        stamp = _tool_stats_plugin_time(when)
        if stamp is None:
            return
        if addon_id not in moments or stamp > moments[addon_id]:
            moments[addon_id] = stamp

    try:
        rows = clacoto_journal_load(journal_path, kind='deploy.release')
    except Exception:  # noqa: BLE001 — no journal, no release record
        rows = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        payload = row.get('payload') if isinstance(row.get('payload'), dict) else {}
        if payload.get('action') != 'switch' or payload.get('result') != 'live':
            continue
        offer(str(payload.get('package') or ''), str(payload.get('version_to') or ''),
              row.get('t'))

    for directory in _tool_stats_plugin_release_dirs(data_dir):
        try:
            files = sorted(directory.iterdir())
        except OSError:
            continue
        for path in files:
            if not path.is_file() or path.suffix != '.json':
                continue
            try:
                record = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if not isinstance(record, dict):
                continue
            packages = record.get('packages')
            if not isinstance(packages, list):
                continue
            matched = []
            for package in packages:
                if not isinstance(package, dict):
                    continue
                addon_id = str(package.get('name') or '')
                version = str(package.get('version') or '')
                if addon_id in versions and versions[addon_id] == version:
                    matched.append(addon_id)
            if not matched:
                continue
            when = _tool_stats_plugin_release_record_time(record)
            if when is None:
                continue
            for addon_id in matched:
                offer(addon_id, versions[addon_id], when)
    return moments


def _tool_stats_plugin_release_record_time(record: dict):
    """The live moment of a release list record: its latest live journal entry, else created."""
    journal = record.get('journal')
    live = []
    if isinstance(journal, list):
        for entry in journal:
            if not isinstance(entry, dict) or entry.get('result') != 'live':
                continue
            when = _tool_stats_plugin_time(entry.get('at') or entry.get('t'))
            if when is not None:
                live.append(when)
    if live:
        return max(live)
    if str(record.get('result') or '') == 'live':
        return _tool_stats_plugin_time(
            record.get('created') or record.get('created_at')
            or record.get('at') or record.get('t'))
    return None


def _tool_stats_plugin_time(value):
    """A unix second or ISO timestamp as unix seconds; empty or unreadable is None."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    text = str(value or '').strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        pass
    iso = text[:-1] + '+00:00' if text.endswith('Z') else text
    try:
        parsed = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _tool_stats_plugin_release_dirs(data_dir: str = '') -> list:
    """The release-list directories: the explicit one, or the core plus plugin data dirs."""
    candidates = []
    if str(data_dir or '').strip():
        candidates.append(Path(str(data_dir)).expanduser() / 'releases')
    else:
        env_data = str(os.environ.get('CLAUDE_PLUGIN_DATA') or '').strip()
        if env_data:
            candidates.append(Path(env_data).expanduser() / 'releases')
        try:
            from clacoto.deploy_.deploy_ship_release import (  # noqa: PLC0415
                DEPLOY_SHIP_RELEASE_DIR, _ship_data_dir)
            candidates.append(Path(_ship_data_dir()) / DEPLOY_SHIP_RELEASE_DIR)
        except Exception:  # noqa: BLE001 — no release helper, still scan plugin data dirs
            pass
        home = Path(os.environ.get('CLAUDE_CONFIG_DIR')
                    or (Path.home() / '.claude')).expanduser()
        plugins_data = home / 'plugins' / 'data'
        try:
            children = sorted(plugins_data.iterdir())
        except OSError:
            children = []
        for child in children:
            try:
                if child.is_dir():
                    candidates.append(child / 'releases')
            except OSError:
                continue
    out, seen = [], set()
    for candidate in candidates:
        try:
            key = str(candidate.expanduser().resolve())
        except OSError:
            key = str(candidate)
        if key in seen:
            continue
        try:
            if not candidate.is_dir():
                continue
        except OSError:
            continue
        seen.add(key)
        out.append(candidate)
    return out
