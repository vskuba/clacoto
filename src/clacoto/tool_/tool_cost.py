"""How long the agent would have spent building the tools itself if no ready ones existed.

From a transcript of a run WITH tools (Claude Code stream-json, a file or a folder of
`.jsonl`) it counts how long the same run would have taken WITHOUT them: the agent would
walk the same path, but every called tool would have to be composed for the task anew.

    python3 -m tool_.tool_cost <transcript|folder> [--repo PATH] [--calibration cal.json] [--json]
    python3 -m tool_.tool_cost fit <calibration.json>

The model sewn into the formula: a one-off tool is neither "a scribble per step" nor "a full
shared tool": it fits this task and is unfit for the next ones, while the shared layer keeps
being polished meanwhile. So the price of a tool is not its whole volume but **the complexity
of the part the task actually executed**, multiplied by a coefficient.

The formula (more in `docs/tool/tool_cost.md`):

    points(tool)   = lines + 2·branches + 8·integrations + 2·traps
    minutes(tool)  = k · points,  k — minutes per complexity point
    without tools  = measured − time_on_tool_steps + Σ creation_minutes

where
* `lines`        — logical lines of the executed code (blank and comment lines do not count);
* `branches`     — cyclomatics of the executed functions: `if`/`for`/`while`/`except`/ternary/
                   comprehension 1 each, `and`/`or` (members − 1) each, plus 1 per function;
* `integrations` — how many distinct external worlds the executed code touches (ssh, db,
                   http, browser, pdf, image, git, docker…) — by imports and calls;
* `traps`        — executed lines whose last commit is a fix (`fix`, «исправ…», «почин…»,
                   «не падает», «регресс»…): their knowledge was bought by earlier errors;
* `k`            — from calibration: step-by-step runs without tools give (complexity, minutes)
                   pairs, `k = Σ c·m / Σ c²` is fitted on them (least squares through zero).

Without a calibration file the coefficient is not invented: the report prints "coefficient
not calibrated" and only the per-tool complexity.

The executed code is taken from coverage when its data lies next to the run (`.coverage*` or
a `coverage json` export — born by `COVERAGE_PROCESS_START` in the stand); otherwise — the
static transitive call graph inside the repository from the called entry function (the report
field `source`: `coverage`, `static` or `mixed`).

Search: tool cost, how long without tools, agent time estimate, cost of building a tool from scratch
Documentation: tool_cost
"""
import argparse
import ast
import json
import os
import re
import subprocess
import sys
import zlib
from datetime import datetime
from pathlib import Path

# The file is also run by path (`python3 clacoto/tool_/tool_cost.py`). Then the file's own
# directory is first on the path, and a sibling namespace is not found at all.
if __package__ in (None, ''):
    _here = str(Path(__file__).resolve().parent)
    sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
    _root = str(Path(__file__).resolve().parents[3])
    sys.path.insert(0, _root)
    for _floor in ('src', 'hooks', 'scripts'):
        _spot = os.path.join(_root, _floor)
        if os.path.isdir(_spot) and _spot not in sys.path:
            sys.path.insert(0, _spot)
    import clacoto_tools.path  # noqa: F401,E402 — the tools bootstrap; the floors are explicit

from clacoto_tools.config_.config_root import config_root_layer_checkout

# ------------------------------------------------------------------ transcript parsing

# Tool steps in a bash command: the project dispatcher, a shared-layer module, a call of its
# function. The `cct` entry — bare or with a path to `bin/` of any former entry.
TOOL_COST_AI_RE = re.compile(
    r'(?:^|[\s;|&(])(?:\S*/)?(?:(?:bin/)?cct|bin/project_ai)\s+([A-Za-z0-9_.-]+)')
TOOL_COST_PY_M_RE = re.compile(r'-m\s+([A-Za-z_][A-Za-z0-9_.]*)')
TOOL_COST_FROM_RE = re.compile(
    r'from\s+([A-Za-z_][A-Za-z0-9_.]*)\s+import\s+([A-Za-z_][A-Za-z0-9_]*)')
# Dispatcher subcommands leading to the shared layer: search — to `tool_find`, list — to the inventory.
TOOL_COST_AI_SUBS = {'find': 'clacoto.tool_.tool_find', 'list': 'clacoto.tool_.tool_catalog'}
# Command separators in one bash line: a step with `&&` is parsed by parts.
TOOL_COST_SEP_RE = re.compile(r'&&|\|\||[;\n|]')

# ------------------------------------------------------------------ the complexity formula

