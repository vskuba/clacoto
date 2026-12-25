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
Documentation: clacoto_hook
"""
import ast
import contextlib
import difflib
import importlib
import json
import os
import re
import sys
import time
from pathlib import Path

CLACOTO_HOOK_WIDGETS_CONTRACT = 2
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
            'input': value, 'variant': str(variant or ''), 'at': time.time(),
            'plugin_version': _clacoto_hook_widgets_plugin_version(str(module)),
            'layer_version': clacoto_hook_widgets_layer_version()}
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
        for key in ('plugin_version', 'layer_version'):
            if pending.get(key):
                entry[key] = pending[key]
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


def clacoto_hook_widgets_shown() -> list:
    """The newest printed text of every registered hook, newest first.

    Reads every JSON file of the store folder; a broken file is skipped and a missing
    folder gives []. The package is the first part of the module path with `_` turned
    into `-` (`my_addon` -> `my-addon`) and the name is the entry's `check`; only
    the newest entry of each `(package, name, variant)` is kept, and only when
    `(package, name)` is in the common hook registry — records of retired module names
    drop out by this rule. A row carries `package`, `name`, `variant`, `event`, `at`
    and `texts`.

    Search: last printed hook texts, hook widgets shown rows, terminal texts for the page
    """
    try:
        from clacoto.hook_.hook_record import hook_record_discover    # noqa: PLC0415
    except ImportError:
        return []
    try:
        found = hook_record_discover() or {}
    except Exception:                                             # noqa: BLE001 — a registry break keeps the page empty
        return []
    known = set()
    for record in found.get('records') or []:
        get = record.get if isinstance(record, dict) else lambda key, default='': getattr(record, key, default)
        package = str(get('package', '') or '').split('.')[0].replace('_', '-')
        if package and get('name'):
            known.add((package, str(get('name'))))
    folder = Path(clacoto_hook_widgets_store_dir())
    if not folder.is_dir():
        return []
    best = {}
    try:
        paths = sorted(folder.glob('*.json'))
    except OSError:
        return []
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not data.get('module') or not isinstance(data.get('entries'), list):
            continue
        package = str(data['module']).split('.')[0].replace('_', '-')
        for entry in data['entries']:
            if not isinstance(entry, dict) or not entry.get('check'):
                continue
            name = str(entry['check'])
            if (package, name) not in known:
                continue
            try:
                at = float(entry.get('at') or 0)
            except (TypeError, ValueError):
                at = 0.0
            key = (package, name, str(entry.get('variant') or ''))
            if key in best and best[key]['at'] >= at:
                continue
            texts = [{'field': str(one.get('field') or ''), 'text': str(one.get('text') or '')}
                     for one in entry.get('texts') or [] if isinstance(one, dict)]
            best[key] = {'package': package, 'name': name, 'variant': str(entry.get('variant') or ''),
                         'event': str(entry.get('event') or ''), 'at': at, 'texts': texts}
    return sorted(best.values(), key=lambda row: (-row['at'], row['package'], row['name'], row['variant']))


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


def clacoto_hook_widgets_layer_version() -> str:
    """The clacoto core version that is imported in this process, or an empty string.

    Search: installed layer version, project layer version stamp
    """
    try:
        return _clacoto_hook_widgets_manifest(_clacoto_hook_widgets_layer_root())[1]
    except Exception:                                             # noqa: BLE001 — a version is optional
        return ''


def clacoto_hook_widgets_versions(plugin: str = '', spec='') -> dict:
    """The printed/wrote/installed/layer versions of one comparison, all strings.

    Search: hook widget version stamps, emitter installed layer version
    """
    module, _ = _clacoto_hook_widgets_renderer(spec)
    current = _clacoto_hook_widgets_module_version(module)
    installed = _clacoto_hook_widgets_installed_version(plugin, current)
    return {'plugin': str(plugin or ''), 'current': current, 'installed': installed,
            'layer': clacoto_hook_widgets_layer_version()}


def clacoto_hook_widgets_compare(spec, field: str, record: dict, samples: list,
                                 plugin: str = '') -> dict:
    """The match state of one recorded output against the current renderer.

    `samples` non-empty means the hook has an approved sample; without one the state is
    `no approved sample` and no re-render is claimed. A recorded output whose renderer input
    was not captured is a mismatch note, never a claimed match. A record whose input carries
    an older layer's choices, or whose printed plugin version differs from the installed one,
    differs even when the current renderer happens to paint the old input the same way, and
    names the reason and the action in plain words.

    Search: compare recorded hook output with renderer, hook output match state, version skew reason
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
    versions = clacoto_hook_widgets_versions(plugin, spec)
    versions.update({'printed': str(record.get('plugin_version') or ''),
                     'wrote': str(record.get('layer_version') or '')})
    if 'input' not in record:
        reason = _clacoto_hook_widgets_skew_reason(record, versions, True)
        return {'status': 'differs', 'differing': [], 'text': text,
                'note': str(record.get('input_note') or 'the renderer input was not recorded'),
                'reason': reason, 'versions': versions}
    try:
        rendered = clacoto_hook_widgets_render(spec, record.get('input'))
    except Exception as bad:                                      # noqa: BLE001 — the page shows the breakage
        reason = _clacoto_hook_widgets_skew_reason(record, versions, True)
        return {'status': 'differs', 'differing': [], 'text': text,
                'note': f'the current renderer failed: {type(bad).__name__}: {bad}',
                'reason': reason, 'versions': versions}
    differs = rendered != text
    reason = _clacoto_hook_widgets_skew_reason(record, versions, differs)
    if not differs and not reason:
        return {'status': 'match', 'differing': [], 'text': text, 'note': '',
                'reason': '', 'versions': versions}
    differing = clacoto_hook_widgets_diff(rendered, text) if differs else []
    return {'status': 'differs', 'differing': differing, 'text': text, 'note': '',
            'reason': reason, 'versions': versions}


