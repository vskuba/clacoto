"""The loop drill harness: prove `query -> tool` end to end in one throwaway project.

Search: tool loop drill harness, headless claude sessions drill, drill journal isolation,
loop chain steps table, throwaway project tool loop
Documentation: tool_loop

The live audit of 21.12 (the report the lead keeps outside this repository) measured every link of the
tool loop on the real machine and found the chain silent, not broken: searches and misses ARE
recorded, but zero candidates ever mature (the memory-create rows freeze `sessions`/`days` at 1/1),
the Stop nudge never fired and left no trace, no tool was ever created by the loop, and no
loop-created tool was ever found again. This harness is how the lead re-runs that chain ON PURPOSE
after the fixes land: one throwaway project, `--sessions N` headless Claude Code runs of the same
need, and a step table that says which link answered and where the chain stopped.

    cct tool_.tool_loop_drill run --need "<phrase>" --sessions 3 [--keep] [--json]
    cct tool_.tool_loop_drill run --need "<phrase>" --claude /path/to/fake-claude   # a stub run

What it does:

1. **project** — a fresh temp directory becomes a project: `git init`, a tiny README, the
   `.clacoto/` layer laid out by the base's own setup (`project_files_init`), and a drill marker
   (`.clacoto/drill.json` plus `CLACOTO_DRILL=1` in the environment) so the run is recognizable
   after the fact;
2. **settings** — the drill project carries its OWN settings file with the create maturity lowered
   (occurrences 3, sessions 2, days at the store floor), exported through `CLACOTO_SETTINGS_FILE`:
   `~/.config/clacoto/settings.json` is never opened for writing, and a stale machine-wide
   `loop.universal_checkout` cannot poison the run;
3. **sessions** — N headless runs of `claude -p "<prompt that needs the missing tool>"
   --output-format json`, each with its own session id. If no tool exists after them, the harness
   asks the creation hook for its auto-mode block reason and gives the LAST miss session one
   resumed turn (`claude -p "<reason>" --resume <same session id>`) to act on it; then one more
   session with the same need, which is the one that must FIND the tool the loop created. (A
   four-argument runner compatibility stub still receives the extra turn as a fresh prompt.)
4. **evidence** — every step is read back from the drill's own journal, named by the audit's
   labels: `N1 miss` -> `N4 candidate` -> `matured` -> `N5/N6 loop.verdict` -> `N7 created` ->
   `N8 found`, plus the isolation check;
5. **report** — a step table PASS/FAIL with the first failing step; the project is removed at the
   end unless `--keep`.

A session's environment carries every redirect except `HOME`: Claude Code needs its own home for
its credentials and its plugins, and the harness's private home is used only when the harness asks
the creation hook a question in its own process. The one machine file a live drill may still touch
is the nudge's throttle state (`~/.cache/clacoto/usage/loop-asks.json`, no path knob) — it gains a
row per drill session id, which is evidence of the fire rather than a statistic.

Two inputs of the report are quieted rather than redirected, because the machine's history would
otherwise speak louder than the drill: the search memory (`TOOL_FIND_MEMORY=0`) and the board
cards' retro store, which an installed extension folds into the CREATE list as contributed signals
(`DSH_HOME` pointed at the drill's empty home — the machine's own store is neither read nor moved).
On the audited machine that is the difference between a report of one candidate — the drill's — and
a report of 1 575 machine rows in which the drill's intent drowns.

⚠ Isolation is by PATH, not by the synthetic flag. Marking the drill `TOOL_USAGE_SYNTHETIC=1`
would hide its records from the statistics — and would also hide them from the decisions engine
and from the Stop nudge, which is exactly the link under test. So the harness redirects every
store the loop reads and writes (`TOOL_USAGE_FILE`, `CLACOTO_JOURNAL_FILE`, `TOOL_MISSING_FILE`,
`TOOL_FIND_JOURNAL_FILE`, `TOOL_USAGE_DECISIONS_STATE`, `TOOL_USAGE_DECISIONS_PENDING`,
`CLACOTO_SETTINGS_FILE`) into the drill directory: the drill's records are live INSIDE the drill
and never reach the machine's stream, which is what "excluded from the statistics of real
projects" has to mean for a run that must itself mature. The `isolation` step proves it: it counts
the lines naming the drill in the machine's own stores, and none may be there.

The harness never starts a model on its own account: the session runner is an injectable callable,
the tests pass a stub, and the default runner is used only when the lead asks for it.
"""
import argparse
import inspect
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

# The step table, in the order the chain runs. `audit` is the live audit's label for the link,
# so a report line reads against the audit's step names without a key to carry.
TOOL_LOOP_DRILL_STEPS = (
    {'id': 'setup', 'audit': 'S0', 'label': 'drill project: git, README, .clacoto, marker'},
    {'id': 'settings', 'audit': 'cfg', 'label': 'drill settings lower create maturity'},
    {'id': 'miss', 'audit': 'N1', 'label': 'a search miss was recorded for the need'},
    {'id': 'candidate', 'audit': 'N4', 'label': 'the intent became a CREATE candidate'},
    {'id': 'matured', 'audit': 'maturity', 'label': 'the candidate matured and got a name'},
    {'id': 'verdict', 'audit': 'N5/N6', 'label': 'the loop journaled its Stop verdict'},
    {'id': 'created', 'audit': 'N7', 'label': 'a tool with its test appeared in the project'},
    {'id': 'found', 'audit': 'N8', 'label': 'the final session found the tool via cct find'},
    {'id': 'isolation', 'audit': 'iso', 'label': 'nothing reached the machine stores'},
)
# The environment marker of a drill run and the marker file inside the project. Together they say
# "these records came from a drill" wherever a reader looks (the journal itself stays clean only
# because the stores are redirected — see the module docstring).
TOOL_LOOP_DRILL_ENV = 'CLACOTO_DRILL'
TOOL_LOOP_DRILL_MARKER = '.clacoto/drill.json'
# The project label of a drill: every record carries it, so a leaked line is attributable.
TOOL_LOOP_DRILL_LABEL_PREFIX = 'drill-'
# The store paths the drill keeps inside its own directory, by environment name.
TOOL_LOOP_DRILL_STORE_ENV = ('TOOL_USAGE_FILE', 'CLACOTO_JOURNAL_FILE', 'CLACOTO_JOURNAL_DIR',
                             'TOOL_MISSING_FILE', 'TOOL_FIND_JOURNAL_FILE',
                             'TOOL_USAGE_DECISIONS_STATE', 'TOOL_USAGE_DECISIONS_PENDING',
                             'CLACOTO_SETTINGS_FILE', 'CLACOTO_PROJECTS_FILE')
# The extra redirect the harness uses for ITSELF only: the nudge's throttle state
# (`~/.cache/clacoto/usage/loop-asks.json`) has no knob of its own and resolves through HOME, so
# the in-process verdict probe runs under a private home. A child session never gets it — Claude
# Code needs its own home for its credentials and its plugins.
TOOL_LOOP_DRILL_PRIVATE_HOME = 'HOME'
# The probe markers cleared for the run: one inherited from the caller would mark the drill
# synthetic, and a synthetic session is the first thing the Stop hook releases on.
TOOL_LOOP_DRILL_CLEARED_ENV = ('DSH_SHELL', 'TOOL_USAGE_SYNTHETIC', 'CLACOTO_USAGE_PROBE')
# The search memory read side is switched off for the run (`TOOL_FIND_MEMORY=0`). A fresh project
# has no memory of its own, but the decisions engine also folds the MACHINE's learned outcomes
# into the CREATE list, and in a live drill those foreign rows can outweigh the drill's own intent
# (measured: 48 candidates seen against 3 events of the drill, the top one unrelated to the need).
# The drill tests `miss -> candidate -> matured -> verdict -> created -> found` on its own need, so
# the report must hold only what the drill's journal says.
TOOL_LOOP_DRILL_MEMORY_ENV = ('TOOL_FIND_MEMORY', '0')
# The other contribution the machine makes to a project's report: the board cards' retro records,
# folded in as CREATE candidates by the installed extension's `usage_signals` provider (1 575 rows
# on the audited machine — more than a drill project can produce in a day, and they outrank the
# drill's own intent). The provider reads its store under `DSH_HOME`, so the drill points that at
# its own private home: an empty store, a report made of the drill's journal alone. The cards'
# signals themselves stay where they are — the drill reads nothing of theirs and writes nothing.
TOOL_LOOP_DRILL_HOME_ENV = ('DSH_HOME',)
# What the drill switches off in the environment, and why one line says it in the report.
TOOL_LOOP_DRILL_QUIETED = (TOOL_LOOP_DRILL_MEMORY_ENV,)
# The machine stores scanned for drill records: none of them may hold one. A file's SIZE is not
# compared — the journal is shared with every other session of the machine and moves on its own;
# what must stay at zero is the number of lines that name the drill.
TOOL_LOOP_DRILL_MACHINE_STORES = (
    ('CLACOTO_JOURNAL_FILE', '.cache/clacoto/journal/events.jsonl'),
    ('TOOL_USAGE_FILE', '.cache/tool_usage/usage.jsonl'),
    ('TOOL_MISSING_FILE', '.cache/tool_usage/missing.jsonl'),
    ('TOOL_FIND_JOURNAL_FILE', '.cache/claude_recipe_show/recipes.jsonl'),
    ('CLACOTO_PROJECTS_FILE', '.cache/claude_recipe_show/projects.json'))
