"""
The report facade: the ONE public module a dashboard-style extension uses to read the report
model and run the report page's actions.

Search: public report model api, report action api fixed table, dashboard base seam,
report model schema version, page actions named functions, step chain as plain text facade.
Documentation: clacoto_report

The base owns the data (`clacoto.tool_.tool_stats` collects the versioned model,
`clacoto.tool_.tool_usage_memory` writes the memory records, `tool_recipe_save` saves a
candidate); an extension that renders the report page or offers its buttons uses THIS module
and nothing else from the base's internals. The rule is `docs/rule/ecosystem_versioning.md` §1: what an
extension imports is frozen here (`CLACOTO_API_NAMES`), so the internals behind it stay free
to move. The page itself is discovered through the `clacoto.stats_renderer` group
(`clacoto_stats_renderer`) — the other half of the seam, in the base's direction.

Model reads answer the versioned model `{version, meta, days, sections}` (the version moves
only with a layout-meaningful change; `clacoto_report_schema_version()` says what this base
emits). Acquisition follows `cct stats` exactly: a filtered request collects fresh, the
default machine-wide shape answers from the stable cache (recompute when stale or `refresh`).

Actions are the FIXED action API: named functions, one per page button, plus a dispatch by
explicit table (`clacoto_report_action`) — never `getattr` on a composed name. Every action
answers the same dict shape `{ok, message, path}` (the usage apply adds `added`/`confident`/
`redundant`), failure-soft: a stumble answers `{ok: False, message}` instead of raising, so a
page click can never crash the caller's server.

    PYTHONPATH=src:. python -m clacoto.clacoto.clacoto_report            # the surface summary
"""

# The action names `clacoto_report_action` dispatches; the table below maps each to one
# named function. Adding an action means adding both — no composed-name lookup exists.
CLACOTO_REPORT_ACTIONS = ('recipe.save', 'recipe.dismiss', 'usage.apply',
                          'memory.forget', 'memory.edit', 'slots.set',
                          'decision.decide')


def clacoto_report_model(refresh: bool = False, interval: str = '', since: str = '',
                         until: str = '', project: str = '', root: str = '', days: int = 0,
                         show_queries: bool = True) -> dict:
    """The report model for a request — the base's own acquisition, no rules duplicated.

    Search: public stats model for the dashboard, cached or fresh report model api

    A filtered request (`project`, `root`, `days`, `show_queries=False`, `all`, a window past
    the horizon) keeps the fresh-collect path and never touches the machine-wide cache; the
    default machine-wide shape answers from the cache (recompute when stale or `refresh`).

    Args:
        refresh: force a recompute of the machine-wide model (ignore the fresh cache).
        interval: `today`, `Nd`, `all` or `custom`; empty — the base's default.
        since, until: the custom range bounds (`YYYY-MM-DD`).
        project, root: narrow the collection to one project / root.
        days: a legacy exact window; 0 — derive it from the interval.
        show_queries: False reduces query texts to top words (the shareable page).

    Returns:
        dict: the versioned model `{version, meta, days, sections}`.
    """
    from clacoto.tool_.tool_stats import _tool_stats_acquire   # noqa: PLC0415 — the facade reads the core
    model, _filtered, _interval = _tool_stats_acquire(
        refresh=refresh, interval=interval, since=since, until=until,
        project=project, root=root, days=days, show_queries=show_queries)
    return model


def clacoto_report_model_cached() -> dict | None:
    """The stable machine-wide model as cached; None when absent, stale or of another version.

    Search: cached report model public api, report model version guard
    """
    from clacoto.tool_.tool_stats import tool_stats_cached_model  # noqa: PLC0415 — the facade reads the core
    return tool_stats_cached_model()


def clacoto_report_refresh(interval: str = '', since: str = '', until: str = '',
                           now: float = 0.0) -> dict:
    """Recollect the machine-wide model and write the stable outputs; the lock is the base's.

    Search: public report refresh api, refresh stats cache from the dashboard
    """
    from clacoto.tool_.tool_stats import tool_stats_refresh   # noqa: PLC0415 — the facade reads the core
    return tool_stats_refresh(interval=interval, since=since, until=until, now=now)