def clacoto_hook_widgets_failure_format(payload) -> str:
    """The line a human sees when the hook itself broke, was skipped or timed out.

    Search: hook failure stderr line, hook timeout skipped terminal message
    """
    payload = payload if isinstance(payload, dict) else {}
    func = str(payload.get('func') or 'check')
    if payload.get('kind') == 'timeout' or payload.get('timeout'):
        cap = int(payload.get('cap_ms') or 0)
        return f'clacoto hook {func} ran over its {cap} ms ceiling and was stopped, the answer is dropped'
    if payload.get('kind') == 'skip' or payload.get('skip'):
        bad = str(payload.get('error') or 'unknown error')
        return f'clacoto hook {func} skipped due to its own breakage: {bad}'
    bad = str(payload.get('error') or 'unknown error')
    return f'clacoto hook {func} skipped due to its own breakage: {bad}'


def clacoto_hook_widgets_state_ids(spec) -> list:
    """The explicitly enumerated state ids a hook's `states` reference returns.

    Search: list hook renderer states for completeness test
    """
    module, func = _clacoto_hook_widgets_renderer(spec)
    if not module or not func:
        return []
    value = getattr(importlib.import_module(module), func)()
    if isinstance(value, dict):
        return [str(key) for key in value]
    return [str(one) for one in value]


def clacoto_hook_widgets_state_of(spec, value) -> str:
    """The state id a hook's `state_of` reference returns for one fixed/recorded input.

    Search: resolve hook output state for one sample input
    """
    module, func = _clacoto_hook_widgets_renderer(spec)
    if not module or not func:
        return ''
    return str(getattr(importlib.import_module(module), func)(value) or '')


def clacoto_hook_widgets_verify_declaration(path) -> list:
    """Completeness and golden issues of one `hook_widgets.json`; empty means every state is covered.

    Every state the hook's `states` function names has a sample, every sample names a known state
    and reaches it through `state_of`, and every non-historical sample renders byte-for-byte to
    its golden file. A silent sample must render to an empty string; an old-look sample marked
    `historical` only has to keep its non-empty golden.

    Search: verify hook widget states and samples, completeness test for hook renderer branches
    """
    path = Path(path)
    data = json.loads(path.read_text(encoding='utf-8'))
    base = path.parent
    issues = []
    for hook in data.get('hooks') or []:
        if not isinstance(hook, dict):
            continue
        hid = str(hook.get('id') or '')
        states = clacoto_hook_widgets_state_ids(hook.get('states'))
        samples = [one for one in hook.get('samples') or [] if isinstance(one, dict)]
        ids = [str(one.get('id') or '') for one in samples]
        if not states:
            issues.append(f'{hid}: no state list')
        if len(ids) != len(set(ids)):
            issues.append(f'{hid}: duplicate sample ids')
        for missing in sorted(set(states) - set(ids)):
            issues.append(f'{hid}: state {missing} has no sample')
        for unknown in sorted(set(ids) - set(states)):
            issues.append(f'{hid}: sample {unknown} is not a declared state')
        for sample in samples:
            sid = str(sample.get('id') or '')
            kind = str(sample.get('kind') or 'human')
            for field in ('label', 'note'):
                if not _clacoto_hook_widgets_text(sample.get(field)):
                    issues.append(f'{hid}.{sid}: {field} is empty')
            try:
                value = json.loads((base / sample['input']).read_text(encoding='utf-8'))
                golden = (base / sample['golden']).read_text(encoding='utf-8')
            except (OSError, ValueError, KeyError):
                issues.append(f'{hid}.{sid}: input or golden is missing')
                continue
            try:
                got = clacoto_hook_widgets_state_of(hook.get('state_of'), value)
                if got != sid:
                    issues.append(f'{hid}.{sid}: state_of returned {got!r}')
            except Exception as bad:                              # noqa: BLE001 — reported as an issue
                issues.append(f'{hid}.{sid}: state_of failed: {type(bad).__name__}: {bad}')
            if kind == 'historical':
                if not golden.strip():
                    issues.append(f'{hid}.{sid}: historical golden is empty')
                continue
            try:
                rendered = clacoto_hook_widgets_render(sample.get('renderer') or hook.get('renderer'), value)
            except Exception as bad:                              # noqa: BLE001 — reported as an issue
                issues.append(f'{hid}.{sid}: renderer failed: {type(bad).__name__}: {bad}')
                continue
            if rendered != golden:
                issues.append(f'{hid}.{sid}: renderer output differs from golden')
            if kind == 'silent' and rendered != '':
                issues.append(f'{hid}.{sid}: silent sample renders text')
    return issues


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
            hook['plugin'] = group.get('plugin') or ''
            hook['last'] = _clacoto_hook_widgets_last(hook, record, group.get('plugin') or '')
    return {'contract': CLACOTO_HOOK_WIDGETS_CONTRACT, 'plugins': plugins,
            'agent_only': agent_only, 'silent': silent}