# The formula point weights: line, branch, integration, trap.
TOOL_COST_W_LINE = 1
TOOL_COST_W_BRANCH = 2
TOOL_COST_W_INTEGRATION = 8
TOOL_COST_W_PITFALL = 2

# Integrations by the import root — which external world the executed code touches. `git`
# is added separately: by the command string constant (`git …`) in the module body.
TOOL_COST_INTEGRATIONS = {
    'ssh_': 'ssh', 'mysql_': 'db', 'sql_': 'db', 'sqlite3_': 'db', 'redis_': 'db',
    'qdrant_': 'db', 'opensearch_': 'db', 'rabbitmq_': 'db',
    'http_': 'http', 'net_': 'http', 'socketio_': 'http', 'uvicorn_': 'http',
    'browser_': 'browser', 'web_': 'browser',
    'pdf_': 'pdf', 'docx_': 'document',
    'image_': 'image', 'video_': 'image', 'font_': 'image',
    'docker_': 'docker', 'adb_': 'phone', 'apk_': 'phone',
    'telegram_': 'messenger', 'whatsapp_': 'messenger', 'slack_': 'messenger',
    'email_': 'mail', 'mail_': 'mail',
    'deploy_': 'deploy', 'circleci_': 'ci',
}
# The fix-commit pattern: a line touched by such a commit is a trap (knowledge bought by an error).
TOOL_COST_FIX_RE = re.compile(
    r'(?i)\bfix(es|ed|ing)?\b|hotfix|исправ|почин|чинит|не пада|не падает|падает пр|'
    r'регресс|обход|костыл|краш|откат|вылеч')

# The static graph caps: without them the layer-import loop would walk the whole repository.
TOOL_COST_MAX_FUNCS = 500
TOOL_COST_MAX_FILES = 80

# Entry function names when a module is run as a CLI.
TOOL_COST_MAINS = ('main', 'cli', '_main')


def tool_cost_detect(command: str, repo: str = '') -> list:
    """Tools called by one bash command: [(module, {entry functions}), …].

    Search: which tools a command called, what launched a tool

    Sees `bin/project_ai <mod|find>` (and the new layout `cct …`),
    `python3 -m ns_.mod`, `from ns_.mod import func` inside `python -c`. With `repo` foreign
    imports are cut off: a tool is only a module whose file lies in the repository.
    """
    found = []
    for part in TOOL_COST_SEP_RE.split(command or ''):
        if TOOL_COST_AI_RE.search(part):
            for m in TOOL_COST_AI_RE.finditer(part):
                sub = m.group(1)
                found.append((TOOL_COST_AI_SUBS.get(sub, sub if '.' in sub else f'bin:{sub}'),
                              ''))
            continue
        if 'python' in part:
            for m in TOOL_COST_PY_M_RE.finditer(part):
                found.append((m.group(1), ''))
        # `from …` is caught even in pieces without the word python: the `python -c` body is cut
        # by the separators into lines, the import lands in a piece where python is no longer visible.
        for m in TOOL_COST_FROM_RE.finditer(part):
            mod, func = m.group(1), m.group(2)
            if '.' in mod and _tool_cost_file(repo, mod):
                found.append((mod, func))
            elif _tool_cost_file(repo, f'{mod}.{func}'):
                found.append((f'{mod}.{func}', ''))
    uniq = {}
    for tool, func in found:
        if tool.startswith('bin:') or tool in TOOL_COST_AI_SUBS.values():
            pass
        elif not _tool_cost_file(repo, tool):
            continue
        uniq.setdefault(tool, set()).add(func)
    return [(tool, funcs) for tool, funcs in uniq.items()]


