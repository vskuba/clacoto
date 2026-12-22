"""Approved terminal looks of the hooks and the bounded record of what they showed.

The page answers one question: does the line the hook prints in the terminal still match what
was approved? The pieces live here, in the core, and never name an extension:

* the **contract** — a small JSON declaration in the plugin's own repository, beside its hook
  renderers (`hooks/**/hook_widgets.json`). One declaration per plugin: the hooks a human sees,
  the renderer function of each, and its samples (a fixed input file and an exact golden output
  with ANSI colours). A golden test in that repository renders the fixed input with the current
  renderer and compares it byte for byte; `CLACOTO_HOOK_WIDGETS_BLESS=1` is the regeneration
  switch after an approved renderer change.
* the **reader** — discovers the declarations of the installed plugins (the plugin registry and
  the clacoto core itself), reads the golden files, and lists the hooks of plugins that have no
  declaration yet as "no approved sample" (their hook tables are read without importing them).
* the **record** — the dispatcher stages the renderer input right before a check returns and
  records the human text it really emitted, bounded to the last few runs per hook, under
  `~/.cache/clacoto/hook_widgets/` (0600, local machine only, never in a repository). The write
  is failure-soft and skips probe/test origins; the common path costs one small file write.
* the **comparison** — the reader renders the recorded input with the current renderer and
  compares it with the recorded output: `match`, `differs` (with the differing lines),
  `never shown yet` or `no approved sample`.

The module top is stdlib-only: the dispatcher imports it on every hook event, so staging an
input is a few dict operations and recording is lazy.

Search: hook widgets tab, approved hook sample, terminal output golden, last real hook output
"""
import ast
import contextlib
import difflib
import importlib
import json
import os
import re
import time
from pathlib import Path

CLACOTO_HOOK_WIDGETS_CONTRACT = 1
CLACOTO_HOOK_WIDGETS_DIR_ENV = 'CLACOTO_HOOK_WIDGETS_DIR'
CLACOTO_HOOK_WIDGETS_OFF_ENV = 'CLACOTO_HOOK_WIDGETS_OFF'
CLACOTO_HOOK_WIDGETS_BLESS_ENV = 'CLACOTO_HOOK_WIDGETS_BLESS'
CLACOTO_HOOK_WIDGETS_KEEP = 3
CLACOTO_HOOK_WIDGETS_TEXT_MAX = 32 * 1024
CLACOTO_HOOK_WIDGETS_INPUT_MAX = 32 * 1024
CLACOTO_HOOK_WIDGETS_DIFF_LINES = 6

# The process-local staging of a renderer input between the hook check and the dispatcher's
# record: the check runs in this same interpreter, so no file is touched twice.
_CLACOTO_HOOK_WIDGETS_PENDING = {}

_ANSI_RE = re.compile(r'\x1b\[[0-9;?]*[ -/]*[@-~]')


def clacoto_hook_widgets_store_dir() -> str:
    """The local store folder, `~` expanded at call time; the env override serves tests/previews.

    Search: hook widgets local store path, where the last hook output is kept
    """
    override = str(os.environ.get(CLACOTO_HOOK_WIDGETS_DIR_ENV, '') or '').strip()
    if override:
        return os.path.abspath(os.path.expandvars(os.path.expanduser(override)))
    return os.path.abspath(os.path.expanduser('~/.cache/clacoto/hook_widgets'))


def clacoto_hook_widgets_stage(module: str, value, variant: str = '') -> None:
    """Stage the renderer input of one hook answer; the dispatcher records it with the text.

    Failure-soft and in-memory: no file, no exception. Only the human-text hooks call this,
    right before returning the answer that carries their rendered text.

    Search: stage hook renderer input for the last real output record
    """
    try:
        if not module or not _clacoto_hook_widgets_enabled():
            return
        _CLACOTO_HOOK_WIDGETS_PENDING[str(module)] = {
            'input': value, 'variant': str(variant or ''), 'at': time.time()}
    except Exception:                                             # noqa: BLE001 — never break the hook
        pass