def _clacoto_hook_widgets_manifest(root) -> tuple:
    """`(name, version)` of a plugin root manifest; empty strings when it cannot be read."""
    try:
        data = json.loads((Path(root) / '.claude-plugin' / 'plugin.json').read_text(encoding='utf-8'))
        if isinstance(data, dict):
            return str(data.get('name') or ''), str(data.get('version') or '')
    except (OSError, ValueError):
        pass
    return '', ''


def _clacoto_hook_widgets_module_root(module: str):
    """The plugin root of an imported module, found by walking its file to `.claude-plugin`."""
    mod = sys.modules.get(str(module or ''))
    file = str(getattr(mod, '__file__', '') or '')
    if not file:
        try:
            import importlib.util
            spec = importlib.util.find_spec(str(module or ''))
            file = str(getattr(spec, 'origin', '') or '')
        except Exception:                                         # noqa: BLE001 — an optional stamp
            file = ''
    if not file:
        return None
    try:
        path = Path(file).resolve()
    except OSError:
        return None
    for parent in path.parents:
        if (parent / '.claude-plugin' / 'plugin.json').is_file():
            return parent
    return None


def _clacoto_hook_widgets_module_version(module: str) -> str:
    """The plugin version of a module's own plugin root; empty when it cannot be found."""
    root = _clacoto_hook_widgets_module_root(module)
    if root is not None:
        return _clacoto_hook_widgets_manifest(root)[1]
    return clacoto_hook_widgets_layer_version()


def _clacoto_hook_widgets_plugin_version(module: str) -> str:
    """The plugin version of the module that emits a hook answer; empty when unknown."""
    return _clacoto_hook_widgets_module_version(module)


def _clacoto_hook_widgets_installed_version(plugin: str, current: str) -> str:
    """The newest registry version of a plugin; falls back to the current code's version."""
    try:
        from clacoto.clacoto.clacoto_extensions import clacoto_plugin_registry_records
        rows = [row for row in clacoto_plugin_registry_records(os.path.expanduser('~'))
                if row and row[0] == str(plugin or '')]
        if rows:
            best = max(enumerate(rows), key=lambda pair: (
                pair[1][3] if len(pair[1]) > 3 else '',
                pair[1][4] if len(pair[1]) > 4 else '',
                pair[0]))
            return str(best[1][2] or current)
    except Exception:                                             # noqa: BLE001 — no registry: current code
        pass
    return str(current or '')


def _clacoto_hook_widgets_old_data(record: dict) -> bool:
    """Whether the recorded input is a search record from an older layer without weight/confidence."""
    value = record.get('input')
    if not isinstance(value, dict):
        return False
    for record in value.get('shown') or []:
        if not isinstance(record, dict):
            continue
        steps = record.get('steps')
        for step in (steps if isinstance(steps, list) and steps else [record]):
            if not isinstance(step, dict):
                continue
            choices = step.get('choices')
            if isinstance(choices, list) and choices:
                for choice in choices:
                    if isinstance(choice, dict) and (
                            'weight' not in choice or 'confidence' not in choice):
                        return True
            elif step.get('lexical') and step.get('confidence') is None \
                    and step.get('lexical_score') is None:
                return True
    return False