def tool_cost_parse(paths, repo: str = '') -> list:
    """Runs from Claude Code transcripts (a file or a folder of `*.jsonl`), one run per file.

    Search: parse a transcript, tool step time, what the agent ran

    Every step is a tool call with time: `t_end` — the timestamp of the `tool_result` line;
    `t_start` — the timestamp of the `tool_use` line, and in log versions without it — the last
    timestamp before `tool_use` (steps given by one message start from it). The run's measure
    is `duration_ms` of the `result` line, without it — the extreme timestamp gap.
    """
    runs = []
    for path in _tool_cost_expand(paths):
        steps, pending = [], {}
        first_ts, last_ts, measured, cwd, session = None, None, 0.0, '', ''
        with open(path, encoding='utf-8', errors='replace') as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                ts = _tool_cost_ts(d.get('timestamp'))
                if ts:
                    first_ts = first_ts or ts
                    last_ts = ts
                kind = d.get('type')
                if kind == 'system' and d.get('subtype') == 'init':
                    cwd, session = d.get('cwd', ''), d.get('session_id', '')
                elif kind == 'result':
                    measured = max(measured, float(d.get('duration_ms') or 0) / 1000)
                elif kind == 'assistant':
                    for c in _tool_cost_content(d):
                        if c.get('type') != 'tool_use' or c.get('name') != 'Bash':
                            continue
                        cmd = (c.get('input') or {}).get('command', '')
                        step = {'id': c.get('id'), 'command': cmd,
                                'calls': tool_cost_detect(cmd, repo),
                                't_start': ts or last_ts, 't_end': None, 'seconds': 0.0}
                        pending[c.get('id')] = step
                        steps.append(step)
                elif kind == 'user':
                    for c in _tool_cost_content(d):
                        if c.get('type') != 'tool_result':
                            continue
                        step = pending.get(c.get('tool_use_id'))
                        if step is not None and step['t_end'] is None:
                            step['t_end'] = ts or last_ts
        for step in steps:
            if step['t_start'] and step['t_end'] and step['t_end'] > step['t_start']:
                step['seconds'] = step['t_end'] - step['t_start']
        measured = measured or (last_ts - first_ts if first_ts and last_ts else 0.0)
        runs.append({'file': str(path), 'session': session, 'cwd': cwd,
                     'measured_s': round(measured, 1), 'steps': steps})
    return runs


def tool_cost_exercised(tool: str, repo: str, funcs=('',), coverage=None) -> dict:
    """The code the task actually executed in the tool: lines by files and functions.

    Search: code the task actually executed in a tool, lines run by file and function, what code did this task exercise

    Coverage (`coverage` — the map from `tool_cost_coverage`) outranks statics: files covered
    by it are taken from it; the rest is gathered by the static call graph from `funcs`
    (an empty name — the module's CLI entry). `source`: `coverage`, `static` or `mixed`.
    """
    starts = [f for f in (funcs or ('',)) if f]
    graph = _tool_cost_graph(tool, repo, starts)
    files, cov_used = {}, False
    for rel, lines in graph['files'].items():
        cov = (coverage or {}).get(rel)
        if cov:
            lines = set(lines) & set(cov)
            cov_used = cov_used or bool(lines)
        if lines:
            files[rel] = sorted(lines)
    for rel, lines in (coverage or {}).items():
        if rel not in files and lines and rel == tool.replace('.', '/') + '.py':
            files[rel] = sorted(lines)
            cov_used = True
    source = 'static' if not cov_used else ('coverage' if not graph['files'] else 'mixed')
    return {'tool': tool, 'source': source, 'files': files, 'funcs': sorted(graph['funcs'])}


def tool_cost_complexity(tool: str, repo: str, funcs=('',), coverage=None,
                         blame: bool = True) -> dict:
    """Complexity of the executed part of the tool: `points` and the formula's composition.

    Search: complexity of the executed part of a tool, points and formula of the run, how complex was the exercised code

    `points = lines + 2·branches + 8·integrations + 2·traps` — the weights are the file's
    `TOOL_COST_W_*` constants; logical lines — without blank and pure-comment ones.
    """
    ex = tool_cost_exercised(tool, repo, funcs, coverage)
    loc = branches = pitfalls = 0
    integrations = set()
    for rel, lines in ex['files'].items():
        path = os.path.join(repo, rel)
        loc += _tool_cost_logical(path, lines)
        tree = _tool_cost_tree(path)
        if tree is not None:
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and \
                        any(node.lineno <= ln <= node.end_lineno for ln in lines):
                    branches += _tool_cost_branches(node)
            integrations |= _tool_cost_integrations(tree)
        if blame:
            pitfalls += _tool_cost_pitfalls(repo, rel, lines)
    points = (TOOL_COST_W_LINE * loc + TOOL_COST_W_BRANCH * branches
              + TOOL_COST_W_INTEGRATION * len(integrations) + TOOL_COST_W_PITFALL * pitfalls)
    return {'tool': tool, 'source': ex['source'], 'lines': loc, 'branches': branches,
            'integrations': sorted(integrations), 'pitfalls': pitfalls, 'points': points,
            'files': {r: len(l) for r, l in ex['files'].items()}, 'funcs': ex['funcs']}