def clacoto_report_jobs() -> dict:
    """The fresh `meta.jobs` map straight from the job store, without rebuilding the model.

    Search: fresh jobs list for dashboard, live job cards, job stats without full report
    """
    from clacoto.job_.job_stats import job_stats_collect  # noqa: PLC0415 — the facade reads the core
    return job_stats_collect()


def clacoto_report_tokens() -> list:
    """The fresh `meta.tokens` list straight from the token store, without rebuilding the model.

    Search: fresh tokens list for dashboard, live token rows, token stats without full report
    """
    from clacoto.token_.token_stats import token_stats_collect  # noqa: PLC0415 — the facade reads the core
    return token_stats_collect()

def clacoto_report_schema_version() -> int:
    """The report-model schema version this base emits; the reader guards on it.

    Search: report model schema version public api, reader version guard
    """
    from clacoto.tool_.tool_stats import TOOL_STATS_MODEL_VERSION  # noqa: PLC0415 — lazy on purpose
    return TOOL_STATS_MODEL_VERSION


def clacoto_report_summary(model: dict, interval: str = '', project: str = '',
                           since: str = '', until: str = '') -> str:
    """The KPI lines with deltas for a model and an interval — the base's terminal summary.

    Search: public kpi summary lines api, terminal summary for the dashboard
    """
    from clacoto.tool_.tool_stats import tool_stats_summary   # noqa: PLC0415 — the facade reads the core
    return tool_stats_summary(model, interval, project=project, since=since, until=until)


def clacoto_report_chain_plain(steps: list) -> str:
    """The recipe's step chain as plain text — the one renderer-safe chain line.

    Search: step chain as plain markdown text, choice marks without colour, render the chain as text

    Args:
        steps: the recipe's steps; empty or None — the em dash, as the report itself prints.

    Returns:
        str: «step text» and the choice marks without colour, joined with '; '.
    """
    from clacoto.tool_.tool_stats import _tool_stats_chain_plain  # noqa: PLC0415 — the facade reads the core
    return _tool_stats_chain_plain(steps)


def clacoto_report_step_parts(step):
    """One step as its marks `(kind, text)` — the renderer colours them, plain text joins them.

    Search: step marks show hook, plain step text without hooks floor, one step as parts
    """
    from clacoto.tool_.tool_stats import _tool_stats_step_parts   # noqa: PLC0415 — the facade reads the core
    return _tool_stats_step_parts(step)


def clacoto_report_reports_dir() -> str:
    """The reports folder the base keeps its stable outputs in (project `.clacoto/report`,
    the `TOOL_STATS_REPORTS_DIR` override, or the per-project cache folder).

    Search: public reports folder api, where the stable report pages live

    Frozen in `CLACOTO_API_NAMES`: an extension reads the reports folder through this name,
    never through the core writer behind it.
    """
    from clacoto.tool_.tool_stats import tool_stats_reports_dir  # noqa: PLC0415 — the facade reads the core
    return tool_stats_reports_dir()


def clacoto_report_default_interval() -> str:
    """The interval a page selects when nobody asked for one (`30d` today).

    Search: public default interval api, page interval fallback
    """
    from clacoto.tool_.tool_stats import TOOL_STATS_DEFAULT_INTERVAL  # noqa: PLC0415 — lazy on purpose
    return TOOL_STATS_DEFAULT_INTERVAL


def clacoto_report_page_refresh_s() -> int:
    """The page self-read period, seconds (the meta-refresh the layout embeds).

    Search: public page refresh period api, meta refresh seconds

    The settings store answers for the knob (key `report.refresh_s`): the env
    `CLACOTO_STATS_REFRESH` over the stored setting over the documented default 900. Each
    reader owns its zero of the shared env: the stats spawner reads `0` as the explicit off
    switch, a page self-reads only on a positive period — a zero reaches the caller as `0`
    and the layout that embeds the meta tag skips it. An env value that does not parse reads
    as the default; the stored setting cannot be a half number — the store refused it at the
    write. The stats-cache constant stays the fallback for a store that is not there.
    """
    from clacoto_tools.config_.config_setting import config_setting_get  # noqa: PLC0415 — the store
    return int(config_setting_get('report.refresh_s'))


