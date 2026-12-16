"""The whole picture for the project tools over N days in one shot: CLI and hook command.

Gathers into one dictionary what was run, how searches ended, which recipes were shown
and saved, and what was not found — from three journals (`~/.cache/tool_usage/usage.jsonl`,
the `tool_find_journal` recipe journal, the `tool_missing` miss registry) and the `tool_catalog`
catalog. The report prints to the terminal (markdown), to an HTML file (single layout `tool_.tool_report`,
own CSS, no external libraries) or to PDF (Chrome print from `pdf_.pdf_`). The same picture is
available from Claude Code as the hook command `/tool-stats` without a single model token — see
`claude_/hook/claude_hook_tool_stats`.

⚠ Event-to-project binding goes by `cwd` (an explicit event field or a session→folder map from
the recipe journal and transcript slugs), not by the `project` label: search events carry a label
that may be a module name (`tool_find_steps`), not a project. Old records without `cwd` are
attributed only by label or session — a documented limitation, see `docs/tool_report.md`.

Search: project statistics; tool usage over days; weak searches and misses report.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from collections import Counter
from datetime import datetime
from html import escape

from clacoto.claude_.session.claude_session_transcript import claude_session_transcript_cwd
from clacoto.project.project import CLACOTO_DIR, CLACOTO_LEGACY_DIR
from clacoto.tool_.tool_catalog import TOOL_CATALOG_ROOT, tool_catalog
from clacoto.tool_.tool_find_journal import tool_find_journal_load
from clacoto.tool_.tool_missing import tool_missing_load
from clacoto.tool_.tool_report import tool_report_chain_html, tool_report_chain_plain, tool_report_html
from clacoto.tool_.tool_usage import tool_usage_load, tool_usage_name_key, tool_usage_stats

# Default number of days and rows in the report tables.
TOOL_STATS_DEFAULT_DAYS = 7
TOOL_STATS_TOP = 25

# Where the hook puts report files (`--html`/`--pdf` in the `/tool-stats` command).
TOOL_STATS_REPORTS_DIR = f'{CLACOTO_DIR}/report'  # relative to the project root; a visible folder
TOOL_STATS_REPORTS_ENV = 'TOOL_STATS_REPORTS_DIR'  # override from the environment or the project .env.local


def tool_stats_collect(days: int = TOOL_STATS_DEFAULT_DAYS, project: str = '', root: str = '',
                       now: float = 0.0, usage_path: str = '', recipes_path: str = '',
                       missing_path: str = '', catalog: list | None = None) -> dict:
    """
    Merge the journals and the catalog into one project statistics: totals, tools, weak searches,
    recipes, misses, breakdown by day.

    Search: merge journals and catalog into project statistics, totals tools and weak searches, collect usage statistics

    Args:
        days: window in days from `now`; 0 — the whole journal.
        project: project name or path: a path (has `/` or the directory exists) sets the root,
            a name only overrides the journal label. Empty — the name comes from the root.
        root: project root; empty — the git top of the current folder (for a worktree — the main
            project folder), still empty — the current folder itself.
        now: "now" in seconds; 0 — `time.time()` (tests substitute their own).
        usage_path, recipes_path, missing_path: journal files for tests; empty — defaults
            from the environment.
        catalog: a ready `tool_catalog` catalog; empty — built on its own.

    Returns:
        dict: `{'days', 'project', 'root', 'since', 'generated', 'totals', 'tools', 'weak',
        'recipes', 'misses', 'daily'}` — see `tool_stats_report` (reads the same keys).
    """
    now = float(now or time.time())
    root = _tool_stats_root(root, project) or os.getcwd()
    short = project if project and _tool_stats_is_name(project) else os.path.basename(root)
    events = [e for e in tool_usage_load(usage_path, days=int(days))
              if _tool_stats_in_scope(e, root, short, _tool_stats_session_cwds(e, recipes_path))]
    recipes = [r for r in tool_find_journal_load(recipes_path, since=now - days * 86400 if days else 0.0)
               if _tool_stats_is_dir(r.get('cwd', ''), root)
               or str(r.get('cwd', '')).rstrip(os.sep).rsplit(os.sep, 1)[-1] == short]
    stats = tool_usage_stats(events)
    catalog = tool_catalog(TOOL_CATALOG_ROOT) if catalog is None else catalog
    funcs = _tool_stats_funcs(catalog)
    runs = [name for name, _n in stats['runs']]
    run_names = set(runs)
    miss_rows = [r for r in tool_missing_load(days=int(days), path=missing_path)
                 if _tool_stats_is_dir(r.get('cwd', ''), root) or r.get('project') == short]
    func_keys = [tool_usage_name_key(f) for f in funcs]  # catalog keys carry the layer prefix; runs do not
    used = sum(1 for f in func_keys if any(n == f or n.startswith(f + '.') or f.startswith(n + '.')
                                           for n in run_names))
    return {
        'days': int(days), 'project': short, 'root': root,
        'since': now - days * 86400 if days else 0.0, 'generated': now,
        'totals': {
            'catalog': len(funcs), 'catalog_used': used,
            'catalog_used_pct': round(100 * used / len(funcs), 1) if funcs else 0.0,
            'searches': stats['finds']['total'], 'searches_zero': stats['finds']['zero'],
            'searches_weak': stats['finds']['weak'], 'searches_followed': stats['finds']['followed'],
            'followed_pct': round(100 * stats['finds']['followed'] / stats['finds']['total'], 1)
            if stats['finds']['total'] else 0.0,
            'runs': sum(c for _n, c in stats['runs']),
            'sessions': len({e.get('session') for e in events if e.get('session')}),
            'recipes_shown': len(recipes),
            'recipes_run': sum(1 for e in events if e.get('kind') == 'recipe'),
            'miss_events': len(miss_rows), 'miss_groups': len(_tool_stats_miss_groups(miss_rows)),
        },
        'tools': _tool_stats_tools(stats, _tool_stats_last_runs(events), limit=TOOL_STATS_TOP),
        'weak': _tool_stats_weak(events, recipes),
        'recipes': _tool_stats_recipes(recipes, events),
        'misses': _tool_stats_miss_groups(miss_rows),
        'daily': _tool_stats_daily(events, miss_rows, now, int(days)),
    }


def tool_stats_report(data: dict) -> str:
    """
    A statistics report in words and tables for the terminal: totals, tools, weak searches,
    recipes, misses, breakdown by day — markdown.

    Search: statistics report in words and tables, totals tools weak searches for terminal, render the stats report

    Args:
        data: a `tool_stats_collect` dictionary.

    Returns:
        str: ready-to-print text; empty sections are dropped (except the totals and table headers).
    """
    t = data['totals']
    lines = [f"# Tools — {data['project']} — over {data['days']} d.",
             f"Root: `{data['root']}`", '',
             '## Statistics',
             f"- Catalog: {t['catalog']} functions, launched {t['catalog_used']} ({t['catalog_used_pct']}%)",
             f"- Searches: {t['searches']}; empty {t['searches_zero']}, weak {t['searches_weak']}, "
             f"ended in a launch {t['searches_followed']} ({t['followed_pct']}%)",
             f"- Runs: {t['runs']}; sessions: {t['sessions']}",
             f"- Recipes shown: {t['recipes_shown']}; recipe runs: {t['recipes_run']}",
             f"- Not found: {t['miss_events']} events, {t['miss_groups']} distinct queries", '']
    if data['tools']:
        lines += ['## Tools (top by runs)', '| Tool | Runs | Shown in search '
                  '| Shown but not run | Last run |', '|---|---|---|---|---|']
        lines += [f"| {r['name']} | {r['runs']} | {r['shown']} | "
                  f"{'yes' if r['shown_not_run'] else '—'} | {r['last']} |" for r in data['tools']]
        lines.append('')
    if data['weak']:
        lines += ['## Weak and empty searches', '| Times | Query | What the lexicon offered |', '|---|---|---|']
        lines += [f"| {r['count']} | «{r['query']}» | {r['offered'] or '—'} |" for r in data['weak']]
        lines.append('')
    if data['recipes']:
        lines += ['## Recipes', '| Query | Shown | Saved | Run | Last | Why | Tool chain |',
                  '|---|---|---|---|---|---|---|']
        lines += [f"| {r['query']} | {r['shown']} | {r['saved']} | {r['runs']} | {r['last']} "
                  f"| {r['why'] or '—'} | {tool_report_chain_plain(r['chain'])} |" for r in data['recipes']]
        lines.append('')
    if data['misses']:
        lines += ['## Not found / requested', '| Times | Project | Query | Sessions | Last '
                  '| Context |', '|---|---|---|---|---|---|']
        lines += [f"| {r['count']} | {r['project']} | «{r['step']}» | {r['sessions']} | {r['last']} "
                  f"| {r['context'][:60]} |" for r in data['misses']]
        lines.append('')
    if data['daily']:
        lines += ['## By day', '| Date | Searches | Runs | Misses |', '|---|---|---|---|']
        lines += [f"| {r['date']} | {r['searches']} | {r['runs']} | {r['misses']} |" for r in data['daily']]
    return '\n'.join(lines)


def tool_stats_html(data: dict) -> str:
    """
    The same report as a self-contained HTML page: the statistics are shaped into the data form
    of `tool_.tool_report.tool_report_html`, the layout (CSS, header, tiles, cards, print) lives
    in the `project_/report/tool_report.html` template. Reads on light and dark backgrounds,
    prints to PDF with the same file.

    Search: statistics as self contained html page, stats shaped into data form, build the stats html report

    Args:
        data: a `tool_stats_collect` dictionary.

    Returns:
        str: a full `<!doctype html>…` document — open as a file or print to PDF.
    """
    t = data['totals']
    days_rows = data.get('daily') or []
    period = ''
    if days_rows:  # window period as dates: the first and last day of the daily breakdown
        fmt = lambda s: datetime.strptime(s, '%Y-%m-%d').strftime('%d.%m.%Y')
        period = f'{fmt(days_rows[0]["date"])} – {fmt(days_rows[-1]["date"])}'
    cards = [
        {'title': 'Statistics', 'items': [
            f'Catalog: {t["catalog"]} functions, launched {t["catalog_used"]} ({t["catalog_used_pct"]}%)',
            f'Searches: {t["searches"]}; empty {t["searches_zero"]}, weak {t["searches_weak"]}, '
            f'ended in a launch {t["searches_followed"]} ({t["followed_pct"]}%)',
            f'Runs: {t["runs"]}; sessions: {t["sessions"]}',
            f'Recipes shown: {t["recipes_shown"]}; recipe runs: {t["recipes_run"]}',
            f'Not found: {t["miss_events"]} events, {t["miss_groups"]} distinct queries']},
        {'title': 'Tools',
         'head': ['Tool', 'Runs', 'Shown in search', 'Shown but not run',
                  'Last run'],
         'rows': [[r['name'], r['runs'], r['shown'], 'yes' if r['shown_not_run'] else '—', r['last']]
                  for r in data['tools']]},
        {'title': 'Weak and empty searches', 'head': ['Times', 'Query', 'What the lexicon offered'],
         'rows': [[r['count'], f'«{r["query"]}»', r['offered'] or '—'] for r in data['weak']]},
        {'title': 'Recipes',
         'head': ['Query and chain', 'Shown', 'Saved', 'Run', 'Last', 'Why'],
         'rows': [[{'html': escape(r['query']) + tool_report_chain_html(r.get('chain'))},
                   r['shown'], r['saved'], r['runs'], r['last'], r['why'] or '—']
                  for r in data['recipes']]},
        {'title': 'Not found / requested',
         'head': ['Times', 'Project', 'Query', 'Sessions', 'Last', 'Context'],
         'rows': [[r['count'], r['project'], f'«{r["step"]}»', r['sessions'], r['last'],
                   r['context'][:60]] for r in data['misses']]},
        {'title': 'By day', 'bars': [{'date': d['date'],
                                      'value': d['searches'] + d['runs'] + d['misses'],
                                      'label': f"{d['searches']}+{d['runs']}+{d['misses']}"}
                                     for d in data['daily']]},
    ]
    return tool_report_html({
        'project': data['project'], 'days': data['days'], 'root': data['root'],
        'kpis': [(t['catalog'], 'tools in catalog'),
                 (f'{t["catalog_used"]} ({t["catalog_used_pct"]}%)', 'used'),
                 (t['searches'], 'searches'), (t['runs'], 'runs'),
                 (t['recipes_shown'], 'recipes shown'), (t['miss_events'], 'not found')],
        'cards': cards, 'period': period,
        'footer': 'Sources: the search and run journal, the recipe shown journal, '
                  'the miss registry. "Not found" is the reranker answer "nothing fits"; '
                  'context is the last human message of the session.'})


def tool_stats_reports_dir() -> str:
    """
    Where to put report files: `TOOL_STATS_REPORTS_DIR` from the environment, then from `.env.local`
    and `.env` of the project root (that is how a project deployment sets the variable); without
    the variable — `.clacoto/report/` inside the current project root. A relative value is counted
    from the project root, `~` is expanded.

    Search: where to put report files, reports dir from env then env local, the stats reports directory

    Returns:
        str: the expanded path to the reports folder; the folder may not exist yet.

    ⚠ The folder must be visible: snap browsers (Firefox) do not open files from hidden
    `~/.cache` — "Access to the file was denied". So in the project the report lies in
    `.clacoto/report/`, and only a repository without `.clacoto` goes to `~/.cache` — there
    there is no point creating a layout folder. A value from `.env` is taken as is,
    edge quotes are stripped.
    """
    value = os.environ.get(TOOL_STATS_REPORTS_ENV, '')
    root = _tool_stats_root()
    if not value:
        for name in ('.env.local', '.env'):
            try:
                with open(os.path.join(root, name), encoding='utf-8') as fh:
                    for line in fh:
                        line = line.strip()
                        if line.startswith(TOOL_STATS_REPORTS_ENV + '='):
                            value = line.split('=', 1)[1].strip().strip('"\'')
                            break
            except OSError:
                continue
            if value:
                break
    # the old consumer wrote to `project_ai/report/`; an explicit setting (absolute path)
    # and an already created new folder have priority; `project_ai/` is never created.
    if (not value and not os.path.isabs(TOOL_STATS_REPORTS_DIR)
            and not os.path.isdir(os.path.join(root, TOOL_STATS_REPORTS_DIR))
            and os.path.isdir(os.path.join(root, CLACOTO_LEGACY_DIR, 'report'))):
        value = os.path.join(root, f'{CLACOTO_LEGACY_DIR}/report')
    if (not value and not os.path.isabs(TOOL_STATS_REPORTS_DIR)
            and not os.path.isdir(os.path.join(root, CLACOTO_DIR))):
        # a repository without `.clacoto` (and a checkout of the layer itself): no layout
        # folder here — reports go to `~/.cache/clacoto/report/<project>`.
        value = os.path.join(os.path.expanduser('~'), '.cache', 'clacoto', 'report',
                             os.path.basename(root.rstrip('/')) or 'project')
    value = os.path.expanduser(value or TOOL_STATS_REPORTS_DIR)
    return value if os.path.isabs(value) else os.path.join(root, value)


def _tool_stats_root(root: str = '', project: str = '') -> str:
    """Project root: explicit, or the git top of the current folder; a worktree climbs to the main folder."""
    if root:
        return os.path.realpath(os.path.expanduser(root))
    if project and (os.sep in project or os.path.isdir(os.path.expanduser(project))):
        return os.path.realpath(os.path.expanduser(project))
    cwd = os.getcwd()
    try:
        top = subprocess.run(['git', '-C', cwd, 'rev-parse', '--show-toplevel'],
                             capture_output=True, text=True, timeout=5).stdout.strip()
        if top and os.path.isdir(top):
            cwd = top
    except (OSError, subprocess.SubprocessError):
        pass
    parts = cwd.split(os.sep)  # worktree: …/<project>/.claude/worktrees/<name> → …/<project>
    if '.claude' in parts and 'worktrees' in parts:
        cut = max(i for i, p in enumerate(parts) if p == '.claude')
        cwd = os.sep.join(parts[:cut]) or os.sep
    return os.path.realpath(cwd)


def _tool_stats_is_name(value) -> bool:
    """Whether this is a short project name (not a path): the journal label is overridden by name only."""
    text = str(value or '')
    return bool(text) and os.sep not in text and not text.startswith('~') and not os.path.isdir(text)


def _tool_stats_is_dir(cwd, root: str) -> bool:
    """Whether the event folder lies inside the project root (the root itself counts too)."""
    cwd = str(cwd or '')
    return bool(cwd) and (cwd == root or cwd.startswith(root.rstrip(os.sep) + os.sep))


def _tool_stats_session_cwds(event, recipes_path: str = '') -> dict:
    """
    A session→working folder map: the recipe journal (background sessions write their folder there),
    for the rest — the Claude Code transcript slug. The map for the whole window is built once.

    Args:
        event: one journal event — missing map entries are filled by its `session`.
        recipes_path: the recipe journal file; empty — the default from the environment.

    Returns:
        dict: `{session: cwd}`; sessions without a folder are absent from the map.
    """
    global _tool_stats_session_cache
    key = recipes_path
    if key not in _tool_stats_session_cache:
        cwds = {}
        for rec in tool_find_journal_load(recipes_path):
            session, cwd = str(rec.get('session') or ''), str(rec.get('cwd') or '')
            if session and cwd:
                cwds.setdefault(session, cwd)
        _tool_stats_session_cache[key] = cwds
    cwds = _tool_stats_session_cache[key]
    session = str(event.get('session') or '')
    if session and session not in cwds:
        try:
            cwds[session] = claude_session_transcript_cwd(session)
        except Exception:  # a slug failure must not drop the statistics: the session just has no folder
            cwds[session] = ''
    return cwds


_tool_stats_session_cache: dict = {}  # {recipes_path: {session: cwd}} — between collect calls


def _tool_stats_in_scope(event: dict, root: str, short: str, cwds: dict) -> bool:
    """Whether the event belongs to the project: the run label, the event `cwd` or the session map.

    For a run the journal label is the owner of `cwd` at the launch moment, we trust it first:
    historical run records carry no `cwd` at all. For a search the label is unreliable (a
    sub-package name), there first comes `cwd`, then the session map, and only then the label.
    """
    if str(event.get('kind') or '') == 'run' and str(event.get('project') or '') == short:
        return True
    cwd = str(event.get('cwd') or '') or cwds.get(str(event.get('session') or ''), '')
    if cwd:
        if _tool_stats_is_dir(cwd, root):
            return True
        return str(cwd).rstrip(os.sep).rsplit(os.sep, 1)[-1] == short
    return str(event.get('project') or '') == short


def _tool_stats_funcs(catalog: list) -> list:
    """Catalog keys at the function level (`path.name`) for public functions with a description; no duplicates."""
    from clacoto.tool_.tool_catalog import tool_catalog_module_name
    keys = set()
    for row in catalog or []:
        where, name = str(row.get('where') or ''), str(row.get('name') or '')
        if (row.get('kind') == 'func' and row.get('summary') and name
                and not name.startswith(('test_', '_')) and name != 'main'
                and not where.endswith('_test.py')):
            keys.add((tool_catalog_module_name(where) + '.' + name) if where else name)
    return sorted(keys)


def _tool_stats_tools(stats: dict, last_at: dict, limit: int = TOOL_STATS_TOP) -> list:
    """Tool table rows: runs, shows, "shown but not run", last run."""
    shown = stats.get('shown') or {}
    run_names = [name for name, _n in stats['runs']]
    rows = []
    for name, runs_n in stats['runs'][:limit]:
        shown_n = sum(c for k, c in shown.items()
                      if k == name or k.startswith(name + '.') or name.startswith(k + '.'))
        last = last_at.get(name, 0.0)
        rows.append({'name': name, 'runs': runs_n, 'shown': shown_n, 'shown_not_run': False,
                     'last': datetime.fromtimestamp(last).strftime('%Y-%m-%d') if last else ''})
    for key, shown_n in sorted(shown.items(), key=lambda kv: -kv[1]):
        if len(rows) >= limit:
            break
        if any(k == key or k.startswith(key + '.') or key.startswith(k + '.') for k in run_names):
            continue
        rows.append({'name': key, 'runs': 0, 'shown': shown_n, 'shown_not_run': True, 'last': ''})
    return rows


def _tool_stats_last_runs(events: list) -> dict:
    """Time of the last run of each name: for the "Last run" column of the tool table."""
    out = {}
    for event in events:
        if event.get('kind') != 'run':
            continue
        name = tool_usage_name_key(str(event.get('name') or ''))
        if name:
            out[name] = max(out.get(name, 0.0), float(event.get('t') or 0))
    return out


def _tool_stats_norm(text) -> str:
    """Text norm for query grouping: case, spaces, trailing punctuation."""
    return ' '.join(str(text or '').lower().split()).rstrip('.!?«»"\'')


def _tool_stats_weak(events: list, recipes: list) -> list:
    """Weak and empty searches: query repeats and what the lexicon offered for them."""
    offered_by_step = {}
    for rec in recipes:
        for step in rec.get('steps') or []:
            if isinstance(step, dict) and step.get('lexical'):
                offered_by_step.setdefault(_tool_stats_norm(step.get('text')), str(step['lexical']))
    groups = Counter()
    offered = {}
    for event in events:
        if event.get('kind') != 'find':
            continue
        hits = list(event.get('hits') or [])
        if not event.get('weak') and hits:
            continue
        query = str(event.get('query') or '').strip()
        if not query:
            continue
        key = _tool_stats_norm(query)
        groups[key] += 1
        if key not in offered:
            offered[key] = (str(hits[0]) if hits else offered_by_step.get(key, ''))
    return [{'count': n, 'query': q, 'offered': offered.get(_tool_stats_norm(q), '')}
            for q, n in groups.most_common(15)]


def _tool_stats_recipes(recipes: list, events: list) -> list:
    """Recipes by chains: shown, saved, run (`recipe` events by folder or title)."""
    groups = {}
    for rec in recipes:
        key = _tool_stats_norm(rec.get('query'))
        if not key:
            continue
        group = groups.setdefault(key, {'query': str(rec.get('query') or ''), 'shown': 0, 'saved': 0,
                                        'runs': 0, 'why': '', 'last': 0.0, 'cwd': str(rec.get('cwd') or '')})
        group['shown'] += 1
        t = float(rec.get('t') or 0)
        if t >= group['last']:  # the tool chain comes from the freshest record of the group
            group['steps'] = rec.get('steps') or []
        group['last'] = max(group['last'], t)
        saved = rec.get('saved_recipe') or {}
        if saved.get('title'):
            group['saved'] += 1
            group['why'] = str(saved['title'])
    for event in events:
        if event.get('kind') != 'recipe':
            continue
        title = str(event.get('recipe') or '')
        for group in groups.values():
            if (title and title in group['why']) or (group['cwd'] and group['cwd'] == str(event.get('root') or '')):
                group['runs'] += 1
                break
    out = []
    for group in groups.values():
        out.append({'query': group['query'][:80], 'shown': group['shown'], 'saved': group['saved'],
                    'runs': group['runs'], 'why': group['why'], 'last_t': group['last'],
                    'chain': group.get('steps') or [],
                    'last': datetime.fromtimestamp(group['last']).strftime('%Y-%m-%d') if group['last'] else ''})
    return sorted(out, key=lambda r: (-r['shown'], -r['last_t']))[:TOOL_STATS_TOP]


def _tool_stats_miss_groups(rows: list) -> list:
    """Miss grouping like in `tool_missing_report`, but over its own rows (folder filter)."""
    groups = {}
    for row in rows:
        stamp = float(row.get('t') or 0)
        key = (str(row.get('project') or ''), _tool_stats_norm(row.get('step')))
        group = groups.setdefault(key, {'count': 0, 'sessions': set(), 'last_t': stamp, 'last': row})
        group['count'] += 1
        group['sessions'].add(str(row.get('session') or ''))
        group['last_t'] = max(group['last_t'], stamp)
        if stamp >= group['last_t']:
            group['last'] = row
    out = []
    for group in groups.values():
        last = group['last']
        out.append({'count': group['count'], 'project': str(last.get('project') or ''),
                    'step': str(last.get('step') or ''), 'sessions': len(group['sessions']),
                    'last_t': group['last_t'],
                    'last': datetime.fromtimestamp(group['last_t']).strftime('%Y-%m-%d'),
                    'context': str(last.get('context') or '')})
    return sorted(out, key=lambda r: (-r['count'], -r['last_t']))[:TOOL_STATS_TOP]


def _tool_stats_daily(events: list, miss_rows: list, now: float, days: int) -> list:
    """Breakdown by day: searches, runs, misses; from today back, empty days as zeros."""
    by_day = {}
    for event in events:
        if event.get('kind') not in ('find', 'run'):
            continue
        day = datetime.fromtimestamp(float(event.get('t') or 0)).strftime('%Y-%m-%d')
        slot = by_day.setdefault(day, {'searches': 0, 'runs': 0, 'misses': 0})
        slot['searches' if event['kind'] == 'find' else 'runs'] += 1
    for row in miss_rows:
        day = datetime.fromtimestamp(float(row.get('t') or 0)).strftime('%Y-%m-%d')
        by_day.setdefault(day, {'searches': 0, 'runs': 0, 'misses': 0})['misses'] += 1
    out = []
    for i in range(max(days, 1)):
        day = datetime.fromtimestamp(now - i * 86400).strftime('%Y-%m-%d')
        slot = by_day.get(day, {'searches': 0, 'runs': 0, 'misses': 0})
        out.append({'date': day, **slot})
    return list(reversed(out))


def _tool_stats_pdf(html_path: str, out_pdf: str) -> None:
    """Print HTML to PDF via Chrome from `pdf_.pdf_`; the import is lazy — the layer does not pull pdf_ for nothing."""
    from clacoto.pdf_.pdf_ import pdf_print_html
    pdf_print_html(html_path, out_pdf)


def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='tool_stats', description=__doc__.split('\n')[1])
    ap.add_argument('--days', type=int, default=TOOL_STATS_DEFAULT_DAYS, help='over how many days')
    ap.add_argument('--project', default='', help='project name or path to its folder')
    ap.add_argument('--root', default='', help='project root instead of deriving it from the current folder')
    ap.add_argument('--json', action='store_true', help='print JSON instead of markdown')
    ap.add_argument('--limit', type=int, default=TOOL_STATS_TOP, help='rows in the tables')
    ap.add_argument('--html', default='', help='write the HTML report to a file')
    ap.add_argument('--pdf', default='', help='print the PDF report to a file')
    a = ap.parse_args(argv)
    data = tool_stats_collect(days=a.days, project=a.project, root=a.root)
    if a.limit and a.limit != TOOL_STATS_TOP:  # the table is cut at collect time; recount only for tables
        data['tools'] = data['tools'][:a.limit]
    if a.json:
        print(json.dumps(data, ensure_ascii=False, indent=1))
        return 0
    if a.html or a.pdf:
        html_path = a.html or os.path.join(os.path.dirname(os.path.abspath(a.pdf)), 'tool-stats.html')
        for path in (html_path, a.pdf):  # the folder may be absent: .clacoto/report is created on its own
            if path:
                os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(html_path, 'w', encoding='utf-8') as out:
            out.write(tool_stats_html(data))
        print(f'HTML: {html_path}')
        if a.pdf:
            import tempfile
            with tempfile.NamedTemporaryFile('w', suffix='.html', delete=False, encoding='utf-8') as tmp:
                tmp.write(tool_stats_html(data))
                tmp_name = tmp.name
            try:
                _tool_stats_pdf(tmp_name, a.pdf)
                print(f'PDF: {a.pdf}')
            finally:
                os.unlink(tmp_name)
        return 0
    print(tool_stats_report(data))
    return 0


if __name__ == '__main__':
    sys.exit(_main())