def clacoto_hook_widgets_human_texts(answer) -> list:
    """The human-visible text fields of one check answer, in emission order.

    `additionalContext` is agent-only and never included; an `allow` / `ask` reason is dropped
    by the dispatcher's merge (only a deny/block reason is carried) and is not included either.

    Search: human text fields of a hook answer, terminal output of a hook
    """
    if not isinstance(answer, dict):
        return []
    out = []
    specific = answer.get('hookSpecificOutput')
    specific = specific if isinstance(specific, dict) else {}
    if answer.get('systemMessage'):
        out.append({'field': 'systemMessage', 'text': str(answer['systemMessage'])})
    denied = (answer.get('permissionDecision') == 'deny'
              or answer.get('decision') == 'block'
              or specific.get('permissionDecision') == 'deny')
    if denied:
        reason = str(answer.get('permissionDecisionReason')
                     or specific.get('permissionDecisionReason')
                     or answer.get('reason') or '')
        if reason:
            top = bool(answer.get('permissionDecision') == 'deny'
                       or answer.get('permissionDecisionReason'))
            field = 'reason' if answer.get('decision') == 'block' and not top \
                else 'permissionDecisionReason'
            out.append({'field': field, 'text': reason})
    return out


def clacoto_hook_widgets_record(module: str, texts: list, event: str = '',
                                check: str = '', variant: str = '') -> None:
    """Append the human text of one check answer to the bounded local store; never raises.

    `texts` is the list returned by `clacoto_hook_widgets_human_texts`; the staged renderer
    input (when the hook staged one) rides the entry. One read, one atomic write of a small
    JSON file; the last `CLACOTO_HOOK_WIDGETS_KEEP` entries are kept. Failure-soft by design:
    a widget record must never slow, fail or change a hook's answer.

    Search: record last real hook output, bounded local hook widget store
    """
    try:
        if not module or not texts or not _clacoto_hook_widgets_enabled():
            return
        pending = _CLACOTO_HOOK_WIDGETS_PENDING.pop(str(module), {}) or {}
        entry = {
            'at': round(time.time(), 3),
            'event': str(event or ''),
            'check': str(check or ''),
            'variant': str(variant or pending.get('variant') or ''),
            'texts': [{'field': str(one.get('field') or ''), 'text': str(one.get('text') or '')}
                      for one in texts if isinstance(one, dict)],
        }
        captured, input_note = _clacoto_hook_widgets_capture_input(pending.get('input'))
        if captured is not None:
            entry['input'] = captured
        elif input_note:
            entry['input_note'] = input_note
        path = _clacoto_hook_widgets_path(module)
        entries = _clacoto_hook_widgets_read(path)
        entries.append(entry)
        entries = entries[-CLACOTO_HOOK_WIDGETS_KEEP:]
        _clacoto_hook_widgets_write(path, {'module': str(module), 'entries': entries})
    except Exception:                                             # noqa: BLE001 — never break the hook
        pass


def clacoto_hook_widgets_records(module: str) -> list:
    """The stored entries of one module, oldest first.

    Search: read last hook outputs, stored hook widget records
    """
    if not module:
        return []
    return _clacoto_hook_widgets_read(_clacoto_hook_widgets_path(module))


def clacoto_hook_widgets_plain(text: str) -> str:
    """Text without ANSI control sequences (line comparison and previews' fallback).

    Search: strip ANSI from hook output, plain terminal text
    """
    return _ANSI_RE.sub('', str(text or ''))


def clacoto_hook_widgets_diff(golden: str, actual: str) -> list:
    """The differing lines of two texts, as `{golden, real, line}` rows (ANSI stripped).

    Search: differing lines of hook output, compare approved and real text
    """
    left = clacoto_hook_widgets_plain(golden).splitlines()
    right = clacoto_hook_widgets_plain(actual).splitlines()
    out = []
    matcher = difflib.SequenceMatcher(a=left, b=right)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            continue
        for k in range(max(i2 - i1, j2 - j1)):
            if len(out) >= CLACOTO_HOOK_WIDGETS_DIFF_LINES:
                return out
            g = left[i1 + k] if i1 + k < i2 else ''
            r = right[j1 + k] if j1 + k < j2 else ''
            out.append({'line': i1 + k + 1, 'golden': g, 'real': r})
    return out


