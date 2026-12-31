"""
Tool runs seen in the agent's Bash command — into the stats journal (`tool_usage`).

Search: tool runs seen in the agent bash command, bash runs into the stats journal, track tools run from bash
Documentation: tool_usage

Only two points write to the journal themselves: the project's bin-script that runs tools with a
return code (the common name `cct`), and the search (`ToolFindProject.search`). Everything else went unnoticed: a shared-layer
module via `python -m`, an import in a script (`python - <<EOF … from web_.web_shot import …`),
a console script from a venv. On 02.12 `web_shot`, `code_import`
and `mysql_query` dropped out of the stats this way for a whole task — and the stats are needed for **all** tools.

The agent calls everything through Bash, so the collector is one — the `PostToolUse` hook on Bash
(`claude_/hook/claude_hook_tool_usage.py`): it parses the command text and writes a `run` for each
found tool. A module counts as a tool only if its file lies in the `clacoto` root
or in the project's `.clacoto/` (in un-migrated ones — in `src/`; the hook's own directory and the `cd`
in the command), — the standard
library and third-party packages (`json`, `pytest`, `PIL`) filter themselves out, without lists.
A second blind spot closed on 20.12: a plugin's own console command installed outside every venv
(a resolver copy in `~/.local/bin`) is owned by no path rule — its name the plugin declares at the
extension point (`console_scripts`, `docs/rule/extension_contract.md` §2), and a call of it is journaled as a
tool run of that plugin.

⚠ The hook does not see the return code (the bridge does not pass `PostToolUseFailure`), so such
events have no `rc` — for the stats this is "was run", not "passed". The exact `rc` is written by the project's bin-script;
its commands and the search are skipped by the hook so as not to count twice.
⚠ Command arguments do not enter the journal — only the module name, function and project.

    echo '{"session_id":"s","cwd":".","tool_name":"Bash","tool_input":{"command":"python3 -m code_.code_import a.py"}}' \\
        | python3 src/clacoto/hook_/claude_hook/claude_hook_tool_usage.py
"""
import os
import re
import shutil
from pathlib import Path

from clacoto_tools.config_.config_root import config_root_layer_up
from clacoto.project.project import (CLACOTO_DIR, CLACOTO_LEGACY_DIR, CLACOTO_TOOLS_DIR,
                               CLACOTO_SUBMODULE_HOME,
                               CLACOTO_SUBMODULE_DIR, PROJECT_LEGACY_SUBMODULE_DIR,
                               PROJECT_LEGACY_TOOLS_DIR)
from clacoto.tool_.tool_usage import TOOL_USAGE_SERVICE_PREFIXES, tool_usage_log

# They write the journal themselves (a bin script — a run with rc, the search — `find`), we do
# not count them twice. The service modules of search and diagnostics (`TOOL_USAGE_SERVICE_PREFIXES`)
# do not count as runs here either.
TOOL_USAGE_BASH_SELF = ('clacoto.tool_.tool_find', 'clacoto.tool_.tool_usage', 'clacoto.tool_.tool_usage_bash')
# The shared layer's root — the project `clacoto` in the journal; in a wheel — the
# installed package directory itself, never the floors above it.
TOOL_USAGE_BASH_SHARED = Path(__file__).resolve().parents[config_root_layer_up(__file__)]
# How many bytes of a console script to read looking for its module.
TOOL_USAGE_BASH_SCRIPT_HEAD = 2048
# `0` — even a detached call records in process; unset or anything else — the journal goes to a
# child. Owner: this module (`clacoto-tools/docs/reference/env_registry.md`).
TOOL_USAGE_BASH_DETACH_ENV = 'CLACOTO_TOOL_USAGE_DETACH'