def tool_cost_coverage(dirs) -> dict:
    """The coverage map "repository file → executed lines" from `.coverage*` and the json export.

    Search: coverage map of repository file to executed lines, read coverage from coverage files, which lines were executed

    Formats: the `coverage json` export (`files` → `executed_lines`) and the sqlite `.coverage`
    from `COVERAGE_PROCESS_START` (the `context` table, the `line_bits` column: the `CTR_`
    prefix — zlib-compressed interval text). Coverage paths are matched to the repository by
    the `folder/module.py` tail.
    """
    out = {}
    for root in [str(d) for d in (dirs or []) if d and os.path.isdir(d)]:
        for path in _tool_cost_coverage_files(root):
            for rel, lines in _tool_cost_coverage_read(path).items():
                out.setdefault(rel, set()).update(lines)
    return {k: sorted(v) for k, v in out.items()}


def tool_cost_fit(rows: list) -> dict:
    """The coefficient k (minutes per point) by least squares through zero: `k = Σ c·m / Σ c²`.

    Search: calibrate the coefficient, fit by measurements, minutes per complexity point

    Args:
        rows: `[{'tool', 'complexity', 'minutes'}, …]` — step-by-step runs without tools.

    Returns:
        `{'k', 'rms', 'n', 'rows'}`; in `rows` every row gets a `residual` field; with an
        empty input or zero complexities `k = 0`.
    """
    rows = [dict(r) for r in rows]
    num = sum(float(r['complexity']) * float(r['minutes']) for r in rows)
    den = sum(float(r['complexity']) ** 2 for r in rows)
    k = num / den if den else 0.0
    for r in rows:
        r['residual'] = round(float(r['minutes']) - k * float(r['complexity']), 2)
    rms = (sum(r['residual'] ** 2 for r in rows) / len(rows)) ** 0.5 if rows else 0.0
    return {'k': round(k, 4), 'rms': round(rms, 2), 'n': len(rows), 'rows': rows}


def tool_cost_load_calibration(path: str) -> dict:
    """Calibration from a file: ready rows are fitted on the spot, a ready `k` is taken as it is.

    Search: load calibration from a file, fit rows or take a ready coefficient, read the cost calibration
    """
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    if isinstance(data, dict) and data.get('k'):
        return {'k': float(data['k']), 'rms': float(data.get('rms') or 0.0), 'n': 0, 'rows': []}
    rows = data.get('rows', []) if isinstance(data, dict) else data
    return tool_cost_fit(rows) if isinstance(rows, list) else {}


def tool_cost_run_report(paths, repo: str = '', calibration: dict | None = None,
                         coverage_dirs=None, blame: bool = True) -> dict:
    """The report over runs: the measure, time on tool steps, the creation price, the path without them.

    Search: report over runs with measure and time, creation price and path without tool steps, cost report of the runs

    "Without tools" = measured − tool-step time + Σ creation minutes; per tool — the complexity
    of the executed part and (with a calibration carrying `k`) the creation estimate.
    Coverage is searched by default in the run's working folder (its `cwd` from the transcript)
    and next to the transcript file.
    """
    calibration = calibration or {}
    k = float(calibration.get('k') or 0.0)
    report = {'repo': repo, 'calibrated': bool(k), 'k': k, 'rms': calibration.get('rms', 0.0),
              'runs': [], 'tools': {}}
    cache = {}
    for run in tool_cost_parse(paths, repo):
        cov = tool_cost_coverage(coverage_dirs if coverage_dirs is not None
                                 else [run['cwd'], os.path.dirname(run['file'])])
        tools = {}
        for step in run['steps']:
            share = step['seconds'] / max(1, len(step['calls']))
            for tool, funcs in step['calls']:
                slot = tools.setdefault(tool, {'calls': 0, 'seconds': 0.0, 'funcs': set()})
                slot['calls'] += 1
                slot['seconds'] += share
                slot['funcs'] |= {f or '' for f in funcs}
        rows = []
        for tool, slot in sorted(tools.items()):
            key = (tool, frozenset(slot['funcs']))
            if key not in cache:
                cache[key] = tool_cost_complexity(tool, repo, sorted(slot['funcs']), cov, blame)
            cx = cache[key]
            rows.append({'tool': tool, 'calls': slot['calls'],
                         'seconds': round(slot['seconds'], 1), 'source': cx['source'],
                         'points': cx['points'], 'lines': cx['lines'],
                         'branches': cx['branches'], 'integrations': cx['integrations'],
                         'pitfalls': cx['pitfalls'], 'creation_min': round(k * cx['points'], 1)})
        tool_seconds = sum(s['seconds'] for s in run['steps'] if s['calls'])
        creation_min = sum(r['creation_min'] for r in rows)
        run.update({'measured_s': run['measured_s'], 'tool_seconds': round(tool_seconds, 1),
                    'creation_min': round(creation_min, 1),
                    'without_tools_s': round(run['measured_s'] - tool_seconds
                                             + creation_min * 60, 1),
                    'tools': rows})
        del run['steps']
        for row in rows:
            agg = report['tools'].setdefault(
                row['tool'], dict(row, calls=0, seconds=0.0, creation_min=0.0))
            agg['calls'] += row['calls']
            agg['seconds'] = round(agg['seconds'] + row['seconds'], 1)
            agg['creation_min'] = round(agg['creation_min'] + row['creation_min'], 1)
        report['runs'].append(run)
    return report