def clacoto_hook_widgets_render(spec, value) -> str:
    """Call the declared renderer with one fixed/recorded input; raises on a broken renderer.

    Search: render hook sample input, call the declared hook renderer
    """
    module, func = _clacoto_hook_widgets_renderer(spec)
    if not module or not func:
        raise ValueError('the renderer reference is empty')
    target = getattr(importlib.import_module(module), func)
    return str(target(value))


def clacoto_hook_widgets_compare(spec, field: str, record: dict, samples: list) -> dict:
    """The match state of one recorded output against the current renderer.

    `samples` non-empty means the hook has an approved sample; without one the state is
    `no approved sample` and no re-render is claimed. A recorded output whose renderer input
    was not captured is a mismatch note, never a claimed match.

    Search: compare recorded hook output with renderer, hook output match state
    """
    if not samples:
        return {'status': 'no_sample', 'differing': [], 'note': ''}
    if not record:
        return {'status': 'never', 'differing': [], 'note': ''}
    texts = record.get('texts') or []
    text = ''
    if field:
        text = next((str(one.get('text') or '') for one in texts
                     if one.get('field') == field), '')
    if not text:
        text = str(texts[0].get('text') or '') if texts else ''
    if 'input' not in record:
        return {'status': 'differs', 'differing': [], 'text': text,
                'note': str(record.get('input_note') or 'the renderer input was not recorded')}
    try:
        rendered = clacoto_hook_widgets_render(spec, record.get('input'))
    except Exception as bad:                                      # noqa: BLE001 — the page shows the breakage
        return {'status': 'differs', 'differing': [], 'text': text,
                'note': f'the current renderer failed: {type(bad).__name__}: {bad}'}
    if rendered == text:
        return {'status': 'match', 'differing': [], 'text': text, 'note': ''}
    return {'status': 'differs', 'differing': clacoto_hook_widgets_diff(rendered, text),
            'text': text, 'note': ''}


# ── the contract and the installed-plugin reader ─────────────────────────────────────────────

def clacoto_hook_widgets_catalog() -> dict:
    """The reader's answer: every installed plugin's human hooks, samples and last output.

    The core's own declaration comes first; a plugin with a `hook_widgets.json` is read from
    it, a plugin without one has its hook tables read as data and its hooks listed as
    "no approved sample yet". A broken declaration degrades to the table scan, never raises.

    Search: build the hook widgets catalog, list hooks and approved samples
    """
    plugins, agent_only, silent = [], [], []
    for name, root in _clacoto_hook_widgets_plugins():
        declarations = _clacoto_hook_widgets_decl_file(root)
        if declarations:
            for path in declarations:
                try:
                    group = _clacoto_hook_widgets_read_declaration(path, name)
                except (OSError, ValueError):
                    continue
                plugins.append(group)
                agent_only.extend(group.get('agent_only') or [])
                silent.extend(group.get('silent') or [])
            continue
        group = _clacoto_hook_widgets_discovered(root, name)
        if group['hooks'] or group['agent_only'] or group['silent']:
            plugins.append(group)
            agent_only.extend(group.get('agent_only') or [])
            silent.extend(group.get('silent') or [])
    for group in plugins:
        for hook in group['hooks']:
            records = clacoto_hook_widgets_records(hook.get('module') or '')
            record = records[-1] if records else None
            hook['approved'] = bool(hook.get('samples'))
            hook['last'] = _clacoto_hook_widgets_last(hook, record)
    return {'contract': CLACOTO_HOOK_WIDGETS_CONTRACT, 'plugins': plugins,
            'agent_only': agent_only, 'silent': silent}


def _clacoto_hook_widgets_capture_input(value):
    """The renderer input as bounded JSON; too large / not serialisable — None plus a note."""
    if value is None:
        return None, ''
    try:
        text = json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError) as bad:
        return None, f'input is not serialisable: {type(bad).__name__}'
    if len(text.encode('utf-8')) > CLACOTO_HOOK_WIDGETS_INPUT_MAX:
        return None, f'input is over {CLACOTO_HOOK_WIDGETS_INPUT_MAX} bytes'
    return json.loads(text), ''


def _clacoto_hook_widgets_path(module: str) -> str:
    """The per-module store file; the module name is sanitised, the stable part is hashed."""
    safe = re.sub(r'[^A-Za-z0-9_.-]+', '_', str(module))[:120]
    return os.path.join(clacoto_hook_widgets_store_dir(), safe + '.json')