_MODULE_CLI = re.compile(r'(?:^|\s)-m\s+([A-Za-z_][\w.]*)')
_FROM_IMPORT = re.compile(r'^\s*from\s+([A-Za-z_][\w.]*)\s+import\s+\(?([^)\n]+)', re.M)
_IMPORT = re.compile(r'^\s*import\s+([A-Za-z_][\w.]*)', re.M)
_CD = re.compile(r'(?:^|[;&|(\s])cd\s+([^\s;&|)]+)')
_BIN_PREFIX = '(?:' + '|'.join(re.escape(d) + '/' for d in (CLACOTO_DIR, CLACOTO_LEGACY_DIR)) + ')?'
_BIN_CALL = re.compile(rf'(?:(?<=^)|(?<=[\s;&|(])){_BIN_PREFIX}bin/([\w.+-]+)')     # .clacoto/ and the former project_ai/
_CCT_CALL = re.compile(r'(?:(?<=^)|(?<=[\s;&|(]))(?:\S*/)?cct(?=\s|$)')             # the `cct` entry — bare or with a path
_CCT_MODULE = re.compile(r'(?:(?<=^)|(?<=[\s;&|(]))(?:\S*/)?cct\s+([A-Za-z_][\w.]*)')  # `cct <module>` — a listed search choice
_SEGMENT = re.compile(r'(?:^|&&|\|\||[;|(\n])\s*((?:\w+=\S*\s+)*)([\w./~-]+)')
_SCRIPT_IMPORT = re.compile(r'^from\s+([\w.]+)\s+import\s+main', re.M)
_HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?")
# A POSIX console shim inside a venv's `bin`: an `#!/bin/sh` entry that hands the call to a
# python interpreter (a `python -m` line, or an `exec` of another bin script — the relay shape).
# The venv `bin` holds installed console entries only, so an exec-launching script there is a
# console tool, not a shell utility; the relay of 16.12 (`toy-board` → the installed plugin's
# bin script) stopped being seen by the python-shebang rule alone and vanished from the journal.
_VENV_BIN_PATH = re.compile(r'^(.*)/\.?venv/bin/[^/]+$')
_SHIM_EXEC = re.compile(r'(?m)^\s*(?:env\s+)?exec\s+\S')


def tool_usage_bash_cct_modules(command: str) -> list:
    """The modules a Bash command runs through the `cct` entry — for the search-choice capture.

    Search: cct module names, modules run through cct, choice tool capture from cct

    The normal run parser skips `cct` (the bin script writes its own run with an rc), so the
    module names are read here separately; a non-module argument (`cct --help`) simply does not
    match.
    """
    return list(dict.fromkeys(_CCT_MODULE.findall(str(command or ''))))


def tool_usage_bash_runs(command: str, roots: list) -> list:
    """
    The tools a Bash command runs — without duplicates.

    Search: tools a bash command runs without duplicates, which tools does this command invoke, extract tool runs from bash

    Args:
        command: the whole command text (with heredoc).
        roots: the roots where modules are searched (the shared-layer root, project directories); directories
            from `cd` in the command itself are added on their own.

    Returns:
        [{'name': 'web_.web_shot', 'project': 'clacoto', 'via': 'cli'|'import'|'script',
          'func': 'web_shot_capture'?}]
    """
    text = str(command)
    bases = _tool_usage_bash_bases(roots, _CD.findall(text))
    text = '\n'.join(line for line in _tool_usage_bash_code(text)
                     if not _tool_usage_bash_self_bin(line, bases))
    runs, seen = [], set()

    def add(name, project, via, func=''):
        name = _tool_usage_bash_canonical(name, bases)
        key = (name, func)
        # A service module of search and diagnostics is not a tool run: do not write the journal.
        if key in seen or name in TOOL_USAGE_BASH_SELF or name.startswith(TOOL_USAGE_SERVICE_PREFIXES):
            return
        seen.add(key)
        runs.append({'name': name, 'project': project, 'via': via, **({'func': func} if func else {})})

    for module in _MODULE_CLI.findall(text):
        project = _tool_usage_bash_project(module, bases)
        if project:
            add(module, project, 'cli')
    for module, names in _FROM_IMPORT.findall(text):
        project = _tool_usage_bash_project(module, bases)
        for func in _tool_usage_bash_names(names) if project else ():
            # `from package import module` — the module itself is imported, not a function of the package.
            inner = f'{module}.{func}'
            if _tool_usage_bash_project(inner, bases):
                add(inner, project, 'import')
            else:
                add(module, project, 'import', func)
    for module in _IMPORT.findall(text):
        project = _tool_usage_bash_project(module, bases)
        if project:
            add(module, project, 'import')
    declared = _tool_usage_bash_declared()
    for _env, word in _SEGMENT.findall(text):
        plugin = _tool_usage_bash_declares(word, declared)
        if plugin:
            add(Path(word).name, plugin, 'script')
            continue
        project = _tool_usage_bash_script(word)
        if project:
            add(Path(word).name, project, 'script')
    return runs