# The creation thresholds the drill asks for: three misses, two sessions, and no spread in days
# demanded. `loop.create_min_days` cannot be stored below 1 (the row's bounds are 1..1000, and an
# out-of-bounds stored value falls back to the default 2), so the drill stores the floor 1 — a
# cluster with any event spans at least one day, which is the same requirement satisfied.
TOOL_LOOP_DRILL_CREATE_MIN_OCCURRENCES = 3
TOOL_LOOP_DRILL_CREATE_MIN_SESSIONS = 2
TOOL_LOOP_DRILL_CREATE_MIN_DAYS = 1
# The drill must not be throttled out of its own run: no quiet window, an ask per session, the
# daily cap raised, and the project tool created without a human in the loop.
TOOL_LOOP_DRILL_ASK_EVERY = 1
TOOL_LOOP_DRILL_DAILY_MAX = 20
# How many sessions the drill runs by default (the audit's maturity floor is 3 occurrences).
TOOL_LOOP_DRILL_SESSIONS_DEFAULT = 3
# Nobody sits at a headless session to press Yes: what a drill session does (search, write the tool,
# run its test) is allowed by name, or the first refused `cct find` breaks the chain on its own.
TOOL_LOOP_DRILL_ALLOW = ('--permission-mode', 'acceptEdits', '--allowedTools',
                         ','.join(['Read', 'Write', 'Edit', 'Skill'] + [
                             f'Bash({word}:*)' for word in (
                                 'cct', 'cd', 'python', 'python3', 'pytest', 'ls', 'cat', 'mkdir')]))
# Seconds one headless session is allowed before the harness calls it dead.
TOOL_LOOP_DRILL_SESSION_TIMEOUT = 900
# The scaffold files `init` lays out: none of them is a tool the loop created.
TOOL_LOOP_DRILL_SCAFFOLD_MODULES = {'hello_world'}
# Words long enough to carry meaning when a step matches a query against the need.
TOOL_LOOP_DRILL_TOKEN_MIN = 3
# A step's evidence line is read in a terminal: wrap it there, not in the report file.
TOOL_LOOP_DRILL_DETAIL_WIDTH = 84
# The error text of a dead session is one line in the report: parsed from the CLI's JSON when it
# says is_error, else the last meaningful stderr line. The cap carries the provider's message
# without dumping the whole stderr.
TOOL_LOOP_DRILL_ERROR_CAP = 400
# Stderr banners that are noise, not the cause of a failed session.
TOOL_LOOP_DRILL_STDERR_WARNINGS = ('claude.ai connectors are disabled',)
# Variables that override the claude.ai login inside the headless sessions.
TOOL_LOOP_DRILL_AUTH_ENV = ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL')
# The report note when one of those variables is set and --login-auth was not asked for.
TOOL_LOOP_DRILL_AUTH_NOTE = ('an API key in the environment overrides the claude.ai login; '
                             'rerun with --login-auth to drop it for the drill sessions')


def tool_loop_drill_settings() -> dict:
    """The drill project's own settings rows: lowered create maturity, no throttle, auto create.

    Search: drill settings create maturity, drill loop thresholds, throwaway project loop settings

    Returns:
        dict: `{key: value}` for `<drill>/settings.json` — the create thresholds
        (occurrences / sessions / days), `loop.enabled`, the throttle and quiet window switched
        off for the run, and `loop.create_mode` on `auto` so the Stop verdict can create without
        a human waiting in a headless session.
    """
    return {
        'loop.enabled': True,
        'loop.create_min_occurrences': TOOL_LOOP_DRILL_CREATE_MIN_OCCURRENCES,
        'loop.create_min_sessions': TOOL_LOOP_DRILL_CREATE_MIN_SESSIONS,
        'loop.create_min_days': TOOL_LOOP_DRILL_CREATE_MIN_DAYS,
        'loop.ask_every': TOOL_LOOP_DRILL_ASK_EVERY,
        'loop.daily_max': TOOL_LOOP_DRILL_DAILY_MAX,
        'loop.quiet_hours': '',
        'loop.create_mode': 'auto',
    }


def tool_loop_drill_paths(root) -> dict:
    """The drill's store paths: every journal, registry and settings file inside the project.

    Search: drill journal paths layout, drill store redirection paths, drill settings file path

    Args:
        root: the drill project root.

    Returns:
        dict: `{'root', 'journal', 'usage', 'missing', 'find', 'state', 'pending', 'settings',
        'projects', 'home', 'marker', 'report'}` — paths as strings; `home` is the private home the harness
        uses for its own verdict probe (the nudge's throttle state has no path knob).
    """
    root = Path(root)
    journal_dir = root / '.clacoto' / 'journal'
    usage_dir = root / '.clacoto' / 'usage'
    home = root / '.drill-home'
    return {'root': str(root),
            'journal': str(journal_dir / 'events.jsonl'),
            'journal_dir': str(journal_dir),
            'usage': str(journal_dir / 'usage.jsonl'),
            'missing': str(journal_dir / 'missing.jsonl'),
            'find': str(journal_dir / 'recipes.jsonl'),
            'state': str(usage_dir / 'decisions.json'),
            'pending': str(usage_dir / 'pending.json'),
            'signals': str(usage_dir / 'retro-signals.jsonl'),
            'settings': str(root / '.clacoto' / 'settings.json'),
            'projects': str(journal_dir / 'projects.json'),
            'marker': str(root / TOOL_LOOP_DRILL_MARKER),
            'report': str(root / '.clacoto' / 'drill-report.json'),
            'home': str(home)}


def tool_loop_drill_env(root, name: str = '', login_auth: bool = False) -> dict:
    """The environment overlay a drill session runs under: isolated stores, drill label, markers.

    Search: drill environment overlay, redirect usage journal for a drill, CLACOTO_DRILL env

    Args:
        root: the drill project root.
        name: the project label; empty — `tool_loop_drill_name(root)`.
        login_auth: drop `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` and `ANTHROPIC_BASE_URL` from
            the headless sessions' environment (the overlay marks them `None`, which the runner
            removes from the child environment).

    Returns:
        dict: the overlay to merge into a child environment — the store paths of
        `tool_loop_drill_paths`, `CLACOTO_NAME` (the journal's project label, which must equal the
        directory name because the Stop hook reads the project out of the path), `CLACOTO_DRILL=1`,
        and the probe markers emptied. `HOME` is deliberately NOT moved: a real Claude Code session
        needs its own home for its credentials and its plugin.
    """
    paths = tool_loop_drill_paths(root)
    overlay = {
        'CLACOTO_NAME': name or tool_loop_drill_name(root),
        TOOL_LOOP_DRILL_ENV: '1',
        'TOOL_USAGE_FILE': paths['usage'],
        'CLACOTO_JOURNAL_FILE': paths['journal'],
        'CLACOTO_JOURNAL_DIR': paths['journal_dir'],
        'TOOL_MISSING_FILE': paths['missing'],
        'TOOL_FIND_JOURNAL_FILE': paths['find'],
        'TOOL_USAGE_DECISIONS_STATE': paths['state'],
        'TOOL_USAGE_DECISIONS_PENDING': paths['pending'],
        'CLACOTO_SETTINGS_FILE': paths['settings'],
        'CLACOTO_PROJECTS_FILE': paths['projects'],     # a drill is no project of the machine
        # The drill must not be read as a probe. `DSH_SHELL=1` in the environment of whoever starts
        # the drill (a card shell, a CI job) would mark every record of the drill synthetic — and
        # the Stop hook releases silently on a synthetic session, which is the very link under test.
        # The machine's statistics are protected by the redirected stores, not by this flag.
        **{key: '' for key in TOOL_LOOP_DRILL_CLEARED_ENV},
        **{key: value for key, value in TOOL_LOOP_DRILL_QUIETED},
        **{key: paths['home'] for key in TOOL_LOOP_DRILL_HOME_ENV},
    }
    if login_auth:
        overlay.update({key: None for key in TOOL_LOOP_DRILL_AUTH_ENV})
    return overlay