def tool_cost_text(report: dict) -> str:
    """The human report: per run — a header and a tool table, on top — the summary.

    Search: human cost report per run, header and tool table with summary, render the cost report as text
    """
    out = [f'repository: {report["repo"]}' if report.get('repo') else 'repository: —',
           f'coefficient: {report["k"]} min/point' if report['calibrated']
           else 'coefficient not calibrated']
    for run in report['runs']:
        out.append('')
        out.append(f'=== {os.path.basename(run["file"])}: measured {run["measured_s"]} s, '
                   f'tool steps {run["tool_seconds"]} s'
                   + (f', creation ≈ {run["creation_min"]} min, '
                      f'without tools ≈ {run["without_tools_s"]} s'
                      if report['calibrated'] else ''))
        out.append(f'{"tool":<32}{"calls":>5}{"step,s":>8}{"points":>8}'
                   f'{"lines":>7}{"br":>6}{"traps":>6}  source')
        for row in sorted(run['tools'], key=lambda r: -r['points']):
            out.append(f'{row["tool"]:<32}{row["calls"]:>5}{row["seconds"]:>8.1f}'
                       f'{row["points"]:>8}{row["lines"]:>7}{row["branches"]:>6}'
                       f'{row["pitfalls"]:>6}  {row["source"]}'
                       + (f' → {row["creation_min"]} min' if report['calibrated'] else ''))
    if len(report['runs']) > 1:
        out.append('')
        out.append('=== summary: all runs, tools by complexity')
        for tool, agg in sorted(report['tools'].items(), key=lambda kv: -kv[1]['points'])[:15]:
            out.append(f'  {tool:<32}{agg["points"]:>7} points  {agg["calls"]} calls')
    return '\n'.join(out)


def _main(argv=None) -> int:
    """CLI: a report over transcripts or the coefficient fit from a calibration file.

    Search: cost report from the command line, report over transcripts or fit calibration as cli, run the tool cost report
    """
    ap = argparse.ArgumentParser(prog='tool_cost', description=__doc__.splitlines()[0])
    ap.add_argument('paths', nargs='+', help='transcripts .jsonl or a folder of them; '
                                            'for `fit` — calibration.json')
    ap.add_argument('--repo', default='', help='the tools repository; '
                                               'empty — this Clacoto')
    ap.add_argument('--calibration', default='', help='calibration json: rows '
                                                      '(tool, complexity, minutes) or k')
    ap.add_argument('--coverage', nargs='*', default=None,
                    help='folders with .coverage*/coverage.json; empty — the cwd of the run and nearby')
    ap.add_argument('--no-blame', action='store_true', help='do not count traps by git blame')
    ap.add_argument('--json', action='store_true', help='machine output')
    args = ap.parse_args(argv)
    if args.paths[0] == 'fit':
        cal = tool_cost_load_calibration(args.paths[1] if len(args.paths) > 1 else '')
        if not cal:
            print('no calibration file or it is empty')
            return 2
        print(f'k = {cal["k"]} min/point, rms = {cal["rms"]} min, rows {cal["n"]}')
        for r in cal['rows']:
            print(f'  {r.get("tool", "?"):<32} {r["complexity"]:>7} points '
                  f'{r["minutes"]:>7} min  residual {r["residual"]:+}')
        return 0
    checkout = config_root_layer_checkout(__file__)
    repo = args.repo or (str(checkout) if checkout is not None else '')
    if not repo:
        print('no clacoto checkout beside the installed package — pass --repo PATH '
              'to measure tool complexity', file=sys.stderr)
    report = tool_cost_run_report(args.paths, repo=repo,
                                  calibration=tool_cost_load_calibration(args.calibration),
                                  coverage_dirs=args.coverage, blame=not args.no_blame)
    print(json.dumps(report, ensure_ascii=False) if args.json else tool_cost_text(report))
    return 0


# --------------------------------------------------------------------------- private


def _tool_cost_expand(paths) -> list:
    """Transcripts from the arguments: files as they are, folders — `*.jsonl` in alphabetical order."""
    out = []
    for p in paths or []:
        p = str(p)
        if os.path.isdir(p):
            out += sorted(str(x) for x in Path(p).glob('*.jsonl'))
        elif os.path.isfile(p):
            out.append(p)
    return out