def _clacoto_hook_widgets_read(path: str) -> list:
    """The stored entries, [] on a missing or broken file; entries over the cap are trimmed."""
    try:
        raw = Path(path).read_text(encoding='utf-8')
        data = json.loads(raw)
        entries = data.get('entries') if isinstance(data, dict) else None
    except (OSError, ValueError):
        return []
    out = []
    for one in entries if isinstance(entries, list) else []:
        if not isinstance(one, dict):
            continue
        texts = []
        for item in one.get('texts') or []:
            if not isinstance(item, dict):
                continue
            text = str(item.get('text') or '')
            if len(text.encode('utf-8')) > CLACOTO_HOOK_WIDGETS_TEXT_MAX:
                text = text.encode('utf-8')[:CLACOTO_HOOK_WIDGETS_TEXT_MAX].decode(
                    'utf-8', errors='ignore') + '\n… (truncated)'
            texts.append({'field': str(item.get('field') or ''), 'text': text})
        out.append({**one, 'texts': texts})
    return out


def _clacoto_hook_widgets_write(path: str, data: dict) -> None:
    """Write the store file atomically (the shared file helper), private folder and file."""
    from clacoto_tools.file_.file_write_atomic import file_write_atomic
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    file_write_atomic(path, json.dumps(data, ensure_ascii=False))
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)


def _clacoto_hook_widgets_renderer(spec) -> tuple:
    """Parse a renderer reference `module:function` (or a dict) into `(module, function)`."""
    if isinstance(spec, dict):
        return str(spec.get('module') or ''), str(spec.get('func') or spec.get('function') or '')
    text = str(spec or '')
    module, _, func = text.partition(':')
    return module.strip(), func.strip()


def _clacoto_hook_widgets_decl_file(root) -> list:
    """The `hook_widgets.json` declarations under a plugin root, stable order."""
    base = Path(root)
    found = []
    hooks = base / 'hooks'
    if hooks.is_dir():
        found.extend(sorted(hooks.rglob('hook_widgets.json')))
    return found


def _clacoto_hook_widgets_layer_root() -> Path:
    """The clacoto core root (the checkout or the installed plugin/cache root)."""
    try:
        from clacoto_tools.path import clacoto_path_layer_root
        return Path(clacoto_path_layer_root())
    except Exception:                                             # noqa: BLE001 — no tool root: package parent
        from clacoto_tools.config_.config_root import config_root_layer_up
        return Path(__file__).resolve().parents[config_root_layer_up(__file__)]


def _clacoto_hook_widgets_plugins() -> list:
    """`(name, root)` of the core and the installed, enabled plugins; registry order, deduped."""
    out = [('clacoto', _clacoto_hook_widgets_layer_root())]
    seen = {str(out[0][1].resolve())}
    seen_names = {'clacoto'}
    try:
        from clacoto.clacoto.clacoto_extensions import (clacoto_plugin_enabled,
                                                        clacoto_plugin_registry_entries)
        home = os.path.expanduser('~')
        for key, install in clacoto_plugin_registry_entries(home):
            name = str(key).split('@', 1)[0]
            if not name or not install or name in seen_names:
                continue
            if not clacoto_plugin_enabled(name, home=home):
                continue
            root = Path(install)
            try:
                real = str(root.resolve())
            except OSError:
                real = str(root)
            if real in seen or not root.is_dir():
                continue
            seen.add(real)
            seen_names.add(name)
            out.append((name, root))
    except Exception:                                             # noqa: BLE001 — no registry: the core alone
        pass
    return out


def _clacoto_hook_widgets_labels(value) -> dict:
    """A text value as `{en, ru}`; a plain string is its own English and Russian."""
    if isinstance(value, dict):
        en = str(value.get('en') or '')
        return {'en': en, 'ru': str(value.get('ru') or en)}
    text = str(value or '')
    return {'en': text, 'ru': text}