def tool_usage_bash_candidates(data: dict) -> list:
    """The directories a Bash call may have run in, best first: `tool_input.workdir`, `cd` targets, `cwd`.

    Search: bash call candidate directories, workdir cd target cwd order, where did this bash call run

    The host's payload `cwd` is the session's home directory, not the call's: a DSH card's
    header cwd is the sandbox root (no project marks), so a record
    judged by it alone never sees the project the command ran in. The call's own directory
    stands in `tool_input.workdir` when the caller named one, and a `cd` inside the command
    text moves it from there; the payload `cwd` is only the last answer.
    """
    tool_input = data.get('tool_input') or {}
    candidates = [str(tool_input.get('workdir') or '').strip()]
    for target in _CD.findall(str(tool_input.get('command') or '')):
        if target.startswith('/'):
            candidates.append(target)
    candidates.append(str(data.get('cwd') or '').strip())
    return list(dict.fromkeys(one for one in candidates if one))


def tool_usage_bash_cwd(data: dict) -> str:
    """The directory a Bash call actually ran in: `tool_input.workdir`, then a `cd` target, then `cwd`.

    Search: effective cwd of a bash hook call, workdir fallback, cd target cwd

    The first of `tool_usage_bash_candidates` — the call's own directory beats the session's
    header `cwd`, which a card host sets to its sandbox root, not to the project in work.
    """
    candidates = tool_usage_bash_candidates(data)
    return candidates[0] if candidates else ''


def tool_usage_bash_log(data: dict, path: str = '') -> int:
    """
    Write runs from a `PostToolUse` hook input on Bash into the journal.

    Search: write bash runs from a post tool use hook, log bash tool runs to the journal, record bash usage from the hook

    Args:
        data: the hook input (`tool_input.command`, `tool_input.workdir`, `cwd`, `session_id`).
        path: the journal file; empty — as in `tool_usage_log`.

    Returns:
        How many events were written.
    """
    command = str(((data.get('tool_input') or {}).get('command')) or '')
    if not command:
        return 0
    candidates = tool_usage_bash_candidates(data)
    roots = [TOOL_USAGE_BASH_SHARED] + [Path(one) for one in candidates]
    session = str(data.get('session_id') or '')
    written = 0
    runs = tool_usage_bash_runs(command, roots)
    for run in runs:
        fields = {key: value for key, value in run.items() if key != 'project'}
        written += tool_usage_log('run', run['project'], path, src='bash',
                                  **({'session': session} if session else {}),
                                  **({'cwd': candidates[0]} if candidates else {}), **fields)
    if session:
        try:
            from clacoto.tool_.tool_find_choices import tool_find_choices_capture
            names = [run['name'] for run in runs] + tool_usage_bash_cct_modules(command)
            tool_find_choices_capture(session, names)
        except Exception:                                  # noqa: BLE001 — a choice capture must not stall the hook
            pass
    return written


def tool_usage_bash_detached(event: dict) -> bool:
    """Record the event in a child process, off the caller's turn; True — the child took it.

    A cold `HOME` makes the journal write cost a third of a second (median 286 ms, worst 3.3 s —
    journal recon 2026-12-18); a caller who pays for that inside an event starves the checks that
    share the event with it. So: fork, and the child — its own session leader, all three pipes
    into the dark — writes the journal out of anyone's turn, outlive of the parent, uncatchable
    by a terminal signal. False — the recording stays the caller's: the valve
    `CLACOTO_TOOL_USAGE_DETACH=0`, a test run (the tests assert on the journal the call itself
    wrote, a child would race them), a machine without fork.

    Search: record the journal out of the turn, detached child fork journal write, start new session devnull

    Args:
        event: the hook input, handed to `tool_usage_bash_log` as is.

    Returns:
        bool: True — the line belongs to the child now, the caller owes it nothing.
    """
    if (os.environ.get(TOOL_USAGE_BASH_DETACH_ENV, '') == '0'
            or 'PYTEST_CURRENT_TEST' in os.environ):
        return False

    try:
        pid = os.fork()
    except (OSError, AttributeError):
        return False                              # no children here — the caller's turn costs what they cost

    if pid:
        return True                               # the parent is done; the journal is the child's errand

    try:
        os.setsid()                               # own session: the parent's exit and terminal signals miss it
        for fd in (0, 1, 2):
            os.dup2(os.open(os.devnull, os.O_RDWR), fd)
        tool_usage_bash_log(event)
    except BaseException:                         # noqa: BLE001 — a lost record, never a lost sleep: silence
        pass

    os._exit(0)                                   # the loaded code behind must not run a second time