def _tool_cost_content(d: dict) -> list:
    """The message blocks of a transcript line: a list, or empty when the content is folded otherwise."""
    content = (d.get('message') or {}).get('content')
    return content if isinstance(content, list) else []


def _tool_cost_ts(value) -> float:
    """The ISO timestamp of a transcript line in seconds; without it — 0."""
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return 0.0


def _tool_cost_file(repo: str, tool: str) -> str:
    """The tool's file in the repository: `ns_.mod` → `repo/ns_/mod.py`; absent — empty."""
    if not repo or not tool or '.' not in tool:
        return ''
    path = os.path.join(repo, *tool.split('.')) + '.py'
    return path if os.path.isfile(path) else ''


def _tool_cost_tree(path: str):
    """The AST of a repository file: a per-process cache, a broken file — None."""
    cache = _tool_cost_tree.__dict__.setdefault('cache', {})
    if path not in cache:
        try:
            cache[path] = ast.parse(Path(path).read_text(encoding='utf-8'))
        except (OSError, SyntaxError):
            cache[path] = None
    return cache[path]


def _tool_cost_module(path: str) -> dict:
    """Parsing a module for the graph: defs (functions and classes), imports, the file's top lines.

    An import inside `try:` with an `ImportError` handler is optional: the graph does not go
    into it (where the library is not installed the code did not execute), but the top lines
    stay — the try itself executes at import.
    """
    tree = _tool_cost_tree(path)
    imports, defs, top = {}, {}, set()
    if tree is None:
        return {'imports': imports, 'defs': defs, 'top': []}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            defs[node.name] = node
            top.add(node.lineno)
            continue
        skip = _tool_cost_optional(node)
        for sub in ast.walk(node):
            if isinstance(sub, ast.ImportFrom):
                for a in sub.names:
                    if id(sub) not in skip:
                        imports[a.asname or a.name] = (sub.module or '', a.name)
            elif isinstance(sub, ast.Import):
                for a in sub.names:
                    if id(sub) not in skip:
                        imports[a.asname or a.name.split('.')[0]] = (a.name, '')
            if hasattr(sub, 'lineno'):
                top.update(range(sub.lineno, getattr(sub, 'end_lineno', sub.lineno) + 1))
    return {'imports': imports, 'defs': defs, 'top': sorted(top)}


def _tool_cost_optional(node) -> set:
    """Identities of the import nodes under a `try:` with an ImportError handler — optional."""
    out = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Try) and any(
                h.type is not None and 'ImportError' in ast.dump(h.type) for h in sub.handlers):
            for inner in ast.walk(sub):
                if isinstance(inner, (ast.Import, ast.ImportFrom)):
                    out.add(id(inner))
    return out


def _tool_cost_def_lines(node) -> set:
    """The definition's lines: a function — the whole body, a class — the header and fields, not methods."""
    if not isinstance(node, ast.ClassDef):
        return set(range(node.lineno, getattr(node, 'end_lineno', node.lineno) + 1))
    out = {node.lineno}
    for item in node.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        out.update(range(item.lineno, getattr(item, 'end_lineno', item.lineno) + 1))
    return out


def _tool_cost_graph(tool: str, repo: str, funcs: list) -> dict:
    """The static transitive call graph inside the repository from the tool's entries.

    The entry is a named function, and with an empty list — the module's CLI entry (`main`),
    and if even that is absent — all public functions of the module. The top lines of every
    touched file count as executed: import executes the module. Foreign modules do not enter
    the graph.
    """
    files, funcs_seen, queue = {}, set(), []
    entry_file = _tool_cost_file(repo, tool)
    if not entry_file:
        return {'files': files, 'funcs': funcs_seen}
    mod = _tool_cost_module(entry_file)
    stem = tool.rsplit('.', 1)[-1]
    starts = [f for f in funcs if f in mod['defs']] \
        or [f for f in TOOL_COST_MAINS if f in mod['defs']] \
        or [n for n in mod['defs'] if n == stem or n.startswith(stem + '_')]
    rel0 = os.path.relpath(entry_file, repo).replace(os.sep, '/')
    files.setdefault(rel0, set()).update(mod['top'])
    queue.append((rel0, entry_file, set(starts)))
    while queue and len(funcs_seen) < TOOL_COST_MAX_FUNCS and len(files) <= TOOL_COST_MAX_FILES:
        rel, path, wanted = queue.pop()
        m = _tool_cost_module(path)
        for name in sorted(wanted):
            node = m['defs'].get(name)
            if node is None or f'{rel}:{name}' in funcs_seen:
                continue
            funcs_seen.add(f'{rel}:{name}')
            files.setdefault(rel, set()).update(_tool_cost_def_lines(node))
            for call in ast.walk(node):
                if not isinstance(call, ast.Call):
                    continue
                target = _tool_cost_resolve(call, m)
                if not target:
                    continue
                t_mod, t_name = target
                if not t_mod:
                    queue.append((rel, path, {t_name}))
                    continue
                t_path = _tool_cost_file(repo, t_mod)
                t_func = t_name
                if not t_path and t_name and _tool_cost_file(repo, f'{t_mod}.{t_name}'):
                    # `from pkg import obj`, obj is a module or a function of the package.
                    t_path, t_func = _tool_cost_file(repo, f'{t_mod}.{t_name}'), ''
                if not t_path:
                    continue
                t_rel = os.path.relpath(t_path, repo).replace(os.sep, '/')
                files.setdefault(t_rel, set()).update(_tool_cost_module(t_path)['top'])
                if t_func:
                    queue.append((t_rel, t_path, {t_func}))
    return {'files': files, 'funcs': funcs_seen}