def _clacoto_hook_widgets_read_declaration(path: Path, plugin: str) -> dict:
    """One declaration with its golden texts read; broken samples are skipped, never raised."""
    data = json.loads(path.read_text(encoding='utf-8'))
    base = path.parent
    hooks = []
    for one in data.get('hooks') or []:
        if not isinstance(one, dict):
            continue
        samples = []
        for sample in one.get('samples') or []:
            if not isinstance(sample, dict):
                continue
            try:
                input_value = json.loads((base / sample['input']).read_text(encoding='utf-8'))
                golden = (base / sample['golden']).read_text(encoding='utf-8')
            except (OSError, ValueError, KeyError):
                continue
            samples.append({
                'id': str(sample.get('id') or ''),
                'label': _clacoto_hook_widgets_labels(sample.get('label')),
                'note': _clacoto_hook_widgets_labels(sample.get('note')),
                'renderer': sample.get('renderer') or '',
                'field': str(sample.get('field') or ''),
                'text': golden,
                'input': input_value,
            })
        hooks.append({
            'id': str(one.get('id') or ''),
            'module': str(one.get('module') or ''),
            'renderer': one.get('renderer') or '',
            'field': str(one.get('field') or ''),
            'title': _clacoto_hook_widgets_labels(one.get('title') or one.get('id') or ''),
            'what': _clacoto_hook_widgets_labels(one.get('what') or ''),
            'events': [str(x) for x in (one.get('events') or [])],
            'samples': samples,
        })
    agent_only = []
    silent = []
    for one in data.get('agent_only') or []:
        if not isinstance(one, dict):
            continue
        agent_only.append({
            'plugin': plugin,
            'hook': str(one.get('hook') or one.get('id') or ''),
            'events': [str(x) for x in (one.get('events') or [])],
            'what': _clacoto_hook_widgets_labels(one.get('what') or ''),
        })
    for one in data.get('silent') or []:
        if not isinstance(one, dict):
            continue
        silent.append({
            'plugin': plugin,
            'hook': str(one.get('hook') or one.get('id') or ''),
            'events': [str(x) for x in (one.get('events') or [])],
            'what': _clacoto_hook_widgets_labels(one.get('what') or ''),
        })
    return {'plugin': plugin, 'path': str(path), 'hooks': hooks, 'agent_only': agent_only,
            'silent': silent}


def _clacoto_hook_widgets_dict_keys(tree) -> set:
    """The string keys of every dict literal in a module (a cheap source classification)."""
    keys = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for key in node.keys:
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    keys.add(key.value)
    return keys


def _clacoto_hook_widgets_table_files(root: Path) -> list:
    """The `*_hook.py` files under a plugin root that carry a `*_HOOK_CHECKS` table."""
    out = []
    try:
        for path in root.rglob('*_hook.py'):
            parts = set(path.parts)
            if parts & {'.git', 'build', '.venv', 'node_modules', 'worktrees'}:
                continue
            try:
                text = path.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            if 'HOOK_CHECKS' in text and 'HOOK_EVENTS' in text:
                out.append(path)
    except OSError:
        pass
    return sorted(out)


def _clacoto_hook_widgets_module_io(root: Path, file_ref: str) -> tuple:
    """`(human, agent_only, silent, summary)` of one check's source.

    The flags read the dict keys it builds; the summary is the module docstring's first line,
    the plain sentence the page shows for a hook that ships no approved sample yet.
    """
    path = root / str(file_ref or '')
    if not path.is_file():
        return False, False, False, ''
    try:
        tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
    except (OSError, SyntaxError):
        return False, False, False, ''
    keys = _clacoto_hook_widgets_dict_keys(tree)
    agent = 'additionalContext' in keys
    human = ('systemMessage' in keys or 'permissionDecisionReason' in keys
             or ('decision' in keys and 'reason' in keys))
    doc = ast.get_docstring(tree) or ''
    summary = next((line.strip() for line in doc.splitlines() if line.strip()), '')
    if len(summary) > 260:
        summary = summary[:257].rstrip() + '…'
    return human, agent, not (human or agent), summary