def tool_usage_bash_owner(root: Path) -> str:
    """Project name by directory; a repository copy (`<project>/.claude/worktrees/<name>`) — of its project.

    Otherwise every copy would become its own "project" in the stats: `retro-integration`,
    `retro-5-doctor-…` instead of one project name (03.12).

    Search: which project a worktree belongs to; attributing a worktree run in stats.
    """
    parts = Path(root).parts
    for index in range(len(parts) - 2, 0, -1):
        if parts[index] == '.claude' and parts[index + 1] == 'worktrees':
            return parts[index - 1]
    return Path(root).name


def _tool_usage_bash_code(command: str) -> list:
    """Command lines without heredoc bodies that Python does not execute.

    ⚠ `cat > t.py <<'EOF' … from code_.code_import import … EOF` — writing a file, not a run:
    on 02.12 a "run" of a package from a test that was only being written to disk counted this way. The
    heredoc body stays only if the line with `<<` is read by `python`.
    """
    out, until, keep = [], '', True
    for line in command.splitlines():
        if until:
            if line.strip() == until:
                until = ''
            elif keep:
                out.append(line)
            continue
        out.append(line)
        marker = _HEREDOC.search(line)
        if marker:
            until, keep = marker.group(1), 'python' in line
    return out


def _tool_usage_bash_self_bin(line: str, bases: list) -> bool:
    """The line calls an entry that writes the journal itself: the project's namespace dispatcher."""
    for name in _BIN_CALL.findall(line):
        if any(_tool_usage_bash_dispatches(where / 'bin' / name)
               for root, _ in bases for where in (root, root.parent)):
            return True
    if _CCT_CALL.search(line):
        # an entry outside a project: `cct` from PATH or from env — and the former entry file at the root.
        cands = [where / 'cct' for root, _ in bases for where in (root, root.parent)]
        env = os.environ.get('CLACOTO_PLUGIN_BIN', '').strip()
        if env:
            cands.append(Path(env))
        found = shutil.which('cct')
        if found:
            cands.append(Path(found))
        if any(_tool_usage_bash_dispatches(cand) for cand in cands):
            return True
    return False


def _tool_usage_bash_dispatches(path: Path) -> bool:
    """The file calls shared-layer tools or writes the journal — so it counts itself."""
    try:
        head = path.read_bytes()[:TOOL_USAGE_BASH_SCRIPT_HEAD]
    except OSError:
        return False
    return b'tool_usage' in head or b'tool_.' in head or b'-m ' in head


def _tool_usage_bash_bases(roots: list, cds: list) -> list:
    """Module directories: (directory, project) — the root, `.clacoto/` (in un-migrated —
    `project_ai/` and `src/`) and the `clacoto/` layer (in un-migrated — `py_modules/`)."""
    bases = []
    for root in [Path(root) for root in roots] + [Path(cd).expanduser() for cd in cds]:
        if not root.is_absolute() or not root.is_dir():
            continue
        if root.resolve() == TOOL_USAGE_BASH_SHARED:
            bases.append((root.resolve(), 'clacoto'))
            continue
        name = tool_usage_bash_owner(root)
        for sub, project in ((root / CLACOTO_TOOLS_DIR, name),
                            (root / CLACOTO_DIR, name),
                            (root / CLACOTO_LEGACY_DIR, name),
                            (root / PROJECT_LEGACY_TOOLS_DIR, name),
                            (root / CLACOTO_SUBMODULE_HOME, 'clacoto'),
                            (root / CLACOTO_SUBMODULE_DIR, 'clacoto'),
                            (root / PROJECT_LEGACY_SUBMODULE_DIR, 'clacoto'),
                            (root, name)):
            if sub.is_dir():
                bases.append((sub.resolve(), project))
    return bases


def _tool_usage_bash_project(module: str, bases: list) -> str:
    """The project where the module lies; empty — not ours (stdlib, third-party package)."""
    parts = module.split('.')
    if len(parts) < 2:
        return ''                              # layer and project tools live in `x_.x_y` packages
    try:
        from clacoto_tools.path import clacoto_path_module_path
    except ImportError:
        return ''                              # a wheel: no layout file, no bash journal attribution
    for base, project in bases:
        if clacoto_path_module_path('.'.join(parts), core=base):
            return project
    return ''