def _clacoto_hook_widgets_skew_reason(record: dict, versions: dict, rendered_differs: bool) -> str:
    """Plain words for why a recorded output differs: which version, which installed, what to do."""
    printed = str(versions.get('printed') or '')
    installed = str(versions.get('installed') or '')
    wrote = str(versions.get('wrote') or '')
    layer = str(versions.get('layer') or '')
    value = record.get('input') if isinstance(record.get('input'), dict) else {}
    got_layer = str(value.get('layer_version') or '')
    plugin = str(versions.get('plugin') or 'plugin')
    if _clacoto_hook_widgets_old_data(record):
        source = wrote or got_layer or 'not recorded'
        return (f'The record was written by an older project layer (version {source}); its choices '
                f'have no weight/confidence, so the rows have no bar and no percent. Installed layer: '
                f'{layer or "not recorded"}. Update the project layer (the clacoto pip package).')
    if wrote and layer and wrote != layer:
        return (f'The record was written by project layer {wrote}; installed layer is {layer}. '
                'Update the project layer (the clacoto pip package) and reload plugins.')
    if got_layer and layer and got_layer != layer:
        return (f'The record was written by project layer {got_layer}; installed layer is {layer}. '
                'Update the project layer (the clacoto pip package) and reload plugins.')
    if printed and installed and printed != installed:
        return (f'Printed by {plugin} {printed}; installed is {installed}. This open session still '
                'runs an older plugin: reload plugins (or restart the session).')
    if rendered_differs:
        if not printed and installed:
            return (f'The record does not say which {plugin} version printed it; installed is {installed}. '
                    'If this is the old look, the open session still runs an older plugin: reload plugins.')
        if printed and installed and printed == installed:
            return (f'The renderer differs although {plugin} {printed} is both printed and installed. '
                    'The renderer changed in place: reload plugins or regenerate the approved sample.')
        if not installed:
            return (f'Printed by {plugin} {printed or "an unrecorded version"}; the installed version '
                    'is unknown. Reload plugins, then regenerate the approved sample.')
    return ''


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
    file_write_atomic(path, json.dumps(data, ensure_ascii=False), mode=0o600)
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
    for hooks in (base / 'hooks', *sorted(base.glob('src/*/hook_'))):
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


def _clacoto_hook_widgets_text(value) -> str:
    """A declared text as one English string; an older `{en, …}` table gives its English half."""
    return str((value.get('en') if isinstance(value, dict) else value) or '')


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
                'label': _clacoto_hook_widgets_text(sample.get('label')),
                'note': _clacoto_hook_widgets_text(sample.get('note')),
                'kind': str(sample.get('kind') or 'human'),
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
            'states': one.get('states') or '',
            'state_of': one.get('state_of') or '',
            'title': _clacoto_hook_widgets_text(one.get('title') or one.get('id') or ''),
            'what': _clacoto_hook_widgets_text(one.get('what') or ''),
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
            'what': _clacoto_hook_widgets_text(one.get('what') or ''),
        })
    for one in data.get('silent') or []:
        if not isinstance(one, dict):
            continue
        silent.append({
            'plugin': plugin,
            'hook': str(one.get('hook') or one.get('id') or ''),
            'events': [str(x) for x in (one.get('events') or [])],
            'what': _clacoto_hook_widgets_text(one.get('what') or ''),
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
                    'title': _clacoto_hook_widgets_text(str(name)),
                    'what': _clacoto_hook_widgets_text(what_text),
                    'events': events_of,
                    'samples': [],
                    'approved': False,
                })
            if agent:
                agent_only.append({
                    'plugin': plugin,
                    'hook': str(name),
                    'events': events_of,
                    'what': _clacoto_hook_widgets_text(
                        'additionalContext — agent only, not a terminal line.'),
                })
            if quiet:
                silent.append({
                    'plugin': plugin,
                    'hook': str(name),
                    'events': events_of,
                    'what': _clacoto_hook_widgets_text(
                        'Nothing reaches the terminal and no agent context is added.'),
                })
    return {'plugin': plugin, 'path': str(root), 'hooks': hooks, 'agent_only': agent_only,
            'silent': silent}


def _clacoto_hook_widgets_last(hook: dict, record, plugin: str = '') -> dict:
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
                'at': 0, 'event': '', 'differing': [], 'texts': [], 'note': '',
                'reason': '', 'versions': clacoto_hook_widgets_versions(plugin, renderer)}
    comparison = clacoto_hook_widgets_compare(renderer, field, record, samples, plugin=plugin)
    return {
        'status': comparison.get('status') or '',
        'text': comparison.get('text') or '',
        'at': float(record.get('at') or 0),
        'event': str(record.get('event') or ''),
        'variant': str(record.get('variant') or ''),
        'differing': comparison.get('differing') or [],
        'note': comparison.get('note') or '',
        'reason': comparison.get('reason') or '',
        'versions': comparison.get('versions') or {},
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