def clacoto_report_sections_contract() -> int:
    """The report-section registration contract version this base reads.

    Search: report section contract version public api
    """
    from clacoto.clacoto.clacoto_stats_sections import (  # noqa: PLC0415 — the section contract
        CLACOTO_STATS_SECTIONS_CONTRACT)
    return CLACOTO_STATS_SECTIONS_CONTRACT


def clacoto_report_sections() -> list:
    """The installed extension section registrations, discovered failure-soft.

    Search: public section registrations api, discovered extension sections
    """
    from clacoto.clacoto.clacoto_stats_sections import clacoto_stats_sections  # noqa: PLC0415
    return clacoto_stats_sections()


def clacoto_report_sections_group_default() -> str:
    """The default menu group a section registration lands in.

    Search: section default menu group api
    """
    from clacoto.clacoto.clacoto_stats_sections import (  # noqa: PLC0415 — the section contract
        CLACOTO_STATS_SECTIONS_GROUP_DEFAULT)
    return CLACOTO_STATS_SECTIONS_GROUP_DEFAULT


def clacoto_report_sections_order_default() -> int:
    """The default sort order of a section registration inside its group.

    Search: section default sort order api
    """
    from clacoto.clacoto.clacoto_stats_sections import (  # noqa: PLC0415 — the section contract
        CLACOTO_STATS_SECTIONS_ORDER_DEFAULT)
    return CLACOTO_STATS_SECTIONS_ORDER_DEFAULT


def clacoto_report_sections_collect(window: dict, registrations: list | None = None) -> list:
    """The extension report sections collected for a window, each degraded to one line on its own.

    Search: public section collect api, extension sections for a window
    """
    from clacoto.clacoto.clacoto_stats_sections import clacoto_stats_sections_collect  # noqa: PLC0415
    return clacoto_stats_sections_collect(window, registrations)


# ── the fixed action API: one named function per page button, a table for dispatch ────────────

def clacoto_report_live_example(days: int = 30, now: float | None = None,
                                journal: list | None = None) -> dict:
    """The real project-tool loop as a live-example chain (About section 1).

    Search: live example chain facade, real tool loop for about, terminal frames chain.

    Args:
        days: the window to load when no journal is passed.
        now: the captured-at epoch; omitted — current time.
        journal: journal envelopes; omitted — the base loader.

    Returns:
        The live-example model (`ok`, `captured`, `query`, `steps`, `reconstructed`, …).
    """
    from clacoto.tool_.tool_live_example import tool_live_example_chain  # noqa: PLC0415 — the facade reads the core
    return tool_live_example_chain(journal=journal, now=now, days=days)


def clacoto_report_result_cases(days: int = 30, now: float | None = None,
                                  journal: list | None = None) -> dict:
    """Every search-result display as terminal-frame cases (About reference).

    Search: search results facade, search terminal reference cases, every search display.

    Args:
        days: the window to load when no journal is passed.
        now: the captured-at epoch; omitted — current time.
        journal: journal envelopes; omitted — the base loader.

    Returns:
        The search-results model (`ok`, `captured`, `cases`).
    """
    from clacoto.tool_.tool_search_results import tool_search_results_cases  # noqa: PLC0415 — the facade reads the core
    return tool_search_results_cases(journal=journal, now=now, days=days)


def clacoto_report_recipe_save(cid: str, project: str = '') -> dict:
    """Save a recipe candidate by id — the base saver's `--candidate` path, in-process.

    Search: public recipe candidate save api, recipe apply action

    Returns:
        dict: the saver's own `{ok, message, path}`; `ok: False` names the reason (no such
        candidate, a dead cache, the search already finds the chain).
    """
    from clacoto.tool_.recipe.tool_recipe_save import (  # noqa: PLC0415 — the saver, at call time
        _tool_recipe_candidates_cli)
    return _report_cli_answer(_tool_recipe_candidates_cli, cid, project)


def clacoto_report_recipe_dismiss(cid: str, project: str = '') -> dict:
    """Record a recipe candidate as not needed — the base saver's `--dismiss` path, in-process.

    Search: public recipe dismiss api, recipe not-needed action
    """
    from clacoto.tool_.recipe.tool_recipe_save import (  # noqa: PLC0415 — the saver, at call time
        _tool_recipe_dismiss_cli)
    return _report_cli_answer(_tool_recipe_dismiss_cli, cid, project)