def _tool_usage_bash_canonical(module: str, bases: list) -> str:
    """The journal name: a layer module goes under its canonical core or tools address.

    The command may type the short name (the consumers have not migrated); the journal
    key is the same one the dispatcher writes, so the stats do not split one tool in two.
    """
    if module.startswith(('clacoto.', 'clacoto_tools.')):
        return module
    try:
        import importlib.util
        from clacoto_tools.path import clacoto_path_module_path
        spec = importlib.util.find_spec('clacoto_tools')
    except (ImportError, ValueError):
        return module
    tools_root = Path(spec.origin).resolve().parent if spec is not None and spec.origin else None
    for base, project in bases:
        if project != 'clacoto':
            continue
        found = clacoto_path_module_path(module, core=base)
        if not found:
            continue
        found = Path(found).resolve()
        if tools_root is not None and found.is_relative_to(tools_root):
            return f'clacoto_tools.{module}'
        return f'clacoto.{module}'
    return module


def _tool_usage_bash_names(names: str) -> list:
    """Names from `from m import a, b as c` — without aliases and the star."""
    out = []
    for item in names.split(','):
        name = item.strip().split(' as ')[0].strip().strip('()')
        if name and name != '*' and name.isidentifier():
            out.append(name)
    return out


def _tool_usage_bash_declared() -> dict:
    """The console names installed extensions declare, keyed to the plugin that owns each — the seam, failure-soft.

    Search: plugin declared console names, plugin CLI owner for bash runs

    A plugin's entry often lives OUTSIDE every venv (the machine resolver of 16.12, a copy in
    `~/.local/bin`), and the hook's PATH is not the human's — the venv path rule can name no
    owner there, and `which` alone lost a plugin CLI called from Bash entirely (the stats gap
    of 20.12: hundreds of board calls a day, zero journal records). What the plugin declares at
    the extension point (`docs/rule/extension_contract.md` §2, the `console_scripts` of the registration or
    sidecar) is the authority; the base itself names no CLI.

    Returns:
        dict: `{command name: plugin name}`; empty when discovery finds nothing or fails.
    """
    try:
        from clacoto.clacoto.clacoto_extensions import clacoto_extensions_cli_names
        return dict(clacoto_extensions_cli_names())
    except Exception:  # noqa: BLE001 — no discovery here: no declared names, the old rules stand
        return {}


def _tool_usage_bash_declares(word: str, declared: dict) -> str:
    """The plugin that declared the command `word` calls; empty — not a declared console name.

    A bare word is a PATH call — the declaration answers on its own, no `which` (the hook's PATH
    is not the human's). A word with a slash calls a file: still the declared command when a
    file of that name actually stands there and is runnable — the resolver entry of 16.12 is
    often called by its full `~/.local/bin` path.
    """
    if not declared:
        return ''
    if '/' not in word:
        return declared.get(word, '')
    name = Path(word).name
    return declared[name] if name in declared and shutil.which(word) else ''


def _tool_usage_bash_script(word: str) -> str:
    """A Python console script from someone's venv: the project — the directory above `.venv`; otherwise empty.

    Two shapes stand in a venv's `bin`: the python console script pip writes (`#!…/python` +
    `from … import main`), and — since a plugin's install replaces the entry with a POSIX relay
    (the `toy-board` of 16.12, the stats gap of 17.12) — a `#!/bin/sh` shim that launches python
    or execs another console entry. Both ARE the installed tool; the old python-shebang-only rule
    saw neither the relay nor what it forwards to, and every call through it left the journal.
    """
    if '/' in word or word in ('cd', 'python', 'python3', 'bash', 'sh'):
        return ''
    found = shutil.which(word)
    if not found:
        return ''
    try:
        head = Path(found).read_text(encoding='utf-8', errors='replace')[:TOOL_USAGE_BASH_SCRIPT_HEAD]
    except OSError:
        return ''
    first = head.splitlines()[0] if head else ''
    if not first.startswith('#!'):
        return ''
    if 'python' in first and _SCRIPT_IMPORT.search(head):
        # The pip console script: the interpreter path in the shebang names the venv.
        venv = re.search(r'#!\s*(\S+?)/\.?venv/bin/', first)
        return tool_usage_bash_owner(Path(venv.group(1))) if venv else ''
    if 'sh' in first[2:]:
        # A POSIX shim: the file's own path names the venv (bin entries only), the content —
        # that it launches a console (python or an exec of another bin).
        venv = _VENV_BIN_PATH.match(str(Path(found)))
        if venv is None or 'python' not in head or not _SHIM_EXEC.search(head):
            return ''
        return tool_usage_bash_owner(Path(venv.group(1)))
    return ''