def _clacoto_hook_widgets_discovered(root: Path, plugin: str) -> dict:
    """Hooks of a plugin without a declaration: its tables read as data, never imported."""
    hooks = []
    agent_only = []
    silent = []
    seen = set()
    for path in _clacoto_hook_widgets_table_files(root):
        try:
            tree = ast.parse(path.read_text(encoding='utf-8', errors='replace'))
        except (OSError, SyntaxError):
            continue
        checks, events = {}, {}
        for node in tree.body:
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            name = targets[0].id if targets and isinstance(targets[0], ast.Name) else ''
            if not (name.endswith('HOOK_CHECKS') or name.endswith('HOOK_EVENTS')):
                continue
            try:
                value = ast.literal_eval(node.value)
            except (ValueError, TypeError, SyntaxError):
                continue
            if name.endswith('HOOK_CHECKS') and isinstance(value, dict):
                checks = value
            elif name.endswith('HOOK_EVENTS') and isinstance(value, dict):
                events = value
        if not checks:
            continue
        by_check = {}
        for row, names in events.items():
            event = row[0] if isinstance(row, (tuple, list)) and row else str(row)
            for one in names or ():
                by_check.setdefault(str(one), [])
                if event not in by_check[str(one)]:
                    by_check[str(one)].append(event)
        for name, entry in checks.items():
            if not isinstance(entry, dict) or name in seen:
                continue
            seen.add(name)
            file_ref = str(entry.get('file') or '')
            human, agent, quiet, summary = _clacoto_hook_widgets_module_io(root, file_ref)
            events_of = by_check.get(str(name), [])
            if human or entry.get('kind') == 'gate':
                what_text = summary or 'No approved sample yet — the hook ships in its own repository.'
                if summary and events_of:
                    what_text = what_text.rstrip(' .') + '. Runs on ' + ', '.join(events_of) + '.'
                hooks.append({
                    'id': str(name),
                    'module': str(entry.get('module') or ''),
                    'renderer': '',
                    'field': '',
                    'title': _clacoto_hook_widgets_labels(str(name)),
                    'what': _clacoto_hook_widgets_labels(what_text),
                    'events': events_of,
                    'samples': [],
                    'approved': False,
                })
            if agent:
                agent_only.append({
                    'plugin': plugin,
                    'hook': str(name),
                    'events': events_of,
                    'what': _clacoto_hook_widgets_labels(
                        'additionalContext — agent only, not a terminal line.'),
                })
            if quiet:
                silent.append({
                    'plugin': plugin,
                    'hook': str(name),
                    'events': events_of,
                    'what': _clacoto_hook_widgets_labels(
                        'Nothing reaches the terminal and no agent context is added.'),
                })
    return {'plugin': plugin, 'path': str(root), 'hooks': hooks, 'agent_only': agent_only,
            'silent': silent}


def _clacoto_hook_widgets_last(hook: dict, record) -> dict:
    """The last-real-output block of one hook: chosen text, comparison mark and differing lines."""
    samples = hook.get('samples') or []
    field = str(hook.get('field') or '')
    renderer = hook.get('renderer')
    if record:
        variant = str(record.get('variant') or '')
        sample = next((one for one in samples if one.get('id') == variant), None)
        if sample:
            field = str(sample.get('field') or field)
            renderer = sample.get('renderer') or renderer
    if not record:
        return {'status': 'no_sample' if not samples else 'never', 'text': '',
                'at': 0, 'event': '', 'differing': [], 'texts': [], 'note': ''}
    comparison = clacoto_hook_widgets_compare(renderer, field, record, samples)
    return {
        'status': comparison.get('status') or '',
        'text': comparison.get('text') or '',
        'at': float(record.get('at') or 0),
        'event': str(record.get('event') or ''),
        'variant': str(record.get('variant') or ''),
        'differing': comparison.get('differing') or [],
        'note': comparison.get('note') or '',
        'texts': record.get('texts') or [],
    }

def _clacoto_hook_widgets_enabled() -> bool:
    """Whether recording is on: explicit off, probe/test origin without an explicit store off."""
    if str(os.environ.get(CLACOTO_HOOK_WIDGETS_OFF_ENV, '') or '').strip().lower() in (
            '1', 'true', 'yes', 'on'):
        return False
    if str(os.environ.get('TOOL_USAGE_OFF', '') or '').strip().lower() in ('1', 'true', 'yes', 'on'):
        return False
    explicit = bool(os.environ.get(CLACOTO_HOOK_WIDGETS_DIR_ENV))
    if os.environ.get('CLACOTO_USAGE_PROBE') and not explicit:
        return False
    if os.environ.get('PYTEST_CURRENT_TEST') and not explicit:
        return False
    return True