def clacoto_report_usage_apply(cid: str) -> dict:
    """Apply a search-memory improve proposal by decision id — the `cct usage --apply` path.

    Search: public usage apply api, resolve decision by id and apply

    Loads the live journal events, folds the base decisions, finds the one carrying `cid` and
    applies it through `tool_usage_memory_apply`. Failure-soft: an absent decision or any
    stumble answers `{ok: False, message}`.

    Returns:
        dict: `{ok, message, path, added, confident, redundant}`.
    """
    from clacoto.tool_.tool_usage import (  # noqa: PLC0415 — the base's own modules, at call time
        tool_usage_event_live, tool_usage_load)
    from clacoto.tool_.tool_usage_decisions import (tool_usage_decisions,
                                                    tool_usage_decisions_find,
                                                    tool_usage_decisions_member_view,
                                                    tool_usage_decisions_state_load,
                                                    tool_usage_decisions_signals)
    from clacoto.tool_.tool_usage_memory import tool_usage_memory_apply
    cid = str(cid or '').strip()
    if not cid:
        return {'ok': False, 'message': 'no decision id', 'path': ''}
    try:
        events = [e for e in tool_usage_load('', 0, '') if tool_usage_event_live(e)]
        report = tool_usage_decisions(events, [], tool_usage_decisions_signals(),
                                      tool_usage_decisions_state_load(),
                                      light=False, days=0, scope='all-projects')
        decision = tool_usage_decisions_find(report, cid)
        if decision is None or (decision.get('status') and decision.get('status') != 'new'):
            return {'ok': False, 'message': f'no active decision {cid}', 'path': ''}
        result = tool_usage_memory_apply(tool_usage_decisions_member_view(decision, cid))
        return {'ok': bool(result.get('ok')),
                'message': result.get('text') or result.get('error') or '',
                'path': result.get('path') or '', 'added': result.get('added') or [],
                'confident': bool(result.get('confident')),
                'redundant': bool(result.get('redundant'))}
    except Exception as error:                            # noqa: BLE001 — the action answers, never raises
        return {'ok': False, 'message': f'the apply did not run: {error}', 'path': ''}


def clacoto_report_memory_forget(intent: str, root=None) -> dict:
    """Drop a search-outcome memory record by its intent id; its local state goes with it.

    Search: public memory forget api, drop outcome record by intent id
    """
    from clacoto.tool_.tool_usage_memory import tool_usage_memory_forget  # noqa: PLC0415 — at call time
    return _report_dict(tool_usage_memory_forget(intent, root=root))


def clacoto_report_memory_edit(intent: str, outcome: str = '', root=None) -> dict:
    """Replace a memory record's Outcome phrase (through the record lint); the id stays.

    Search: public memory edit api, replace outcome phrase by intent id
    """
    from clacoto.tool_.tool_usage_memory import tool_usage_memory_edit  # noqa: PLC0415 — at call time
    return _report_dict(tool_usage_memory_edit(intent, outcome, root=root))


def clacoto_report_slots_set(n, who: str = 'dashboard') -> dict:
    """Persist the machine-wide cap on concurrent full-suite runs (the Tests page control).

    Search: public slots cap api, dashboard slots button to base setter, set full-suite slots,
    machine-wide slot number facade.

    The write, the bounds (1..cores) and the change are the budget module's own
    (`tests_budget_slots_set`), which now stores the cap as the `tests.slots` setting of the one
    settings store, journals it as the slots doorway's `tests.slots.set` event (kept one release
    for released plugin copies; the store facade writes `setting.set`) and mirrors the legacy
    `slots.json` for those copies; this facade fixes `who` and keeps
    the answer shape — `{ok, message, path}` plus the `old`/`new` effective caps, the `stored`
    number and `shadowed` (an env override still in force), like the usage apply's flags.
    """
    from clacoto_tools.tests_.tests_budget import tests_budget_slots_set  # noqa: PLC0415 — at call time
    result = tests_budget_slots_set(n, who=who)
    out = _report_dict(result)
    for key in ('old', 'new', 'stored', 'shadowed'):
        out[key] = result.get(key)
    return out