def _tool_cost_resolve(call: ast.Call, mod: dict):
    """Where the call points: (`module`, `function`) — local defs or an import; none — None."""
    fn = call.func
    if isinstance(fn, ast.Name):
        if fn.id in mod['defs']:
            return ('', fn.id)
        return mod['imports'].get(fn.id)
    if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
        base = mod['imports'].get(fn.value.id)
        if base and not base[1]:
            return (base[0], fn.attr)  # `import ns_.mod` → `ns_.mod.func()`
        if base and base[1]:
            return (f'{base[0]}.{base[1]}', fn.attr)  # `from pkg import obj` → `obj.func()`
        return None
    return None


def _tool_cost_logical(path: str, lines) -> int:
    """Logical lines from a set of physical ones: without blank and pure-comment ones."""
    try:
        text = Path(path).read_text(encoding='utf-8').splitlines()
    except OSError:
        return 0
    return sum(1 for ln in set(lines) if 0 < ln <= len(text)
               and text[ln - 1].strip() and not text[ln - 1].lstrip().startswith('#'))


def _tool_cost_branches(node) -> int:
    """Cyclomatics of a definition: 1 + decisions; `and`/`or` — (members − 1) each."""
    n = 1
    decision_types = tuple(t for t in (getattr(ast, name, None) for name in
                                       ('If', 'IfExp', 'For', 'AsyncFor', 'While',
                                        'ExceptHandler', 'comprehension', 'match')) if t)
    for sub in ast.walk(node):
        if isinstance(sub, decision_types):
            n += 1
        elif isinstance(sub, ast.BoolOp):
            n += len(sub.values) - 1
    return n


def _tool_cost_integrations(tree) -> set:
    """The module's external worlds: by import roots and by the git command string constant."""
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            out.add(TOOL_COST_INTEGRATIONS.get(node.module.split('.')[0], ''))
        elif isinstance(node, ast.Import):
            for a in node.names:
                out.add(TOOL_COST_INTEGRATIONS.get(a.name.split('.')[0], ''))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value == 'git' or node.value.startswith('git '):
                out.add('git')
    return {x for x in out if x}


def _tool_cost_pitfalls(repo: str, rel: str, lines) -> int:
    """Executed lines whose last commit is a fix: knowledge bought by an error."""
    blame = _tool_cost_blame(repo, rel)
    if not blame:
        return 0
    subjects = _tool_cost_subjects(repo)
    resolved = {}

    def subject(sha: str) -> str:
        if sha not in resolved:
            # the sha field in blame is strictly 40 columns: at the history boundary «^» takes
            # a column and the tail is cut — a non-existent key is fetched by prefix.
            resolved[sha] = '' if sha == '0' * 40 else (
                subjects.get(sha) or next(
                    (s for k, s in subjects.items() if k.startswith(sha)), ''))
        return resolved[sha]

    return sum(1 for ln in set(lines) if ln in blame
               and TOOL_COST_FIX_RE.search(subject(blame[ln])))


def _tool_cost_blame(repo: str, rel: str) -> dict:
    """Line → the sha of the line's last commit; an unreadable/untracked file — empty."""
    cache = _tool_cost_blame.__dict__.setdefault('cache', {})
    if (repo, rel) not in cache:
        rows = {}
        try:
            proc = subprocess.run(['git', '-C', repo, 'blame', '-l', '-w', '--', rel],
                                  capture_output=True, text=True, timeout=60)
            for i, line in enumerate(proc.stdout.splitlines(), start=1):
                sha = line.lstrip('^').split(' ', 1)[0]  # «^» — the history boundary commit.
                if re.fullmatch(r'[0-9a-f]{7,40}', sha):
                    rows[i] = sha
        except (OSError, subprocess.TimeoutExpired):
            pass
        cache[repo, rel] = rows
    return cache[repo, rel]