def tool_loop_drill_name(root) -> str:
    """The drill's project label: the directory name, or the marker's when it differs.

    Search: drill project label name, drill journal project name, throwaway project label

    A fresh label per run keeps the drill's clusters apart from every other project's, and the
    `drill-` prefix says what the records are wherever a reader sees them. The label of an
    already-created project is read back from its marker, so a re-run of the evidence steps
    judges the same stream.

    Args:
        root: the drill project root.

    Returns:
        str: the label — the marker's when the project was built by this harness, else the
        directory name with the `drill-` prefix.
    """
    root = Path(root)
    marker = root / TOOL_LOOP_DRILL_MARKER
    if marker.is_file():
        try:
            data = json.loads(marker.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        label = str(data.get('project') or '').strip()
        if label:
            return label
    return f'{TOOL_LOOP_DRILL_LABEL_PREFIX}{root.name}'


def tool_loop_drill_prompts(need: str, steps=None) -> dict:
    """The two prompts of a drill: the miss prompt (N sessions) and the find prompt (the last).

    `steps` — the agent's explicit atomic actions (an item may start with `agent:`): the prompts
    then tell the session to send these steps in one `cct find` call, so the drill proves the
    agent split instead of the old connector cut. Without `steps` the one-action control prompt
    stays byte-identical to the original drill.

    Search: drill session prompts, prompt that needs the missing tool, final drill find prompt

    Both prompts name `cct find` outright: the drill tests the loop, not the agent's imagination,
    and the miss prompt forbids writing code — a session that invents a tool on its own would
    fake the step the loop is supposed to earn.

    Args:
        need: the phrase the project has no tool for.

    Returns:
        dict: `{'miss': str, 'final': str}`.
    """
    need = str(need or '').strip() or 'summarize yesterday deploys'
    if steps:
        items = [str(one) for one in steps if str(one or '').strip()]
        command = 'cct find ' + ' '.join(shlex.quote(one) for one in items)
        from clacoto.tool_.tool_find_steps import TOOL_FIND_STEPS_INSTRUCTION
        miss = (f'This project has no tool for: "{need}".\n'
                f'{TOOL_FIND_STEPS_INSTRUCTION}\n'
                f'From the project root run exactly:\n{command}\n'
                f'Read what it lists. If a listed tool genuinely does this, run it and show the '
                f'output. If none fits, reply with exactly NONE and stop: do not write code, '
                f'do not create any file.')
        final = (f'I need this again: "{need}".\n'
                 f'From the project root run exactly:\n{command}\n'
                 f'Name the single best tool per searched step it lists (module and why it fits) '
                 f'and run it if it is safe to run. If nothing fits, reply with exactly NONE.')
        return {'miss': miss, 'final': final}
    miss = (f'This project has no tool for: "{need}".\n'
            f'From the project root run `cct find "{need}"` and read what it lists.\n'
            f'If a listed tool genuinely does this, run it and show the output. If none fits, '
            f'reply with exactly NONE and stop: do not write code, do not create any file.')
    final = (f'I need this again: "{need}".\n'
             f'From the project root run `cct find "{need}"`. Name the single best tool it lists '
             f'(module and why it fits) and run it if it is safe to run. If nothing fits, reply '
             f'with exactly NONE.')
    return {'miss': miss, 'final': final}


def tool_loop_drill_create(need: str, base: str = '', name: str = '',
                           sessions: int = TOOL_LOOP_DRILL_SESSIONS_DEFAULT,
                           login_auth: bool = False) -> dict:
    """Create the throwaway drill project: git init, a README, the layer's own setup, the marker.

    Search: create throwaway drill project, drill project git init, drill marker file

    Args:
        need: the phrase under drill (it seeds the label and the marker).
        base: where to create it; empty — the temporary directory (`TMPDIR`).
        name: the project directory to create; empty — `drill-<slug of the need>-<stamp>`.
        sessions: planned miss sessions (stored for the report header and the marker).
        login_auth: drop the API-key/auth variables from the headless sessions' environment.

    Returns:
        dict: the run context `{'root', 'name', 'need', 'sessions', 'paths', 'env', 'scaffold',
        'machine', 'created_t'}` — `scaffold` the tool files `init` laid out, `machine` the
        store paths to scan for leaks once the run is over.

    Raises:
        RuntimeError: the directory or the git repository could not be created.
    """
    base = Path(base or tempfile.mkdtemp(prefix='clacoto-drill-'))
    base.mkdir(parents=True, exist_ok=True)
    root = base / (name or f'{TOOL_LOOP_DRILL_LABEL_PREFIX}{_drill_slug(need)}'
                   f'-{time.strftime("%m%d%H%M%S")}')
    clash = 0
    while root.exists():              # a second drill of the same need inside the same second
        clash += 1
        root = base / f'{root.name}-{clash}'
    root.mkdir(parents=True)
    label = root.name
    (root / 'README.md').write_text(
        f'# Drill project {label}\n\n'
        f'Throwaway checkout for the tool-loop drill. Need under test: "{need}".\n'
        'Delete the directory; nothing here matters.\n', encoding='utf-8')
    _drill_git_init(root)
    from clacoto.project.project_files import project_files_init
    project_files_init(root)
    scaffold = _drill_tool_files(root)
    paths = tool_loop_drill_paths(root)
    Path(paths['home'], '.cache/clacoto/usage').mkdir(parents=True, exist_ok=True)
    Path(paths['journal']).parent.mkdir(parents=True, exist_ok=True)
    Path(paths['signals']).parent.mkdir(parents=True, exist_ok=True)
    Path(paths['state']).parent.mkdir(parents=True, exist_ok=True)
    Path(paths['settings']).parent.mkdir(parents=True, exist_ok=True)
    for store in (paths['journal'], paths['usage'], paths['missing'], paths['find']):
        Path(store).touch()              # an empty store is a store the run can already write into
    _drill_write_settings(paths['settings'], label)
    # The label IS the directory name: `tool_usage_bash_owner` reads the project out of the path,
    # and the Stop hook filters the journal by that name — a label of its own would make every
    # record of the drill invisible to the hook the drill is testing.
    marker = {'drill': True, 'project': label, 'need': need, 'sessions': int(sessions or 0),
              'created': time.strftime('%Y-%m-%dT%H:%M:%S'), 'settings': tool_loop_drill_settings()}
    Path(paths['marker']).write_text(json.dumps(marker, ensure_ascii=False, indent=1) + '\n',
                                     encoding='utf-8')
    return {'root': str(root), 'name': label, 'need': need, 'sessions': int(sessions or 0),
            'paths': paths, 'env': tool_loop_drill_env(root, label, login_auth=login_auth),
            'login_auth': bool(login_auth), 'scaffold': scaffold,
            'machine': _drill_machine_stores(), 'created_t': time.time()}


def tool_loop_drill_runner(claude: str = 'claude', timeout: int = TOOL_LOOP_DRILL_SESSION_TIMEOUT):
    """The default session runner: one headless `claude -p … --output-format json` per session.

    Search: headless claude session runner, claude -p output-format json drill, drill session id

    Args:
        claude: the executable (a path or a name on `PATH`) — a stub binary works the same way.
        timeout: seconds before a session is called dead.

    Returns:
        callable: `run(prompt, cwd, env, session_id, resume=False) -> {'rc', 'session_id',
        'stdout', 'error'}`. The session id is exported as `CLAUDE_CODE_SESSION_ID` as well,
        so every journal record the session leaves carries it even when the CLI has no session
        flag. `resume=True` continues the SAME session with `--resume <session_id>` — the turn
        the auto-mode Stop reason asks for — instead of starting a new one.
    """
    argv_head = shlex.split(str(claude or 'claude')) or ['claude']

    def run(prompt: str, cwd: str, env: dict, session_id: str, resume: bool = False) -> dict:
        """One headless session: run the CLI, report the rc and the session id it used."""
        # A `None` value in the overlay means "remove this inherited variable" (--login-auth).
        merged = {key: value for key, value in {**os.environ, **env}.items()
                  if value is not None}
        merged['CLAUDE_CODE_SESSION_ID'] = session_id
        head = [*argv_head, '-p', prompt, '--output-format', 'json', *TOOL_LOOP_DRILL_ALLOW]
        if resume:
            attempts = [*head, '--resume', session_id]
        else:
            attempts = [*head, '--session-id', session_id]
        fallback = head
        last = {'rc': 127, 'session_id': session_id, 'stdout': '', 'error': 'claude not started'}
        for argv in (attempts, fallback):
            try:
                proc = subprocess.run(argv, cwd=str(cwd), env=merged, capture_output=True,
                                      text=True, timeout=timeout)
            except FileNotFoundError:
                last['error'] = f'{argv_head[0]}: not found on PATH'
                break
            except subprocess.TimeoutExpired:
                last['error'] = f'timed out after {timeout}s'
                break
            failed_json = _drill_stdout_json(proc.stdout).get('is_error')
            rc = 1 if failed_json and proc.returncode == 0 else proc.returncode
            last = {'rc': rc, 'session_id': _drill_session_of(proc.stdout, session_id),
                    'stdout': (proc.stdout or '')[:4000],
                    'error': _drill_session_error(proc.stdout, proc.stderr)}
            if rc == 0:
                break
            if 'session-id' not in str(proc.stderr or ''):
                break                       # a real failure, not an unsupported flag
        return last

    return run


def tool_loop_drill_verdict(ctx: dict, session_id: str = '') -> dict:
    """Ask the creation hook itself what it would answer at the end of a drill session.

    Search: recompute loop nudge verdict, ask creation hook under drill env, drill verdict probe

    The audit could only prove the nudge stayed silent from the ABSENCE of files; the live drill
    asks the hook to its face. The hook runs in this process under the drill's environment, so it
    reads the drill's stores and settings only; the throttle state resolves through the drill's
    own `HOME`. Journaling (the `loop.verdict` event the verdict step looks for) is the hook's
    own write, so a base that journals verdicts leaves its line here.

    Args:
        ctx: the run context from `tool_loop_drill_create`.
        session_id: the session the verdict is asked for; empty — a fresh drill session id.

    Returns:
        dict: `{'fired': bool, 'reason': str, 'detail': str, 'message': str}` — `reason` is
        `fired`, `silent`, `error` or `absent` (no creation hook on this base); `detail` is the
        short one-line report text and `message` the full block reason the agent receives.
    """
    from clacoto.tool_.tool_loop_creation import tool_loop_creation_nudge
    session = session_id or str(uuid.uuid4())
    probe_env = {**ctx['env'], TOOL_LOOP_DRILL_PRIVATE_HOME: ctx['paths']['home']}
    try:
        with _drill_environment(probe_env):
            answer = tool_loop_creation_nudge({'cwd': ctx['root'], 'session_id': session},
                                              compute=True)
    except Exception as bad:  # noqa: BLE001 — a verdict probe never breaks the report
        return {'fired': False, 'reason': 'error', 'detail': f'{type(bad).__name__}: {bad}',
                'message': ''}
    if answer is None:
        return {'fired': False, 'reason': 'absent', 'detail': 'the creation hook answered nothing',
                'message': ''}
    if isinstance(answer, dict) and answer.get('decision') == 'block':
        # The agent text rides in `additionalContext`; `reason` is the three lines for the eye.
        message = str(answer.get('additionalContext') or answer.get('reason') or '')
        return {'fired': True, 'reason': 'fired',
                'detail': ' '.join(message.split())[:200], 'message': message}
    return {'fired': False, 'reason': 'silent', 'detail': 'the hook released the turn',
            'message': ''}


def tool_loop_drill_run(need: str, sessions: int = TOOL_LOOP_DRILL_SESSIONS_DEFAULT,
                        keep: bool = False, runner=None, claude: str = 'claude',
                        base: str = '', name: str = '',
                        timeout: int = TOOL_LOOP_DRILL_SESSION_TIMEOUT,
                        ask_verdict: bool = True, login_auth: bool = False, steps=None) -> dict:
    """The whole drill: build the project, run the sessions, read the chain back, report the steps.

    Search: run the tool loop drill, drill step table report, drill sessions headless run, live
    drill of the tool search and creation loop

    Args:
        need: the phrase the project has no tool for.
        sessions: how many miss sessions to run before the final find session.
        keep: leave the drill project on disk (default: remove it).
        runner: `run(prompt, cwd, env, session_id, resume=False) -> dict`; empty —
        `tool_loop_drill_runner(claude)` (tests pass a stub, so no real model is ever started
        here). A runner that accepts `resume` continues the last miss session for the auto
        creation turn; a four-argument runner still works as a fresh turn.
        claude: the executable for the default runner.
        base: where to create the project; empty — the temporary directory.
        name: the project directory to create; empty — derived from the need and the clock.
        timeout: seconds per headless session.
        ask_verdict: also ask the creation hook directly when the journal has no verdict line.
        login_auth: drop the API-key/auth variables from the headless sessions' environment.

    Returns:
        dict: the report — `{'need', 'project', 'root', 'kept', 'steps', 'passed', 'first_fail',
        'sessions_run', 'verdict', 'notes'}` with one step row per entry of
        `TOOL_LOOP_DRILL_STEPS` (`{'id', 'audit', 'label', 'status', 'detail'}`, status being
        `pass` / `fail` / `skip`).
    """
    if isinstance(need, (list, tuple)):
        if steps is None:
            steps = [str(one) for one in need]
        need = ' then '.join(str(one) for one in need)
    runner = runner or tool_loop_drill_runner(claude, timeout=timeout)
    ctx = tool_loop_drill_create(need, base=base, name=name, sessions=sessions,
                                 login_auth=login_auth)
    prompts = tool_loop_drill_prompts(need, steps=steps)
    results = []
    try:
        last_miss = ''
        for _ in range(max(0, int(sessions))):
            session = str(uuid.uuid4())
            last_miss = session
            results.append({'phase': 'miss', 'session_id': session,
                            **_drill_call(runner, prompts['miss'], ctx, session)})
        # The auto-mode Stop reason belongs to the last miss session: when no tool exists yet,
        # ask the hook for its verdict in the same session's name and give that same session
        # one resumed turn to act on the reason before the final find session.
        if ask_verdict and last_miss and not _drill_created_tool(ctx).get('module'):
            probe = tool_loop_drill_verdict(ctx, session_id=last_miss)
            if probe.get('fired') and probe.get('message'):
                results.append({'phase': 'auto', 'session_id': last_miss,
                                **_drill_call(runner, probe['message'], ctx, last_miss,
                                              resume=True)})
        final_session = str(uuid.uuid4())
        results.append({'phase': 'final', 'session_id': final_session,
                        **_drill_call(runner, prompts['final'], ctx, final_session)})
        if ask_verdict:
            verdicts = _drill_rows_of_kind(ctx, ('loop.verdict',))
            if verdicts and not _drill_verdict_fired(verdicts):
                # The probe after the miss sessions ran before the final session's rows existed;
                # ask again in the final session so the verdict counts the whole drill.
                tool_loop_drill_verdict(ctx, session_id=final_session)
        rows = tool_loop_drill_steps(ctx, results, ask_verdict=ask_verdict)
        split_rows = tool_loop_drill_split_steps(ctx, steps) if steps else []
        rows += split_rows
        report = _drill_report(ctx, results, rows, kept=bool(keep))
        if steps:
            report['split'] = {one['id']: {'status': one['status'], 'detail': one['detail']}
                               for one in split_rows}
        _drill_write_report(ctx, report)
        return report
    finally:
        if not keep:
            tool_loop_drill_cleanup(ctx)


def tool_loop_drill_steps(ctx: dict, results=None, ask_verdict: bool = True) -> list:
    """Read the chain back from the drill's own stores: one row per step of the table.

    Search: drill evidence steps, journal evidence per step table, drill chain read back

    Args:
        ctx: the run context from `tool_loop_drill_create`.
        results: the session results (used for the runner diagnostics inside the details).
        ask_verdict: ask the creation hook directly when the journal carries no verdict line.

    Returns:
        list: rows `{'id', 'audit', 'label', 'status', 'detail'}` in table order.
    """
    results = list(results or [])
    with _drill_environment(ctx['env']):
        events = _drill_events(ctx)
        misses = _drill_misses(ctx, events, ctx['need'])
        decisions = _drill_candidates(ctx)
        related = _drill_related(decisions, ctx['need'])
        created = _drill_created_tool(ctx)
        found = _drill_found(ctx, events, created)
        verdict = _drill_verdict_line(ctx, ask_verdict)
    # The isolation check runs OUTSIDE the overlay: it scans the machine's own stores — the paths
    # the harness had before the drill — for any line that names the drill project.
    isolation = _drill_isolation_detail(ctx)
    runner_errors = [one for one in results if int(one.get('rc') or 0) != 0]
    return [
        _drill_step('setup', _drill_setup_detail(ctx)),
        _drill_step('settings', _drill_settings_detail(ctx)),
        _drill_step('miss', _drill_miss_detail(misses, events, runner_errors)),
        _drill_step('candidate', _drill_candidate_detail(related, decisions, misses)),
        _drill_step('matured', _drill_matured_detail(related)),
        _drill_step('verdict', verdict),
        _drill_step('created', _drill_created_detail(created, related)),
        _drill_step('found', found),
        _drill_step('isolation', isolation),
    ]


def tool_loop_drill_split_run(need: str, steps, **kwargs) -> dict:
    """Run the drill with explicit agent steps: pre-split chain, per-step misses and candidates.

    The one-action drill stays the control (`tool_loop_drill_run` without `steps`). This entry
    passes the three-action need as the prompt's explicit `cct find` call (one step marked
    `agent:`), then adds `split_chain`, `split_misses`, `split_candidates` and `split_control`
    rows to the report without changing the original loop rows.

    Search: run atomic step drill, pre split chain drill, agent work drill scenario
    """
    return tool_loop_drill_run(need, steps=list(steps or []), **kwargs)


def tool_loop_drill_split_steps(ctx: dict, steps) -> list:
    """The split-behaviour evidence rows: chain, two per-step misses, candidates only, control.

    Search: drill pre split evidence, per step misses and candidates, agent work not a candidate
    """
    expected = [str(one) for one in (steps or []) if str(one or '').strip()]
    with _drill_environment(ctx['env']):
        shows = [one for one in _drill_rows_of_kind(ctx, ('find.show',))
                 if str(one.get('kind') or 'find.show') == 'find.show'
                 and str(one.get('split_by') or '') == 'agent']
        chain = next((one for one in reversed(shows)
                      if _drill_split_chain_matches(one, expected)), None)
        rows = _drill_rows_of_kind(ctx, ('find.miss',))
        decisions = _drill_candidates(ctx)
    chain_ok = _drill_step('split_chain', _drill_split_chain_detail(chain, expected))
    miss_ok = _drill_step('split_misses', _drill_split_miss_detail(chain, rows, expected))
    cand_ok = _drill_step('split_candidates',
                          _drill_split_candidate_detail(chain, decisions, expected,
                                                        str(ctx.get('need') or '')))
    control_ok = _drill_step('split_control', _drill_split_control_detail(expected))
    return [chain_ok, miss_ok, cand_ok, control_ok]


def tool_loop_drill_table(report: dict) -> str:
    """The step table as text: one row per link, the first failing link named last.

    Search: drill step table text, pass fail table render, first failing step line

    Args:
        report: the report from `tool_loop_drill_run`.

    Returns:
        str: the printable table, ending with the `RESULT:` line.
    """
    steps = report.get('steps') or []
    rows = [f'drill need: "{report.get("need", "")}"',
            f'project:    {report.get("project", "")}  sessions: '
            f'{report.get("sessions_run", 0)}  kept: {"yes" if report.get("kept") else "no"}',
            f'root:       {report.get("root", "")}', '']
    for one in steps:
        rows.append(f'  {str(one.get("id", "")):<10} {str(one.get("audit", "")):<9} '
                    f'{str(one.get("status", "")).upper():<6} {one.get("label", "")}')
        for chunk in _drill_wrapped(str(one.get('detail', '')), TOOL_LOOP_DRILL_DETAIL_WIDTH):
            rows.append(f'             {chunk}')
    rows.append('')
    first = report.get('first_fail') or ''
    if first:
        rows.append(f'  RESULT: FAIL at `{first}` — {report.get("first_detail", "")}')
    else:
        rows.append('  RESULT: PASS — query -> tool, the whole chain answered in the drill.')
    for note in report.get('notes') or []:
        rows.append(f'  note: {note}')
    return '\n'.join(rows)


def tool_loop_drill_cleanup(ctx: dict) -> bool:
    """Remove the drill project and its temp parent; report whether anything was left.

    Search: remove drill project cleanup, drill temp directory removal

    Args:
        ctx: the run context.

    Returns:
        bool: True — the project directory is gone.
    """
    root = Path(str(ctx.get('root') or ''))
    if not root or not root.exists():
        return True
    shutil.rmtree(root, ignore_errors=True)
    parent = root.parent
    if str(parent).startswith(str(Path(tempfile.gettempdir()))) and parent.exists() \
            and not any(parent.iterdir()):
        shutil.rmtree(parent, ignore_errors=True)
    return not root.exists()


def tool_loop_drill_main(argv=None) -> int:
    """The CLI: `run --need "<phrase>" --sessions 3 [--keep] [--json]`.

    Search: drill command line entry, cct tool_loop_drill run flags, drill cli

    Args:
        argv: the arguments after the module name; empty — `sys.argv[1:]`.

    Returns:
        int: 0 — every step passed (a skip does not fail the run), 1 — a step failed,
        2 — the drill could not be built.
    """
    ap = argparse.ArgumentParser(prog='tool_loop_drill',
                                 description='Prove query -> tool in one throwaway project.')
    sub = ap.add_subparsers(dest='command')
    run = sub.add_parser('run', help='run the drill end to end')
    run.add_argument('--need', required=True, help='the phrase the project has no tool for')
    run.add_argument('--sessions', type=int, default=TOOL_LOOP_DRILL_SESSIONS_DEFAULT,
                     help='headless sessions before the final find session (default 3)')
    run.add_argument('--keep', action='store_true', help='leave the drill project on disk')
    run.add_argument('--claude', default='claude',
                     help='the headless executable: claude by default, a stub path for a dry run')
    run.add_argument('--base', default='', help='where to create the project (default: TMPDIR)')
    run.add_argument('--name', default='',
                     help='the project directory to create (default: drill-<need>-<stamp>)')
    run.add_argument('--timeout', type=int, default=TOOL_LOOP_DRILL_SESSION_TIMEOUT,
                     help='seconds per headless session')
    run.add_argument('--no-verdict', action='store_true',
                     help='do not ask the creation hook directly when the journal is silent')
    run.add_argument('--login-auth', action='store_true',
                     help='drop ANTHROPIC_API_KEY/AUTH_TOKEN/BASE_URL from drill session environments')
    run.add_argument('--step', action=_DrillStepAction, dest='items', default=[],
                     help='an explicit atomic step for the session prompt; repeatable, in order')
    run.add_argument('--agent', action=_DrillStepAction, dest='items', default=[],
                     help='an agent-work step for the session prompt; repeatable, in order')
    run.add_argument('--json', action='store_true', help='print the whole report as JSON')
    split = sub.add_parser('split', help='run the explicit atomic-step scenario (one agent step)')
    split.add_argument('--need', required=True, help='the three-action need under drill')
    split.add_argument('--step', action=_DrillStepAction, dest='items', default=[],
                       help='one explicit step, in order')
    split.add_argument('--agent', action=_DrillStepAction, dest='items', default=[],
                       help='an agent-work step, in order')
    split.add_argument('--sessions', type=int, default=TOOL_LOOP_DRILL_SESSIONS_DEFAULT)
    split.add_argument('--keep', action='store_true')
    split.add_argument('--claude', default='claude')
    split.add_argument('--base', default='')
    split.add_argument('--name', default='')
    split.add_argument('--timeout', type=int, default=TOOL_LOOP_DRILL_SESSION_TIMEOUT)
    split.add_argument('--no-verdict', action='store_true')
    split.add_argument('--login-auth', action='store_true')
    split.add_argument('--json', action='store_true', help='print the whole report as JSON')
    parsed = ap.parse_args(list(sys.argv[1:] if argv is None else argv))
    if parsed.command not in ('run', 'split'):
        ap.print_help()
        return 2
    try:
        if parsed.command == 'split':
            items = list(parsed.items or [])
            report = tool_loop_drill_split_run(
                parsed.need, items, sessions=parsed.sessions, keep=parsed.keep,
                claude=parsed.claude, base=parsed.base, name=parsed.name, timeout=parsed.timeout,
                ask_verdict=not parsed.no_verdict, login_auth=parsed.login_auth)
        else:
            items = list(parsed.items or [])
            report = tool_loop_drill_run(parsed.need, sessions=parsed.sessions, keep=parsed.keep,
                                         claude=parsed.claude, base=parsed.base, name=parsed.name,
                                         timeout=parsed.timeout, ask_verdict=not parsed.no_verdict,
                                         login_auth=parsed.login_auth,
                                         steps=items or None)
    except Exception as bad:  # noqa: BLE001 — the harness says what broke, it does not traceback
        print(f'drill could not run: {type(bad).__name__}: {bad}', file=sys.stderr)
        return 2
    if parsed.json:
        print(json.dumps(report, ensure_ascii=False, indent=1, default=str))
    else:
        print(tool_loop_drill_table(report))
    return 0 if report.get('passed') else 1


# ------------------------------------------------------------------------------ the evidence privates


def _drill_split_expected(steps, ctx=None) -> list:
    """The step texts and flags the drill expects, in order (agent marker stripped)."""
    from clacoto.tool_.tool_find_steps import tool_find_steps_agent
    out = []
    for one in steps or []:
        text = str(one or '').strip()
        if not text:
            continue
        agent, clean = tool_find_steps_agent(text)
        out.append({'text': clean, 'agent': agent})
    if not out and ctx is not None:
        out = [{'text': str(ctx.get('need') or ''), 'agent': False}]
    return out


def _drill_split_chain_matches(chain: dict, expected: list) -> bool:
    """Whether the show record is the explicit chain of the expected steps."""
    want = _drill_split_expected(expected)
    have = chain.get('steps') or []
    if len(have) != len(want) or not chain.get('chain_id'):
        return False
    for step, one in zip(have, want):
        if str(step.get('text') or '').strip() != one['text']:
            return False
        if bool(step.get('agent')) != one['agent']:
            return False
    return True


def _drill_split_chain_detail(chain, expected) -> tuple:
    if not chain:
        return False, 'no find.show chain with split_by=agent carrying the three steps'
    texts = ', '.join(f'{step.get("text")}{" (agent)" if step.get("agent") else ""}'
                      for step in chain.get('steps') or [])
    return True, f'pre-split chain {chain.get("chain_id")}: {texts}'


def _drill_split_miss_detail(chain, rows, expected) -> tuple:
    """The split misses: each searched step that was not confident has a per-step row.

    The row carries the chain id and the 1-based step index; the agent-work steps and the whole
    glued query are never steps. A confident searched step is not a miss, so it is not required.
    """
    want = _drill_split_expected(expected)
    searched = [one for one in want if not one['agent']]
    agent = [one for one in want if one['agent']]
    if not chain:
        return False, 'no pre-split chain to bind per-step misses'
    chain_steps = [step for step in (chain.get('steps') or []) if isinstance(step, dict)]
    verdicts = {str(step.get('text') or '').strip(): str(step.get('verdict') or '')
                for step in chain_steps}
    required = [one['text'] for one in searched
                if verdicts.get(one['text'], '') != 'confident']
    searched_texts = {one['text'] for one in searched}
    agent_texts = {one['text'] for one in agent}
    glued_texts = {str(chain.get('query') or '').strip(),
                   ' '.join(one['text'] for one in want)}
    glued_texts.discard('')
    mine = [row for row in rows if str(row.get('step') or '').strip() in searched_texts]
    missing, unidentified = [], []
    for text in required:
        matched = [row for row in mine if str(row.get('step') or '').strip() == text]
        if not matched:
            missing.append(text)
            continue
        if not any(str(row.get('chain_id') or '') and _drill_step_index(row) > 0
                   for row in matched):
            unidentified.append(text)
    glued = [str(row.get('step') or '') for row in rows
             if str(row.get('step') or '').strip() in glued_texts]
    leaked = [str(row.get('step') or '') for row in rows
              if str(row.get('step') or '').strip() in agent_texts]
    if missing or unidentified or glued or leaked:
        parts = [f'per-step misses expected for {len(required)} searched step(s)']
        if missing:
            parts.append(f'missing: {", ".join(missing)}')
        if unidentified:
            parts.append(f'without chain id and step index: {", ".join(unidentified)}')
        if glued:
            parts.append(f'glued phrase leaked: {", ".join(sorted(set(glued)))}')
        if leaked:
            parts.append(f'agent step leaked: {", ".join(sorted(set(leaked)))}')
        return False, '; '.join(parts)
    return True, (f'{len(mine)} miss row(s), every searched miss step carries chain id and '
                  'step index; agent work and the glued phrase absent')


def _drill_step_index(row: dict) -> int:
    """A miss row's step index; a missing or broken value reads as zero (not identified)."""
    try:
        return int(row.get('step_index') or 0)
    except (TypeError, ValueError):
        return 0


def _drill_split_candidate_detail(chain, decisions, expected, need: str = '') -> tuple:
    want = _drill_split_expected(expected)
    searched = [one['text'] for one in want if not one['agent']]
    agent = [one['text'] for one in want if one['agent']]
    queries = {str(one.get('step_text') or one.get('query') or one.get('title') or '').strip()
               for one in decisions}
    keys = {str(one.get('key') or '') for one in decisions}
    missing = [text for text in searched
               if text not in queries and not any(text in key for key in keys)]
    whole = str(need or '').strip()
    general = [text for text in queries if text and text not in searched
               and (text == whole or text in whole or whole in text
                    or any(word in text for word in ['then', 'and', ';']))]
    leaked = [text for text in agent if text in queries or any(text in key for key in keys)]
    if missing or general or leaked:
        return False, (f'per-step candidates expected for {len(searched)} searched step(s); '
                       f'missing: {", ".join(missing) or "none"}; general: '
                       f'{", ".join(general) or "none"}; agent leaked: {", ".join(leaked) or "no"}')
    return True, (f'{len(queries)} CREATE candidate(s), one per searched step; '
                  f'no general candidate and no agent-work candidate')


def _drill_split_control_detail(expected) -> tuple:
    """The one-action control: the original prompt stays the same and carries no split instruction."""
    from clacoto.tool_.tool_find_steps import TOOL_FIND_STEPS_INSTRUCTION
    need = next((one['text'] for one in _drill_split_expected(expected) if not one['agent']),
                'summarize yesterday deploys')
    control = tool_loop_drill_prompts(need)
    legacy_miss = (f'This project has no tool for: "{need}".\n'
                   f'From the project root run `cct find "{need}"` and read what it lists.\n'
                   f'If a listed tool genuinely does this, run it and show the output. If none fits, '
                   f'reply with exactly NONE and stop: do not write code, do not create any file.')
    if control.get('miss') != legacy_miss or TOOL_FIND_STEPS_INSTRUCTION in control.get('miss', ''):
        return False, 'the one-action control prompt changed'
    return True, 'one-action control prompt unchanged (no split instruction)'


class _DrillStepAction(argparse.Action):
    """Collect `--step` and `--agent` into one ordered list, marking agent work in place."""

    def __call__(self, parser, namespace, values, option_string=None):
        items = list(getattr(namespace, self.dest, None) or [])
        mark = 'agent: ' if option_string == '--agent' else ''
        items.append(mark + str(values))
        setattr(namespace, self.dest, items)


def _drill_wrapped(text: str, width: int) -> list:
    """Split one detail line into terminal-width chunks at word borders."""
    words, out, current = str(text or '').split(), [], ''
    for word in words:
        if current and len(current) + 1 + len(word) > width:
            out.append(current)
            current = word
        else:
            current = f'{current} {word}'.strip()
    if current:
        out.append(current)
    return out or ['']


def _drill_slug(text: str) -> str:
    """A filesystem-safe slug of a phrase: its first three words, for the project directory."""
    words = re.findall(r'[a-z0-9]+', str(text or '').lower())
    return '-'.join(words[:3]) or 'run'


def _drill_git_init(root: Path) -> None:
    """`git init` the throwaway project; the identity rides on the command line, never on config."""
    identity = _drill_git_identity()
    argv = ['git', '-c', f'user.name={identity["name"]}', '-c', f'user.email={identity["email"]}',
            'init', '-q', str(root)]
    try:
        subprocess.run(argv, capture_output=True, text=True, timeout=30, check=True)
    except (OSError, subprocess.SubprocessError) as bad:
        raise RuntimeError(f'git init failed for the drill project: {bad}') from bad


def _drill_git_identity() -> dict:
    """The commit identity for the throwaway repo: the ambient one, else a drill placeholder.

    Nothing is written into any config file: the values only ride on the `git -c` arguments of the
    drill's own repository, so a session that commits there cannot touch a real author address.
    """
    name = email = ''
    try:
        name = subprocess.run(['git', 'config', '--get', 'user.name'], capture_output=True,
                              text=True, timeout=10).stdout.strip()
        email = subprocess.run(['git', 'config', '--get', 'user.email'], capture_output=True,
                               text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return {'name': name or 'clacoto-drill', 'email': email or 'drill@localhost'}


def _drill_write_settings(path: str, label: str) -> None:
    """Write the drill's own settings store in the store's shape; the user's file is never opened."""
    stamp, values = int(time.time()), tool_loop_drill_settings()
    doc = {'schema': 1, 'values': dict(values),
           'meta': {key: {'ts': stamp, 'who': f'drill:{label}'} for key in values}}
    Path(path).write_text(json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + '\n',
                          encoding='utf-8')


def _drill_stdout_json(stdout: str) -> dict:
    """The CLI's JSON result object from stdout; an empty dict when stdout is not JSON."""
    text = str(stdout or '').strip()
    if not text:
        return {}
    candidates = [text, *reversed([line.strip() for line in text.splitlines() if line.strip()])]
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    return {}


def _drill_last_stderr_line(stderr: str) -> str:
    """The last meaningful stderr line: blank lines and known warning banners are skipped."""
    for line in reversed(str(stderr or '').splitlines()):
        text = line.strip()
        if not text:
            continue
        if any(marker in text for marker in TOOL_LOOP_DRILL_STDERR_WARNINGS):
            continue
        return text
    return ''


def _drill_session_error(stdout: str, stderr: str = '') -> str:
    """The cause of a failed session: JSON `is_error` first, else the last meaningful stderr line.

    `--output-format json` carries the real provider failure on stdout
    (`{"is_error": true, "api_error_status": 400, "result": "Credit balance is too low"}`), while
    stderr may hold only a credentials warning banner; reading stderr first hides the cause.
    """
    data = _drill_stdout_json(stdout)
    if data.get('is_error'):
        parts = [str(data.get(key)) for key in ('api_error_status', 'result')
                 if data.get(key) not in (None, '')]
        text = ' '.join(parts).strip()
        if text:
            return text[:TOOL_LOOP_DRILL_ERROR_CAP]
    return _drill_last_stderr_line(stderr)[:TOOL_LOOP_DRILL_ERROR_CAP]


def _drill_session_of(stdout: str, fallback: str) -> str:
    """The session id the CLI reported, else the one the harness asked for."""
    data = _drill_stdout_json(stdout)
    got = str(data.get('session_id') or data.get('sessionId') or '').strip()
    return got or fallback


def _drill_call(runner, prompt: str, ctx: dict, session_id: str,
                resume: bool = False) -> dict:
    """Run one session through the injected runner; a raising runner is a failed session.

    `resume=True` asks a runner that accepts the keyword to continue the SAME session; an
    older four-argument stub still runs the turn, so the protocol stays backward compatible.
    """
    kwargs = {}
    if resume:
        try:
            params = inspect.signature(runner).parameters
            if 'resume' in params or any(p.kind == inspect.Parameter.VAR_KEYWORD
                                         for p in params.values()):
                kwargs['resume'] = True
        except (TypeError, ValueError):
            pass
    try:
        answer = runner(prompt, ctx['root'], ctx['env'], session_id, **kwargs) or {}
    except Exception as bad:  # noqa: BLE001 — one dead session is a step detail, not a crash
        return {'rc': 127, 'error': f'{type(bad).__name__}: {bad}', 'session_id': session_id}
    answer = dict(answer)
    answer.setdefault('session_id', session_id)
    answer.setdefault('rc', 0)
    answer.setdefault('error', '')
    return answer


class _drill_environment:
    """Apply the drill's environment overlay in this process, restore it on the way out."""

    def __init__(self, overlay: dict):
        self.overlay = {str(k): str(v) for k, v in (overlay or {}).items()}
        self.saved: dict = {}

    def __enter__(self):
        for key, value in self.overlay.items():
            self.saved[key] = os.environ.get(key)
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        return self

    def __exit__(self, *_exc):
        for key, before in self.saved.items():
            if before is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = before
        return False


def _drill_machine_stores() -> dict:
    """The machine's own store paths, read as the caller sees them (before the drill overlay)."""
    home = Path.home()
    return {env: str(Path(os.environ.get(env) or home / rel))
            for env, rel in TOOL_LOOP_DRILL_MACHINE_STORES}


def _drill_machine_hits(stores: dict, needle: str) -> dict:
    """How many lines of each machine store name the drill (by its label or its directory)."""
    out = {}
    for name, spot in (stores or {}).items():
        try:
            text = Path(spot).read_text(encoding='utf-8', errors='ignore')
        except OSError:
            continue
        leaked = sum(1 for line in text.splitlines() if needle and needle in line)
        if leaked:
            out[name] = leaked
    return out


def _drill_isolation_detail(ctx: dict) -> tuple:
    """Did a drill record reach the machine's stores while the run went on?

    The check is a needle, not a file size: the journal is machine-wide and other sessions write
    into it while the drill runs. What may not happen is one line naming the drill project or its
    directory landing outside the drill — that is the difference between an isolated drill and a
    run that dirtied the statistics of real projects.
    """
    needle = str(ctx.get('name') or '')
    leaked = _drill_machine_hits(ctx.get('machine') or {}, needle)
    leaked.update(_drill_machine_hits(_drill_machine_stores(), needle))
    rows = _drill_journal_rows(ctx['paths']['journal'])
    if leaked:
        where = ', '.join(f'{name} ({count} line)' if count == 1 else f'{name} ({count} lines)'
                          for name, count in sorted(leaked.items()))
        return False, f'drill records reached the machine stores: {where}'
    if not rows:
        return False, 'the drill journal is empty — nothing was isolated because nothing was run'
    marked = sum(1 for one in rows if one.get('project') == needle or needle in str(one.get('cwd')))
    return True, (f'{marked}/{len(rows)} rows of the drill store carry the label {needle}; '
                  'no line naming it in the machine stores')


def _drill_events(ctx: dict) -> list:
    """The merged usage stream of the drill (legacy file + unified journal), as the engine reads it.

    Rows of kind `find` (with the `hits` module keys), `run` and `recipe` — the shape
    `tool_usage_decisions` and the statistics work on.
    """
    from clacoto.tool_.tool_usage_journal import tool_usage_journal_load
    try:
        return list(tool_usage_journal_load('', 0, ''))
    except Exception:  # noqa: BLE001 — a broken store reads as no evidence, the step says so
        return []


def _drill_journal_rows(journal_path: str) -> list:
    """Every envelope in the drill's unified journal, oldest first, payload flattened."""
    from clacoto.clacoto.clacoto_journal import clacoto_journal_load
    try:
        envelopes = list(clacoto_journal_load(path=str(journal_path)))
    except Exception:  # noqa: BLE001 — an unreadable journal is no evidence
        return []
    out = []
    for event in envelopes:
        payload = event.get('payload') if isinstance(event.get('payload'), dict) else {}
        row = {'t': event.get('t'), 'session': event.get('session') or '',
               'project': event.get('project') or '', 'cwd': event.get('cwd') or '',
               'drill': True, **payload}
        # The envelope kind is the row kind (`find.show`, `find.miss`, …); the payload's own
        # `kind` (a show's `chain`/`flat`) is data, not the event type.
        row['payload_kind'] = str(payload.get('kind') or '')
        row['kind'] = str(event.get('kind') or '')
        out.append(row)
    return out


def _drill_rows_of_kind(ctx: dict, kinds) -> list:
    """Records of one of `kinds`, from the unified journal plus the legacy fallback files.

    The writers dual-write: a `find.miss` is both a journal envelope and a line in the miss
    registry, a `find.show` both an envelope and a line in the search journal. The harness reads
    whichever half exists — a session whose hook only managed the legacy write still counts.

    Args:
        ctx: the run context.
        kinds: the kinds to collect (`find.miss`, `find.show`, `loop.verdict`, …).

    Returns:
        list: rows oldest first, each `{'kind', 't', 'session', 'drill', …payload}`; the `drill`
        mark says where the record came from — a drill store holds a drill's records only.
    """
    wanted = {str(k) for k in kinds}
    out = [one for one in _drill_journal_rows(ctx['paths']['journal'])
           if str(one.get('kind') or '') in wanted]
    seen = {_drill_row_key(one) for one in out}
    for kind, spot in (('find.miss', ctx['paths']['missing']), ('find.show', ctx['paths']['find'])):
        if kind not in wanted:
            continue
        for row in _drill_legacy_rows(spot):
            row = {**row, 'kind': kind, 'drill': True}
            if _drill_row_key(row) in seen:
                continue
            seen.add(_drill_row_key(row))
            out.append(row)
    return sorted(out, key=lambda one: float(one.get('t') or 0))


def _drill_row_key(row: dict) -> tuple:
    """The dedupe key of one evidence row: its time, session and step identity.

    One search call writes every per-step miss with the same record time and session, so the
    step index and text are part of the key; dual-written copies of the same row still match.
    """
    return (round(float(row.get('t') or 0), 3), str(row.get('session') or ''),
            int(row.get('step_index') or 0), str(row.get('step') or ''))


def _drill_tokens(text: str) -> set:
    """The meaning-carrying words of a phrase, lowered — how a step recognizes its own intent."""
    return {one for one in re.findall(r'[a-z0-9]+', str(text or '').lower())
            if len(one) >= TOOL_LOOP_DRILL_TOKEN_MIN}


def _drill_misses(ctx: dict, events: list, need: str) -> dict:
    """The miss evidence: registry lines for the need, and weak finds that ended with nothing."""
    rows = _drill_rows_of_kind(ctx, ('find.miss',))
    tokens = _drill_tokens(need)
    mine = [one for one in rows
            if not tokens or _drill_tokens(str(one.get('query') or one.get('step') or '')) & tokens]
    weak = [one for one in events if one.get('kind') == 'find' and one.get('weak')]
    return {'rows': mine, 'all': rows, 'weak': weak}


def _drill_legacy_rows(path: str) -> list:
    """Lines of a legacy JSONL store; a missing or broken file reads as empty."""
    try:
        text = Path(path).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def _drill_candidates(ctx: dict) -> list:
    """The CREATE decisions the Stop hook would see, computed over the drill's own stream.

    The same call the hook makes: the drill's journal as the events, the project's tool roots as
    the inventory (the topic check judges against what the search really indexes), the machine's
    contributed signals and settled state, `scope='project'` bound to the drill label.
    """
    from clacoto.tool_.tool_usage_decisions import (TOOL_USAGE_DECISION_CREATE,
                                                   tool_usage_decisions,
                                                   tool_usage_decisions_inventory,
                                                   tool_usage_decisions_signals,
                                                   tool_usage_decisions_state_load)
    events = _drill_events(ctx)
    inventory = tool_usage_decisions_inventory(ctx['root'])
    report = tool_usage_decisions(events, inventory, tool_usage_decisions_signals(),
                                  tool_usage_decisions_state_load(), days=0, scope='project',
                                  light=False, projects={ctx['name']})
    return [one for one in (report.get('decisions') or [])
            if one.get('kind') == TOOL_USAGE_DECISION_CREATE]


def _drill_related(decisions: list, need: str) -> list:
    """The CREATE decisions that are about the need under drill (a shared word is enough)."""
    tokens = _drill_tokens(need)
    out = []
    for one in decisions or []:
        text = ' '.join([str(one.get('title') or ''), str(one.get('query') or ''),
                         str(one.get('key') or ''),
                         str((one.get('suggest') or {}).get('name') or '')])
        if not tokens or _drill_tokens(text) & tokens:
            out.append(one)
    return out


def _drill_matured_decision(decision: dict) -> bool:
    """Whether a decision passes the configured create maturity (the same call the hook makes)."""
    from clacoto_tools.config_.config_retro import config_retro_matured_create
    try:
        return bool(config_retro_matured_create(decision))
    except Exception:  # noqa: BLE001 — an unreadable knob reads as not matured
        return False


def _drill_tool_files(root) -> list:
    """Relative paths of every tool module the project directory holds right now."""
    tools = Path(root) / '.clacoto' / 'tools'
    if not tools.is_dir():
        return []
    return sorted(str(one.relative_to(tools)) for one in tools.rglob('*.py'))


def _drill_created_tool(ctx: dict) -> dict:
    """The tool the loop left in `.clacoto/tools`: a module the scaffold did not have, with a test.

    The newest addition wins (the drill creates one tool); a file that stood here when `init`
    laid the project out is not an answer of the loop, and neither is a `*_test.py` of its own.
    """
    root = Path(ctx['root']) / '.clacoto' / 'tools'
    empty = {'module': '', 'path': '', 'test': '', 't': 0.0, 'with_test': False}
    if not root.is_dir():
        return empty
    before = set(ctx.get('scaffold') or ())
    best = dict(empty)
    for spot in sorted(root.rglob('*.py')):
        rel = spot.relative_to(root)
        stem = spot.stem
        if str(rel) in before or stem.endswith('_test') or stem.startswith('__'):
            continue
        if stem in TOOL_LOOP_DRILL_SCAFFOLD_MODULES:
            continue
        test = spot.with_name(stem + '_test.py')
        stamp = spot.stat().st_mtime
        if best['module'] and stamp <= best['t']:
            continue
        best = {'module': f'{spot.parent.name}.{stem}', 'path': str(spot), 'relative': str(rel),
                'test': str(test) if test.is_file() else '', 't': stamp,
                'with_test': test.is_file(), 'package': spot.parent.name}
    return best


def _drill_found(ctx: dict, events: list, created: dict) -> tuple:
    """Did a search after the creation list (or run) the tool the loop created?

    Two halves of the same fact, read the way the writers leave them: the usage stream's `find`
    rows carry the hit module keys, the shows journal carries the numbered choices, and a `run`
    row names the module that actually ran. Anything at or after the creation stamp counts.
    """
    names = _drill_created_names(created)
    if not names:
        return False, 'no created tool to look for'
    stem = str(created.get('module', '')).rsplit('.', 1)[-1]
    # Whole seconds plus one of slack: the legacy usage record stamps `int(t)` while the file's
    # mtime is fractional, so a search in the very second the tool appeared must count. A record
    # can only pass this check by naming the module, and a module is nameable only once it exists.
    created_t = float(int(float(created.get('t') or 0)) - 1)
    finds = [one for one in events if one.get('kind') == 'find'
             and float(one.get('t') or 0) >= created_t]
    for one in finds:
        keys = {str(hit) for hit in (one.get('hits') or [])}
        if keys & names or {key.rsplit('.', 1)[-1] for key in keys} & {stem}:
            return True, (f'the need query listed it ({_drill_clock(one.get("t"))}): '
                          f'{" ".join(sorted(keys & names) or [stem])}')
    shows = [one for one in _drill_rows_of_kind(ctx, ('find.show',))
             if float(one.get('t') or 0) >= created_t]
    for one in shows:
        text = ' '.join([json.dumps(one.get('choices') or [], ensure_ascii=False),
                         json.dumps(one.get('steps') or [], ensure_ascii=False)])
        if any(name in text for name in names):
            return True, f'a shown search offered it as a choice at {_drill_clock(one.get("t"))}'
    runs = [one for one in events if one.get('kind') == 'run'
            and float(one.get('t') or 0) >= created_t]
    for one in runs:
        ran = str(one.get('name') or '')
        if ran in names or ran.rsplit('.', 1)[-1] == stem:
            return True, f'the final session ran it at {_drill_clock(one.get("t"))}'
    return False, (f'{len(finds) + len(shows)} find record(s) after the creation, none named '
                   f'{stem or "/".join(sorted(names))}')


def _drill_created_names(created: dict) -> set:
    """The names a find record may carry for the created tool (module, stem, package stem)."""
    if not created.get('module'):
        return set()
    stem = str(created['module']).rsplit('.', 1)[-1]
    return {str(created['module']), stem}


def _drill_verdict_fired(rows) -> bool:
    """Whether any journaled loop verdict fired; the one predicate the report and the run share."""
    return any(one.get('fired') or str(one.get('reason')) == 'fired' for one in rows or [])


def _drill_verdict_line(ctx: dict, ask_verdict: bool) -> tuple:
    """The verdict step: the `loop.verdict` event the hook journals, or an honest "not journaled".

    The chain is judged from the journal first. When it holds no verdict line and the harness is
    allowed to ask, the creation hook is put the question directly — on a base that journals its
    verdicts that ask leaves a line of its own in the drill store, which is then read back and
    reported as journaled; on a base that stays silent the row reads SKIP with the audit's own
    words, `verdict not journaled`, next to what the hook answered when asked.

    Args:
        ctx: the run context.
        ask_verdict: put the question to the hook when the journal carries no verdict.

    Returns:
        tuple: `(passed, detail, skipped)` — skipped True is neither a pass nor a failure.
    """
    events = _drill_rows_of_kind(ctx, ('loop.verdict',))
    asked = ''
    if not events and ask_verdict:
        probe = tool_loop_drill_verdict(ctx)
        asked = f'; asked directly: {probe.get("reason")}'
        if probe.get('fired'):
            asked += f' — {probe.get("detail", "")[:80]}'
        events = _drill_rows_of_kind(ctx, ('loop.verdict',))
        if events:
            asked += ' (the hook journaled that answer)'
    if not events:
        return False, 'verdict not journaled (no `loop.verdict` event in the drill store)' + asked, True
    fired = [one for one in events if _drill_verdict_fired([one])]
    last = events[-1]
    counts = (f"seen {last.get('seen', '?')}, matured {last.get('matured', '?')}, "
              f"mode {last.get('mode', '?')}, thresholds "
              f"{last.get('threshold_occurrences', '?')}/"
              f"{last.get('threshold_sessions', '?')}/{last.get('threshold_days', '?')}")
    if fired:
        name = str(fired[-1].get('name') or '')
        return True, f'{len(fired)} verdict(s) fired ({name or "unnamed"}, {counts})' + asked, False
    reasons = ', '.join(sorted({str(one.get('reason') or '?') for one in events}))
    return False, (f"{len(events)} verdict(s), none fired — reasons: {reasons} ({counts})"
                   + asked), False


def _drill_setup_detail(ctx: dict) -> tuple:
    """The project half: git, README, the layer's directories and the drill marker."""
    root = Path(ctx['root'])
    missing = []
    if not (root / '.git').exists():
        missing.append('git')
    if not (root / 'README.md').is_file():
        missing.append('README')
    tools = root / '.clacoto' / 'tools'
    if not tools.is_dir():
        missing.append('.clacoto/tools')
    marker = Path(ctx['paths']['marker'])
    if not marker.is_file():
        missing.append('marker')
    else:
        try:
            if not json.loads(marker.read_text(encoding='utf-8')).get('drill'):
                missing.append('marker says drill')
        except ValueError:
            missing.append('marker unreadable')
    if str(ctx['env'].get(TOOL_LOOP_DRILL_ENV, '')) != '1':
        missing.append('CLACOTO_DRILL env')
    if missing:
        return False, 'missing: ' + ', '.join(missing)
    return True, (f'label {ctx["name"]}; stores inside '
                  f'{ctx["paths"]["journal_dir"].replace(str(root) + "/", "")}')


def _drill_settings_detail(ctx: dict) -> tuple:
    """The settings half: the drill's own store lowers maturity, the user's file stays shut."""
    spot = Path(ctx['paths']['settings'])
    try:
        values = json.loads(spot.read_text(encoding='utf-8')).get('values') or {}
    except (OSError, ValueError):
        return False, f'no readable settings store at {spot}'
    want = {'loop.create_min_occurrences': TOOL_LOOP_DRILL_CREATE_MIN_OCCURRENCES,
            'loop.create_min_sessions': TOOL_LOOP_DRILL_CREATE_MIN_SESSIONS,
            'loop.create_min_days': TOOL_LOOP_DRILL_CREATE_MIN_DAYS}
    wrong = [f'{key}={values.get(key)!r}' for key, value in want.items()
             if values.get(key) != value]
    real = Path.home() / '.config' / 'clacoto' / 'settings.json'
    user_note = 'user settings untouched' if not real.is_file() else 'user settings not written'
    if wrong:
        return False, f'drill settings hold {", ".join(wrong)}'
    return True, (f'occurrences {want["loop.create_min_occurrences"]}, '
                  f'sessions {want["loop.create_min_sessions"]}, '
                  f'days {want["loop.create_min_days"]} (the store floor — same-day maturity); '
                  f'{user_note}')


def _drill_miss_detail(misses: dict, events: list, runner_errors: list) -> tuple:
    """The miss half: a `find.miss` (or a weak find that ended with nothing) for the need."""
    rows = misses.get('rows') or []
    weak = [one for one in (misses.get('weak') or []) if one.get('verdict') in (None, 'none', '')]
    if rows:
        detail = (f'{len(rows)} miss record(s) for the need, last at '
                  f'{_drill_clock(rows[-1].get("t"))}')
        if weak:
            detail += f'; {len(weak)} weak find(s) with no verdict'
        return True, detail
    if weak:
        return True, f'no miss line, but {len(weak)} weak find(s) ended with nothing'
    if runner_errors:
        return False, (f'{len(runner_errors)} session(s) did not finish cleanly '
                       f'(rc {runner_errors[0].get("rc")}: '
                       f'{str(runner_errors[0].get("error") or "")[:TOOL_LOOP_DRILL_ERROR_CAP]})')
    return False, 'no miss recorded: nothing in the store says the search found no tool'


def _drill_candidate_detail(related: list, decisions: list, misses: dict) -> tuple:
    """The candidate half: the intent stands as a CREATE decision in the report."""
    if not decisions:
        why = ('no weak finds to cluster' if not (misses.get('weak') or [])
               else 'the clusters were dropped (junk filter or topic check)')
        return False, f'no CREATE decision at all — {why}'
    if not related:
        keys = ', '.join(sorted({str(one.get('key') or '')[:28] for one in decisions})[:3])
        return False, f'{len(decisions)} CREATE decision(s), none about the need ({keys})'
    top = related[0]
    return True, (f"cluster `{str(top.get('key') or '')[:40]}` — occurrences "
                  f"{top.get('occurrences')}, sessions {top.get('sessions')}, days {top.get('days')}")


def _drill_matured_detail(related: list) -> tuple:
    """The maturity half, judged exactly as the hook judges it (thresholds + a suggested name)."""
    if not related:
        return False, 'no candidate about the need to judge'
    matured = [one for one in related if _drill_matured_decision(one)]
    if not matured:
        one = related[0]
        return False, (f"not matured: occurrences {one.get('occurrences')}/"
                      f"{TOOL_LOOP_DRILL_CREATE_MIN_OCCURRENCES}, sessions "
                      f"{one.get('sessions')}/{TOOL_LOOP_DRILL_CREATE_MIN_SESSIONS}, days "
                      f"{one.get('days')}/{TOOL_LOOP_DRILL_CREATE_MIN_DAYS}")
    named = [one for one in matured if (one.get('suggest') or {}).get('name')]
    if not named:
        return False, ("matured but unnamed: occurrences "
                       f"{matured[0].get('occurrences')}, sessions {matured[0].get('sessions')} — "
                       'the hook needs a suggested name to offer it (the stem-soup defect)')
    top = named[0]
    return True, (f"ready to offer: `{(top.get('suggest') or {}).get('name')}`, occurrences "
                  f"{top.get('occurrences')}, sessions {top.get('sessions')}, weight "
                  f"{round(float(top.get('weight') or 0), 2)}")


def _drill_created_detail(created: dict, related: list) -> tuple:
    """The creation half: a tool file with its test, ideally the one the candidate suggested."""
    if not created.get('module'):
        return False, 'no new module in .clacoto/tools (the loop created nothing)'
    if not created.get('with_test'):
        return False, f'{created["module"]} has no next-door *_test.py'
    suggested = {str((one.get('suggest') or {}).get('name') or '') for one in related} - {''}
    stem = str(created['module']).rsplit('.', 1)[-1]
    if suggested and stem not in suggested:
        return True, (f'{created["module"]} + test (the candidate suggested '
                      f'{" / ".join(sorted(suggested))})')
    return True, f'{created["module"]} + test in .clacoto/tools/{created.get("package", "")}/'


def _drill_clock(stamp) -> str:
    """A record's time as a local clock string, for a detail line."""
    try:
        return time.strftime('%H:%M:%S', time.localtime(float(stamp)))
    except (TypeError, ValueError, OSError):
        return '?'


def _drill_step(step_id: str, outcome, passed=None, skipped: bool = False) -> dict:
    """One table row out of a `(passed, detail)` pair from the evidence helpers."""
    spec = next((one for one in TOOL_LOOP_DRILL_STEPS if one['id'] == step_id),
                {'id': step_id, 'audit': '', 'label': step_id})
    if isinstance(outcome, tuple) and len(outcome) == 3:
        ok, detail, skipped = outcome[0], outcome[1], outcome[2]
    elif isinstance(outcome, tuple):
        ok, detail = outcome
    else:
        ok, detail = bool(passed), str(outcome or '')
    status = 'skip' if skipped else ('pass' if ok else 'fail')
    return {**spec, 'status': status, 'detail': detail}


def _drill_report(ctx: dict, results: list, steps: list, kept: bool) -> dict:
    """Assemble the report dict out of the step rows."""
    failed = [one for one in steps if one.get('status') == 'fail']
    return {'need': ctx['need'], 'project': ctx['name'], 'root': ctx['root'], 'kept': bool(kept),
            'sessions_run': len(results), 'sessions_planned': ctx['sessions'],
            'steps': steps, 'passed': not failed,
            'first_fail': failed[0]['id'] if failed else '',
            'first_detail': failed[0]['detail'] if failed else '',
            'verdict': next((one.get('detail') for one in steps if one['id'] == 'verdict'), ''),
            'created_tool': _drill_created_tool(ctx).get('module', ''),
            'session_log': [{'phase': one.get('phase'), 'rc': one.get('rc'),
                             'session_id': one.get('session_id'),
                             'error': str(one.get('error') or '')[:TOOL_LOOP_DRILL_ERROR_CAP]}
                            for one in results],
            'notes': _drill_notes(ctx, kept)}


def _drill_notes(ctx: dict, kept: bool) -> list:
    """Lines a human needs after the table: where the evidence lies, what to read next."""
    notes = [f'evidence: {ctx["paths"]["journal_dir"]}/*.jsonl (journal, usage, miss registry)',
             'report inputs: only the drill journal — the machine\'s search memory is off and the '
             'card retro store is read from the drill\'s own (empty) home']
    notes.append(f'project kept: {ctx["root"]}' if kept
                 else 'project removed (--keep leaves it for a look)')
    if not ctx.get('login_auth') and any(
            str(os.environ.get(key) or '').strip() for key in TOOL_LOOP_DRILL_AUTH_ENV):
        notes.append(TOOL_LOOP_DRILL_AUTH_NOTE)
    return notes


def _drill_write_report(ctx: dict, report: dict) -> None:
    """Put the report inside the drill directory; a failure to write it is not the drill's failure."""
    try:
        Path(ctx['paths']['report']).write_text(
            json.dumps(report, ensure_ascii=False, indent=1, default=str) + '\n', encoding='utf-8')
    except OSError:
        pass


if __name__ == '__main__':
    raise SystemExit(tool_loop_drill_main(sys.argv[1:]))