def clacoto_report_decision_decide(cid: str, action: str) -> dict:
    """Settle one usage decision (`accept|reject|later|done`) from a page button.

    Search: public decision decide api, accept reject later done a usage decision, answer at once

    Looks the id up in the stored report model (the machine-wide model served as `/model.json`:
    the Retro section's all-project report and every project-scope report); when the row is
    there, settles from it directly and rewrites that stored model from the state file, so the
    page answers at once and a refresh shows the settled row. Only when the id is absent (or
    there is no stored model, or a row is too old to carry the task fields) does it build the
    report the old way. An accept carries the ready task text so the page can copy it;
    failure-soft like every action.
    """
    import time

    from clacoto.tool_.tool_stats import (tool_stats_model_decisions_settle,
                                          tool_stats_model_stored)
    from clacoto.tool_.tool_stats_retro import tool_stats_retro_decision_stored
    from clacoto.tool_.tool_usage_decisions import (tool_usage_decisions_complete,
                                                    tool_usage_decisions_decide,
                                                    tool_usage_decisions_find,
                                                    tool_usage_decisions_state_path)
    cid = str(cid or '').strip()
    op = str(action or '').strip().lower()
    if not cid:
        return {'ok': False, 'message': 'no decision id', 'id': '', 'action': op,
                'task': '', 'path': ''}
    if op not in ('accept', 'reject', 'later', 'done'):
        return {'ok': False, 'message': 'action must be accept, reject, later or done',
                'id': cid, 'action': op, 'task': '', 'path': ''}
    try:
        now = time.time()
        stored_model, report = None, None
        try:
            stored_model = tool_stats_model_stored()
        except Exception:                                 # noqa: BLE001 — fall back to the old build
            stored_model = None
        if stored_model is not None:
            try:
                stored_report, row = tool_stats_retro_decision_stored(stored_model, cid)
                if row is not None and not tool_usage_decisions_complete(row):
                    report = stored_report
            except Exception:                             # noqa: BLE001 — fall back to the old build
                report = None
        if report is None:
            from clacoto.tool_.tool_usage import (  # noqa: PLC0415 — the base's own modules, at call time
                tool_usage_event_live, tool_usage_event_project, tool_usage_load)
            from clacoto.tool_.tool_usage_decisions import (tool_usage_decisions,
                                                            tool_usage_decisions_inventory,
                                                            tool_usage_decisions_state_load,
                                                            tool_usage_decisions_signals)
            events = [e for e in tool_usage_load('', 0, '') if tool_usage_event_live(e)]
            inventory = tool_usage_decisions_inventory()
            signals = tool_usage_decisions_signals()
            state = tool_usage_decisions_state_load()
            reports = [tool_usage_decisions(events, inventory, signals, state, light=False, days=0,
                                            scope='all-projects')]
            if tool_usage_decisions_find(reports[0], cid) is None:
                # A project-scoped report can hold own-evidence rows the all-project view does not;
                # look in the scopes the journal names, never a second engine.
                for project in sorted({tool_usage_event_project(e) for e in events} - {''}):
                    scoped = [e for e in events if tool_usage_event_project(e) == project]
                    reports.append(tool_usage_decisions(
                        scoped, inventory, signals, state, light=False, days=0, scope='project',
                        projects={project}))
                    if tool_usage_decisions_find(reports[-1], cid) is not None:
                        break
            report = next((r for r in reports
                           if tool_usage_decisions_find(r, cid) is not None), reports[0])
        result = tool_usage_decisions_decide(cid, op, report=report, now=now)
        if not result.get('ok'):
            return {'ok': False, 'message': str(result.get('error') or 'the decision did not settle'),
                    'id': cid, 'action': op, 'task': '', 'path': str(tool_usage_decisions_state_path())}
        if stored_model is not None:
            try:
                tool_stats_model_decisions_settle(state=result.get('state'), now=now,
                                                  model=stored_model)
            except Exception:                             # noqa: BLE001 — state already saved; answer stands
                pass
        return {'ok': True, 'message': 'accepted' if op == 'accept' else op,
                'id': cid, 'action': op, 'task': result.get('task') or '',
                'path': str(tool_usage_decisions_state_path())}
    except Exception as error:                            # noqa: BLE001 — the action answers, never raises
        return {'ok': False, 'message': f'the decision did not settle: {error}', 'id': cid,
                'action': op, 'task': '', 'path': ''}