def _tool_cost_subjects(repo: str) -> dict:
    """sha → the commit subject over the whole repository history — one `git log` per report."""
    cache = _tool_cost_subjects.__dict__.setdefault('cache', {})
    if repo not in cache:
        rows = {}
        try:
            proc = subprocess.run(['git', '-C', repo, 'log', '--pretty=%H\t%s'],
                                  capture_output=True, text=True, timeout=60)
            for line in proc.stdout.splitlines():
                sha, _, subj = line.partition('\t')
                rows[sha] = subj
        except (OSError, subprocess.TimeoutExpired):
            pass
        cache[repo] = rows
    return cache[repo]


def _tool_cost_coverage_files(root: str) -> list:
    """Coverage files under the run folder: `.coverage*` and `*coverage.json`, without foreign trees."""
    found, walk = set(), [root]
    while walk:
        cur = walk.pop()
        try:
            entries = list(os.scandir(cur))
        except OSError:
            continue
        for e in entries:
            if e.is_dir(follow_symlinks=False):
                if e.name not in ('.git', 'node_modules', '.venv', 'venv', '__pycache__',
                                  'clacoto', 'site-packages'):
                    walk.append(e.path)
            elif e.name == '.coverage' or e.name.startswith('.coverage.') \
                    or (e.name.endswith('.json') and 'coverage' in e.name):
                found.add(e.path)
    return sorted(found)


def _tool_cost_coverage_read(path: str) -> dict:
    """Executed lines of one coverage file: the json export or the sqlite `.coverage`."""
    try:
        with open(path, 'rb') as fh:
            blob = fh.read()
    except OSError:
        return {}
    raw = {}
    if blob[:16] == b'SQLite format 3\x00':
        import sqlite3
        try:
            con = sqlite3.connect(f'file:{path}?mode=ro&immutable=1', uri=True)
            names = {row[0]: row[1] for row in con.execute('SELECT id, path FROM file')}
            for file_id, bits in con.execute('SELECT file_id, line_bits FROM context'):
                if file_id in names and bits is not None:
                    raw.setdefault(names[file_id], set()).update(_tool_cost_ranges(bits))
            con.close()
        except sqlite3.Error:
            return {}
    else:
        try:
            data = json.loads(blob.decode('utf-8', 'replace'))
        except ValueError:
            return {}
        chunks = data.get('data', [data]) if isinstance(data, dict) else []
        for chunk in chunks:
            files = (chunk.get('files') or (data.get('files') if isinstance(data, dict) else {}))
            for fname, info in (files or {}).items():
                raw.setdefault(fname, set()).update(info.get('executed_lines') or [])
    out = {}
    for fname, lines in raw.items():
        rel = _tool_cost_cov_rel(fname)
        if rel:
            out.setdefault(rel, set()).update(lines)
    return out


def _tool_cost_cov_rel(fname: str) -> str:
    """A coverage path → the relative path in the repository: the `folder/module.py` tail."""
    parts = str(fname).replace(os.sep, '/').rstrip('/').split('/')
    for i in range(len(parts) - 1, 0, -1):
        if parts[i].endswith('.py') and re.fullmatch(r'[A-Za-z0-9_]+', parts[i - 1] or ''):
            return '/'.join(parts[i - 1:i + 1])
    return ''


def _tool_cost_ranges(bits) -> list:
    """The `line_bits` column of the sqlite coverage: `CTR_` + zlib text `1,3-7,…` or plain text."""
    if isinstance(bits, memoryview):
        bits = bits.tobytes()
    text = ''
    if isinstance(bits, bytes):
        if bits.startswith(b'CTR_'):
            try:
                text = zlib.decompress(bits[4:]).decode('ascii')
            except zlib.error:
                return []
        else:
            text = bits.decode('ascii', 'ignore')
    elif isinstance(bits, str):
        text = bits
    out = []
    for piece in text.replace('\n', ',').split(','):
        piece = piece.strip()
        if not piece:
            continue
        if '-' in piece:
            a, _, b = piece.partition('-')
            try:
                out += range(int(a), int(b) + 1)
            except ValueError:
                pass
        elif piece.isdigit():
            out.append(int(piece))
    return out


if __name__ == '__main__':
    sys.exit(_main())