def clacoto_report_actions() -> tuple:
    """The action names `clacoto_report_action` knows.

    Search: report action names api, the fixed action list
    """
    return CLACOTO_REPORT_ACTIONS


def clacoto_report_action(name: str, cid: str = '', text: str = '') -> dict:
    """Run one page action by name through the explicit table; never a composed-name lookup.

    Search: report action dispatch table, dashboard action api by name

    Args:
        name: one of `CLACOTO_REPORT_ACTIONS`.
        cid: the id the button carries (candidate / decision / memory-record; for `slots.set`,
            the requested number of slots).
        text: the new Outcome phrase for `memory.edit`; ignored elsewhere.

    Returns:
        dict: the action's `{ok, message, path}` (usage apply adds its flags); an unknown
        name answers `{ok: False, message}`.
    """
    handler = _ACTIONS.get(str(name or ''))
    if handler is None:
        return {'ok': False, 'message': f'unknown action: {name!r} — one of '
                                        f'{", ".join(CLACOTO_REPORT_ACTIONS)}'}
    return handler(cid, text)


# The table: each name maps to a lambda naming one function — no string is composed into a
# lookup, and an unknown name cannot reach `getattr` on anything.
_ACTIONS = {
    'recipe.save': lambda cid, text='': clacoto_report_recipe_save(cid),
    'recipe.dismiss': lambda cid, text='': clacoto_report_recipe_dismiss(cid),
    'usage.apply': lambda cid, text='': clacoto_report_usage_apply(cid),
    'memory.forget': lambda cid, text='': clacoto_report_memory_forget(cid),
    'memory.edit': lambda cid, text='': clacoto_report_memory_edit(cid, text),
    'slots.set': lambda cid, text='': clacoto_report_slots_set(cid or text),
    'decision.decide': lambda cid, text='': clacoto_report_decision_decide(cid, text),
}


def _report_cli_answer(run, cid: str, project: str) -> dict:
    """Run one saver CLI path in-process and answer its own JSON line as a dict.

    The saver prints human lines first and its JSON answer last; capturing stdout and taking
    the last JSON object is exactly what reading the subprocess's stdout did, so the answer is
    identical — without a second interpreter.
    """
    import contextlib                                          # noqa: PLC0415 — the capture window
    import io                                                  # noqa: PLC0415
    import json                                                # noqa: PLC0415
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            run(str(cid or '').strip().lower(), project or '')
    except Exception as error:                            # noqa: BLE001 — the action answers, never raises
        return {'ok': False, 'message': f'the base saver did not run: {error}'}
    for line in reversed(buf.getvalue().splitlines()):
        line = line.strip()
        if line.startswith('{'):
            try:
                out = json.loads(line)
            except ValueError:
                continue
            if isinstance(out, dict):
                return {'ok': bool(out.get('ok')), 'message': out.get('message', ''),
                        'path': out.get('path', '')}
    return {'ok': False, 'message': 'the base saver answered no JSON'}


def _report_dict(result) -> dict:
    """A base function's answer as the fixed `{ok, message, path}` shape."""
    if not isinstance(result, dict):
        return {'ok': False, 'message': 'the base answered no dict', 'path': ''}
    return {'ok': bool(result.get('ok')), 'message': result.get('message', ''),
            'path': result.get('path', '')}


def _main(argv) -> int:
    """CLI: print the public surface (functions do the work; this only inspects it)."""
    print(f'report facade: schema {clacoto_report_schema_version()}, '
          f'actions {", ".join(CLACOTO_REPORT_ACTIONS)}')
    print(f'  reports dir: {clacoto_report_reports_dir()}')
    print(f'  default interval: {clacoto_report_default_interval()}, '
          f'page refresh: {clacoto_report_page_refresh_s()} s')
    print(f'  sections contract: {clacoto_report_sections_contract()}')
    return 0


if __name__ == '__main__':
    import sys
    raise SystemExit(_main(sys.argv[1:]))
