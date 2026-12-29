"""Approved terminal looks of the hooks and the bounded record of what they showed.

The pieces live here, in the core, and never name an extension:

* the **core samples** — the core declares an approved look by file name beside its widgets:
  `<hook id>_<state>.json` with `<hook id>_<state>.ans`, and one `<hook id>_silent.json`
  with an empty `.ans`. `widget_proof` proves those samples byte for byte.
* the **record** — the dispatcher stages the renderer input right before a check returns and
  records the human text it really emitted, bounded to the last few runs per hook, under
  `~/.cache/clacoto/hook_widgets/` (0600, local machine only, never in a repository). The write
  is failure-soft and skips probe/test origins; the common path costs one small file write.

The module top is stdlib-only: the dispatcher imports it on every hook event, so staging an
input is a few dict operations and recording is lazy.

Search: hook widgets tab, approved hook sample, terminal output golden, last real hook output
Documentation: clacoto_hook
"""
import contextlib
import importlib
import json
import os
import re
import sys
import time
from pathlib import Path

CLACOTO_HOOK_WIDGETS_DIR_ENV = 'CLACOTO_HOOK_WIDGETS_DIR'
CLACOTO_HOOK_WIDGETS_OFF_ENV = 'CLACOTO_HOOK_WIDGETS_OFF'
CLACOTO_HOOK_WIDGETS_KEEP = 3
CLACOTO_HOOK_WIDGETS_TEXT_MAX = 32 * 1024
CLACOTO_HOOK_WIDGETS_INPUT_MAX = 32 * 1024

# The process-local staging of a renderer input between the hook check and the dispatcher's
# record: the check runs in this same interpreter, so no file is touched twice.
_CLACOTO_HOOK_WIDGETS_PENDING = {}

# The process-local staging of a record hook's "what happened" line, the same way:
# the hook stages one line right before returning, the dispatcher takes it for the
# common widget and drops it when the hook said nothing.
_CLACOTO_HOOK_WIDGETS_HAPPENED = {}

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


def clacoto_hook_widget_stage(module: str, line: str, min_gap_s: float = 0) -> None:
    """Stage the "what happened" line of one record hook; the dispatcher prints it.

    Failure-soft and in-memory, like `clacoto_hook_widgets_stage`: the hook calls it
    right before returning, only when it really wrote something. With `min_gap_s`
    the line is staged at most once per gap: the age of the last printed entry of
    this module in the store decides, no timers.

    Search: stage record hook happened line for the common widget
    """
    try:
        if not module or not str(line or '').strip():
            return
        if min_gap_s:
            entries = _clacoto_hook_widgets_read(_clacoto_hook_widgets_path(str(module)))
            last = entries[-1].get('at') if entries else None
            if last and time.time() - float(last) < float(min_gap_s):
                return
        _CLACOTO_HOOK_WIDGETS_HAPPENED[str(module)] = str(line)
    except Exception:                                             # noqa: BLE001 — never break the hook
        pass


def clacoto_hook_widget_on(package: str, name: str, widget_on: bool = False) -> bool:
    """Whether the hook's message is shown: the one rule for the dispatcher and the page.

    The `hooks.widgets_off` list wins, then `hooks.widgets_on`, then the record's
    `widget_on` declaration. A saved `hooks.widgets_off` of a person keeps its meaning.

    Search: is a hook widget on, hook message switch, widgets on off rule
    """
    package, name = str(package or '').strip(), str(name or '').strip()
    if package and name:
        key = f'{package}/{name}'
        if key in _clacoto_hook_widgets_off_set():
            return False
        if key in _clacoto_hook_widgets_on_set():
            return True
    return bool(widget_on)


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
        # The person sees the systemMessage only: a PreToolUse deny's reason is folded away
        # and a PostToolUse has no block, so the full agent text never reaches the eye.
        out.append({'field': 'systemMessage', 'text': str(answer['systemMessage'])})
        return out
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


def clacoto_hook_widgets_agent_fields(answer, event: str = '') -> list:
    """The texts one check answer gives the agent, in emission order, colour-free.

    `permissionDecisionReason` of a deny, `reason` of a block and `additionalContext`,
    from the top level and from `hookSpecificOutput`, each non-empty. A block that also
    carries `additionalContext` keeps only the context: it is the full text, the reason
    is its short look for the person. A refused prompt (`UserPromptSubmit` with a block)
    never reaches the agent, so it gives nothing. The text is plain: no ANSI codes.

    Search: agent text fields of a hook answer, what the hook tells the agent
    """
    if not isinstance(answer, dict) or (event == 'UserPromptSubmit' and answer.get('decision') == 'block'):
        return []
    specific = answer.get('hookSpecificOutput')
    specific = specific if isinstance(specific, dict) else {}
    out = []
    if answer.get('permissionDecision') == 'deny' or specific.get('permissionDecision') == 'deny':
        reason = str(answer.get('permissionDecisionReason')
                     or specific.get('permissionDecisionReason') or '')
        if reason:
            out.append({'field': 'permissionDecisionReason',
                        'text': _clacoto_hook_widgets_plain_reason(reason)})
    context = str(specific.get('additionalContext') or answer.get('additionalContext') or '')
    if answer.get('decision') == 'block' and not context:
        reason = str(answer.get('reason') or specific.get('reason') or '')
        if reason:
            out.append({'field': 'reason', 'text': _clacoto_hook_widgets_plain_reason(reason)})
    if context:
        out.append({'field': 'additionalContext',
                    'text': _clacoto_hook_widgets_plain_reason(context)})
    return out


def clacoto_hook_widgets_record(module: str, texts: list, event: str = '',
                                check: str = '', variant: str = '', agent: list = None) -> None:
    """Append the human text of one check answer to the bounded local store; never raises.

    `texts` is the list returned by `clacoto_hook_widgets_human_texts` and `agent` the one
    returned by `clacoto_hook_widgets_agent_fields`; an entry with only `agent` carries
    `texts: []`. The staged renderer input (when the hook staged one) rides the entry. One
    read, one atomic write of a small JSON file; the last `CLACOTO_HOOK_WIDGETS_KEEP` entries
    with `texts` and the last `CLACOTO_HOOK_WIDGETS_KEEP` with `agent` are kept, so a run of
    agent-only entries never pushes a printed one out. Failure-soft by design: a widget
    record must never slow, fail or change a hook's answer.

    Search: record last real hook output, bounded local hook widget store
    """
    try:
        if not module or not (texts or agent) or not _clacoto_hook_widgets_enabled():
            return
        pending = _CLACOTO_HOOK_WIDGETS_PENDING.pop(str(module), {}) or {}
        entry = {
            'at': round(time.time(), 3),
            'event': str(event or ''),
            'check': str(check or ''),
            'variant': str(variant or pending.get('variant') or ''),
            'texts': [{'field': str(one.get('field') or ''), 'text': str(one.get('text') or '')}
                      for one in texts if isinstance(one, dict)],
            'agent': [{'field': str(one.get('field') or ''), 'text': str(one.get('text') or '')}
                      for one in agent or [] if isinstance(one, dict)],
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
        keep = set()
        for want in ('texts', 'agent'):
            found = 0
            for index in range(len(entries) - 1, -1, -1):
                if entries[index].get(want) and found < CLACOTO_HOOK_WIDGETS_KEEP:
                    keep.add(index)
                    found += 1
        entries = [one for index, one in enumerate(entries) if index in keep]
        _clacoto_hook_widgets_write(path, {'module': str(module), 'entries': entries})
    except Exception:                                             # noqa: BLE001 — never break the hook
        pass


def clacoto_hook_widgets_shown() -> list:
    """The newest printed text of every registered hook, newest first.

    Reads every JSON file of the store folder; a broken file is skipped and a missing
    folder gives []. The package is the first part of the module path with `_` turned
    into `-` (`my_addon` -> `my-addon`) and the name is the entry's `check`; only
    the newest entry of each `(package, name, variant)` is kept, and only when
    `(package, name)` is in the common hook registry — records of retired module names
    drop out by this rule. A row carries `package`, `name`, `variant`, `event`, `at`,
    `texts` and `on` — whether the hook's widget is on (`hooks.widgets_off`).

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
    known = {}
    for record in found.get('records') or []:
        get = record.get if isinstance(record, dict) else lambda key, default='': getattr(record, key, default)
        package = str(get('package', '') or '').split('.')[0].replace('_', '-')
        if package and get('name'):
            key = (package, str(get('name')))
            known[key] = known.get(key, False) or bool(get('widget_on', False))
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
            if not isinstance(entry, dict) or not entry.get('check') or not entry.get('texts'):
                continue          # an agent-only entry prints nothing: the older printed one stands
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
    for row in best.values():
        row['on'] = clacoto_hook_widget_on(row['package'], row['name'],
                                           known.get((row['package'], row['name']), False))
    return sorted(best.values(), key=lambda row: (-row['at'], row['package'], row['name'], row['variant']))


def clacoto_hook_widgets_looks() -> list:
    """The approved looks of every registered hook, from its own package's samples.

    For every registered hook (the same registry and the same `package`/`name` naming as
    `clacoto_hook_widgets_shown`), the approved looks of its own package: the `.ans`
    files of the `widgets` folders under the package of the hook's `run` module, installed
    or from a checkout — core never names an add-on. A file `<hook id>_<state>.ans` maps
    to the longest registered name of the package that prefixes it; the state is the rest.
    Empty looks, `silent` and `failure` are left out. `about` is the state in plain words, from the
    `about` key of the sample's `.json` ('' without one). Each row also carries `on` — whether
    the hook's widget is on (`hooks.widgets_off`) — and `off_text`: what the person sees
    when it is off ('' for a hidden message, the short reason line for a supported block,
    the look itself where the event cannot deliver the full reason to the agent). Order:
    registry order, then state by name, then one neutral sample of the common widget per
    role with an empty `package` (`example`, `common`). A missing or unreadable folder gives no rows,
    never an exception.

    Search: approved hook looks, hook widget samples list, dashboard hook looks
    """
    try:
        from clacoto.hook_.hook_record import hook_record_discover    # noqa: PLC0415
    except ImportError:
        return []
    try:
        found = hook_record_discover() or {}
    except Exception:                                             # noqa: BLE001 — a registry break keeps the page empty
        return []
    hooks, seen, meta = [], set(), {}
    for record in found.get('records') or []:
        package = str(_clacoto_hook_widgets_record_value(record, 'package') or '') \
            .split('.')[0].replace('_', '-')
        name = str(_clacoto_hook_widgets_record_value(record, 'name') or '')
        if not (package and name):
            continue
        if (package, name) not in seen:
            seen.add((package, name))
            hooks.append((package, name, str(_clacoto_hook_widgets_record_value(record, 'run') or '')))
            meta[(package, name)] = {'events': set(), 'kinds': {}, 'widget_on': False, 'does': '',
                                     'badges': False, 'outcomes': ()}
        events = _clacoto_hook_widgets_record_value(record, 'events') or ()
        if isinstance(events, str):
            events = (events,)
        kind = str(_clacoto_hook_widgets_record_value(record, 'kind') or '')
        for event in events:
            event = str(event)
            meta[(package, name)]['events'].add(event)
            meta[(package, name)]['kinds'].setdefault(event, kind)
        meta[(package, name)]['widget_on'] = meta[(package, name)]['widget_on'] \
            or bool(_clacoto_hook_widgets_record_value(record, 'widget_on'))
        meta[(package, name)]['badges'] = meta[(package, name)]['badges'] \
            or bool(_clacoto_hook_widgets_record_value(record, 'badges'))
        if not meta[(package, name)]['outcomes']:
            meta[(package, name)]['outcomes'] = tuple(
                _clacoto_hook_widgets_record_value(record, 'outcomes') or ())
        if not meta[(package, name)]['does']:
            meta[(package, name)]['does'] = str(
                _clacoto_hook_widgets_record_value(record, 'does') or '')
    names_by_package = {}
    for package, name, _run in hooks:
        names_by_package.setdefault(package, set()).add(name)
    files_by_package = {}
    out = []
    for package, name, _run in hooks:
        if package not in files_by_package:
            files_by_package[package] = _clacoto_hook_widgets_sample_files_for(package, hooks)
        rows = []
        for path in files_by_package[package]:
            matched = _clacoto_hook_widgets_state(path.stem, names_by_package[package])
            if not matched or matched[0] != name:
                continue
            state = matched[1]
            if state in ('silent', 'failure'):
                continue
            try:
                text = path.read_text(encoding='utf-8')
            except (OSError, UnicodeDecodeError):
                continue
            if not text.strip():
                continue
            rows.append({'package': package, 'name': name, 'state': state,
                         'about': _clacoto_hook_widgets_about(path), 'text': text,
                         'on': clacoto_hook_widget_on(package, name,
                                                      meta[(package, name)]['widget_on']),
                         'off_text': _clacoto_hook_widgets_off_text(meta[(package, name)], text)})
        if not rows:
            sample = _clacoto_hook_widgets_common_sample(name, meta[(package, name)])
            if sample:
                rows.append({'package': package, 'name': name, 'state': 'common', 'about': '',
                             'text': sample,
                             'on': clacoto_hook_widget_on(package, name,
                                                          meta[(package, name)]['widget_on']),
                             'off_text': _clacoto_hook_widgets_off_text(
                                 meta[(package, name)], sample)})
        for row in rows:
            row['text'] = _clacoto_hook_widgets_rebadge_look(
                meta[(package, name)], row['text'])
            _clacoto_hook_widgets_title_look(package + '/' + name, row)
        out.extend(sorted(rows, key=lambda row: row['state']))
    return out + _clacoto_hook_widgets_neutral_looks() if out else out


def clacoto_hook_widgets_agent_texts() -> list:
    """The texts every registered hook told the agent: real runs first, then examples.

    For every registered hook, in registry order, first the newest recorded entry with
    `agent` texts per `(package, name, state=variant)` — one row per agent field of that
    entry, `at` > 0 the real run's time — then the examples: the `<function>_agent`, else `<function>_format` of
    the hook's module applied to each `<hook id>_<state>.json` beside its `.ans` (the same
    search as `clacoto_hook_widgets_looks`; `silent` and `failure` left out), `at` == 0.
    An example result with ANSI codes is the person's look, not the agent's text, and is
    skipped; a broken sample or module gives no row. A row carries `package`, `name`,
    `state`, `about` (the state in plain words), `event`, `field`, `text`, `at` and
    `prompt` — the constant text of the hook for this state: the sample's `prompt` lines
    joined with `\\n`, the run-time places standing as `<snake_case>` gaps. Both the
    example row and the real rows of a state carry the same `prompt`, looked up by
    `(package, name, state)`; a run which named no state gets the state of the sample whose
    `prompt` its text follows; a hook without a sample of its own, or a sample without a
    `prompt`, gets ''. Text is plain, no ANSI codes. Order:
    registry order, real before examples, newest first inside the real rows.

    Search: what the hook told the agent, agent texts of hooks, dashboard hook agent texts
    """
    hooks = _clacoto_hook_widgets_agent_registry()
    if not hooks:
        return []
    known = {(hook['package'], hook['name']) for hook in hooks}
    names_by_package = {}
    for hook in hooks:
        names_by_package.setdefault(hook['package'], set()).add(hook['name'])
    tuples = [(hook['package'], hook['name'], hook['run']) for hook in hooks]
    by_hook = {}
    for (package, name, _variant), one in _clacoto_hook_widgets_agent_real(known).items():
        by_hook.setdefault((package, name), []).append((_variant, one))
    files_by_package = {}
    out = []
    for hook in hooks:
        if hook['package'] not in files_by_package:
            files_by_package[hook['package']] = _clacoto_hook_widgets_sample_files_for(
                hook['package'], tuples)
        abouts = {_clacoto_hook_widgets_state(path.stem, names_by_package[hook['package']]): path
                  for path in files_by_package[hook['package']]}
        for variant, one in sorted(by_hook.get((hook['package'], hook['name']), []),
                                   key=lambda pair: -pair[1]['at']):
            sample = abouts.get((hook['name'], variant))
            state = variant
            if sample is None and not variant:
                state, sample = _clacoto_hook_widgets_agent_state(hook['name'], one['agent'], abouts)
            for item in one['agent']:
                out.append({'package': hook['package'], 'name': hook['name'],
                            'state': state, 'event': one['event'],
                            'about': _clacoto_hook_widgets_about(sample),
                            'field': item['field'], 'text': item['text'], 'at': one['at'],
                            'prompt': _clacoto_hook_widgets_prompt(sample)})
        out.extend(_clacoto_hook_widgets_agent_examples(
            hook, files_by_package[hook['package']], names_by_package))
    return out


_CLACOTO_HOOK_WIDGETS_COMMON_EXAMPLES = {
    'gate': 'example: the call was stopped',
    'show': 'example: the agent was told',
    'record': 'example: one entry was noted',
}

def clacoto_hook_widgets_layer_version() -> str:
    """The clacoto core version that is imported in this process, or an empty string.

    Search: installed layer version, project layer version stamp
    """
    try:
        return _clacoto_hook_widgets_manifest(_clacoto_hook_widgets_layer_root())[1]
    except Exception:                                             # noqa: BLE001 — a version is optional
        return ''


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


_CLACOTO_HOOK_WIDGETS_LOOK_HEADER = re.compile(r'^[A-Z0-9][A-Z0-9 _./:-]*\s+\[[^\]\n]+\]\s+"')


def _clacoto_hook_widgets_plain_reason(text: str) -> str:
    """The full reason without escape sequences, word for word."""
    from clacoto.widget_.widget_terminal import _widget_terminal_plain
    return _widget_terminal_plain(text)


def _clacoto_hook_widgets_short_line(text: str) -> str:
    """The first line of an approved look, colours kept, at most 100 visible characters."""
    from clacoto.widget_.widget_terminal import _widget_terminal_cut
    return _widget_terminal_cut(str(text or '').split('\n', 1)[0], 100)


def _clacoto_hook_widgets_short_reason(text: str) -> str:
    """The person's one line of a block reason: a look header or a plain first sentence.

    A reason that opens with the three-line look keeps that header with its colours;
    any other reason is flattened to its first sentence, cut at a word to 100 characters.
    """
    from clacoto.widget_.widget_terminal import _widget_terminal_plain
    raw = str(text or '')
    first = _widget_terminal_plain(raw.split('\n', 1)[0])
    if _CLACOTO_HOOK_WIDGETS_LOOK_HEADER.match(first):
        return _clacoto_hook_widgets_short_line(raw)
    plain = ' '.join(_widget_terminal_plain(raw).split())
    end = re.search(r'[.!?](?:\s|$)', plain)
    sentence = (plain[:end.end()] if end else plain).strip()
    if len(sentence) <= 100:
        return sentence
    cut = sentence[:99].rsplit(' ', 1)[0].rstrip(' ,;:—-(')
    return cut + '…'


def _clacoto_hook_widgets_off_text(meta: dict, text: str) -> str:
    """What the person sees when the hook is off, from its events and kinds.

    A hidden `systemMessage` goes out: ''. A `Stop`/`SubagentStop` gate or record blocks
    with a reason and its answer is shortened to the one line. A `UserPromptSubmit` gate
    or record blocks without delivering the context to the agent, so its answer stays as
    it is and the look is shown whole.
    """
    events = meta.get('events') or set()
    kinds = meta.get('kinds') or {}
    if any(event in events and kinds.get(event) in ('gate', 'record')
           for event in ('Stop', 'SubagentStop')):
        return _clacoto_hook_widgets_short_reason(text)
    if 'UserPromptSubmit' in events and kinds.get('UserPromptSubmit') in ('gate', 'record'):
        return text
    return ''


def _clacoto_hook_widgets_record_value(record, key: str):
    """One field of a registry record, whether it is a dict or a HookRecord."""
    return record.get(key, '') if isinstance(record, dict) \
        else getattr(record, key, '')


def _clacoto_hook_widgets_sample_files_for(package: str, hooks: list) -> list:
    """The `.ans` sample files of one package, found through its hooks' `run` modules."""
    root = None
    for hook_package, _name, run in hooks:
        if hook_package != package:
            continue
        root = _clacoto_hook_widgets_package_root(run)
        if root is not None:
            break
    if root is None:
        return []
    out, seen = [], set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(one for one in dirnames if one != '__pycache__')
        if Path(dirpath).name != 'widgets':
            continue
        for filename in sorted(filenames):
            if not filename.endswith('.ans'):
                continue
            path = Path(dirpath) / filename
            if str(path) in seen:
                continue
            seen.add(str(path))
            out.append(path)
    return out


def _clacoto_hook_widgets_agent_registry() -> list:
    """The registered hooks for agent texts, in registry order.

    One dict per `(package, name)` with `run`, the declared `events` in order and the
    first declared `outcomes`; the same naming as `clacoto_hook_widgets_shown`.
    """
    try:
        from clacoto.hook_.hook_record import hook_record_discover    # noqa: PLC0415
    except ImportError:
        return []
    try:
        found = hook_record_discover() or {}
    except Exception:                                             # noqa: BLE001 — a registry break keeps the page empty
        return []
    hooks, by_key = [], {}
    for record in found.get('records') or []:
        package = str(_clacoto_hook_widgets_record_value(record, 'package') or '') \
            .split('.')[0].replace('_', '-')
        name = str(_clacoto_hook_widgets_record_value(record, 'name') or '')
        if not (package and name):
            continue
        hook = by_key.get((package, name))
        if hook is None:
            hook = {'package': package, 'name': name,
                    'run': str(_clacoto_hook_widgets_record_value(record, 'run') or ''),
                    'events': [], 'outcomes': ()}
            by_key[(package, name)] = hook
            hooks.append(hook)
        events = _clacoto_hook_widgets_record_value(record, 'events') or ()
        if isinstance(events, str):
            events = (events,)
        for event in events:
            if str(event) not in hook['events']:
                hook['events'].append(str(event))
        if not hook['outcomes']:
            hook['outcomes'] = tuple(_clacoto_hook_widgets_record_value(record, 'outcomes') or ())
    return hooks


def _clacoto_hook_widgets_agent_real(known) -> dict:
    """The newest recorded entry with `agent` texts per `(package, name, variant)`.

    `at`, `event` and the capped `agent` list ride the newest such entry; only entries
    whose `(package, name)` is in the registry count. A missing store folder gives {}.
    """
    folder = Path(clacoto_hook_widgets_store_dir())
    if not folder.is_dir():
        return {}
    try:
        paths = sorted(folder.glob('*.json'))
    except OSError:
        return {}
    best = {}
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not data.get('module'):
            continue
        package = str(data['module']).split('.')[0].replace('_', '-')
        for entry in _clacoto_hook_widgets_read(path):
            if not entry.get('check') or not entry.get('agent'):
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
            best[key] = {'at': at, 'event': str(entry.get('event') or ''),
                         'agent': [{'field': str(one.get('field') or ''),
                                    'text': str(one.get('text') or '')}
                                   for one in entry['agent'] if isinstance(one, dict)]}
    return best


def _clacoto_hook_widgets_agent_example_field(outcomes) -> str:
    """The agent field of a hook's first declared outcome that is not `no answer`."""
    mapping = {'permissionDecision: deny': 'permissionDecisionReason',
               'decision: block': 'reason', 'additionalContext': 'additionalContext'}
    for outcome in outcomes or ():
        if outcome != 'no answer':
            return mapping.get(str(outcome), '')
    return ''


def _clacoto_hook_widgets_agent_format(run: str, payload) -> str:
    """The agent text of one sample: `<function>_agent(payload)` of the hook's module, else its `_format`, or ''."""
    module, _, func = str(run or '').partition(':')
    if not module or not func:
        return ''
    try:
        found = importlib.import_module(module)
        format_func = getattr(found, func + '_agent', None) or getattr(found, func + '_format', None)
        if format_func is None:
            return ''
        result = format_func(payload)
    except Exception:                                         # noqa: BLE001 — a broken module is no row
        return ''
    return result if isinstance(result, str) else ''


def _clacoto_hook_widgets_agent_examples(hook: dict, paths: list, names_by_package: dict) -> list:
    """The example agent texts of one hook, from its own package's samples; state-sorted."""
    field = _clacoto_hook_widgets_agent_example_field(hook['outcomes'])
    if not field or (field == 'reason' and hook['events'][:1] == ['UserPromptSubmit']):
        return []                 # a refused prompt shows its reason to the person, the agent never sees it
    rows = []
    for path in paths:
        matched = _clacoto_hook_widgets_state(path.stem, names_by_package[hook['package']])
        if not matched or matched[0] != hook['name']:
            continue
        state = matched[1]
        if state in ('silent', 'failure'):
            continue
        json_path = path.with_suffix('.json')
        if not json_path.is_file():
            continue
        try:
            payload = json.loads(json_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        text = _clacoto_hook_widgets_agent_format(hook['run'], payload)
        if not text.strip() or '\x1b' in text:
            continue          # no text, or the person's look, not the agent's
        rows.append({'package': hook['package'], 'name': hook['name'], 'state': state,
                     'about': str(payload.get('about') or ''),
                     'event': hook['events'][0] if hook['events'] else '',
                     'field': field, 'text': text, 'at': 0,
                     'prompt': _clacoto_hook_widgets_prompt_lines(payload.get('prompt'))})
    return sorted(rows, key=lambda row: row['state'])


def _clacoto_hook_widgets_package_root(run: str):
    """The top-level package directory of a `run` module, or None when it cannot be found."""
    module = str(run or '').partition(':')[0]
    if not module:
        return None
    top = module.split('.')[0]
    file = str(getattr(sys.modules.get(module), '__file__', '') or '')
    if not file:
        try:
            file = str(getattr(importlib.util.find_spec(module), 'origin', '') or '')
        except Exception:                                         # noqa: BLE001 — an optional sample folder
            file = ''
    if not file:
        return None
    try:
        path = Path(file).resolve()
    except OSError:
        return None
    for parent in path.parents:
        if parent.name == top:
            return parent
    return None


def _clacoto_hook_widgets_about(path) -> str:
    """The plain words of the sample whose `.ans` is `path`; '' without a readable `.json` or its `about`."""
    try:
        return str(json.loads(path.with_suffix('.json').read_text(encoding='utf-8')).get('about') or '')
    except (AttributeError, OSError, ValueError):
        return ''


def _clacoto_hook_widgets_agent_state(name: str, said: list, samples: dict) -> tuple:
    """`(state, sample path)` whose `prompt` the really sent text follows; `('', None)` when none does.

    Search: state of a recorded run without a variant, which prompt a sent text follows
    """
    from clacoto.widget_ import widget_proof
    best, found = -1, ('', None)
    for (hook, state), path in sorted(samples.items()):
        prompt = _clacoto_hook_widgets_prompt(path) if hook == name else ''
        words = len(re.sub(r'<[a-z][a-z0-9_]*>', '', prompt).strip())  # the most constant words win
        if prompt and words > best and any(
                widget_proof.widget_proof_prompt_matches(prompt.split('\n'), item['text'])[0] for item in said):
            best, found = words, (state, path)
    return found


def _clacoto_hook_widgets_prompt(path) -> str:
    """The `prompt` of the sample whose `.ans` is `path`; '' without a readable one."""
    try:
        return _clacoto_hook_widgets_prompt_lines(
            json.loads(path.with_suffix('.json').read_text(encoding='utf-8')).get('prompt'))
    except (AttributeError, OSError, ValueError):
        return ''


def _clacoto_hook_widgets_prompt_lines(prompt) -> str:
    """The sample's `prompt` lines joined with `\\n`; '' when it is not a list of lines."""
    if not isinstance(prompt, list) or not prompt or not all(isinstance(one, str) for one in prompt):
        return ''
    return '\n'.join(prompt)


def _clacoto_hook_widgets_state(stem: str, names) -> tuple:
    """`(name, state)` of a sample stem by the longest registered prefix, or None."""
    best = None
    for name in names:
        if stem.startswith(name + '_'):
            state = stem[len(name) + 1:]
            if state and (best is None or len(name) > len(best[0])):
                best = (name, state)
    return best or (None, None)


def _clacoto_hook_widgets_list_set(key: str) -> set:
    """The set of `package/name` texts of one `hooks.widgets_*` list; empty when unreadable."""
    try:
        from clacoto_tools.config_.config_setting import config_setting_get
        value = config_setting_get(key)
    except Exception:                                         # noqa: BLE001 — the declared default
        return set()
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple, set)):
        return set()
    return {str(one).strip() for one in value if isinstance(one, str) and str(one).strip()}


def _clacoto_hook_widgets_off_set() -> set:
    """The `hooks.widgets_off` set of `package/name` texts; empty when unreadable."""
    return _clacoto_hook_widgets_list_set('hooks.widgets_off')


def _clacoto_hook_widgets_on_set() -> set:
    """The `hooks.widgets_on` set of `package/name` texts; empty when unreadable."""
    return _clacoto_hook_widgets_list_set('hooks.widgets_on')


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


def _clacoto_hook_widgets_capped(items) -> list:
    """The stored `{'field', 'text'}` items, each text capped at `CLACOTO_HOOK_WIDGETS_TEXT_MAX`."""
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get('text') or '')
        if len(text.encode('utf-8')) > CLACOTO_HOOK_WIDGETS_TEXT_MAX:
            text = text.encode('utf-8')[:CLACOTO_HOOK_WIDGETS_TEXT_MAX].decode(
                'utf-8', errors='ignore') + '\n… (truncated)'
        out.append({'field': str(item.get('field') or ''), 'text': text})
    return out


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
        out.append({**one, 'texts': _clacoto_hook_widgets_capped(one.get('texts')),
                    'agent': _clacoto_hook_widgets_capped(one.get('agent'))})
    return out


def _clacoto_hook_widgets_write(path: str, data: dict) -> None:
    """Write the store file atomically (the shared file helper), private folder and file."""
    from clacoto_tools.file_.file_write_atomic import file_write_atomic
    folder = os.path.dirname(path)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    file_write_atomic(path, json.dumps(data, ensure_ascii=False), mode=0o600)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o600)


def _clacoto_hook_widgets_layer_root() -> Path:
    """The clacoto core root (the checkout or the installed plugin/cache root)."""
    try:
        from clacoto_tools.path import clacoto_path_layer_root
        return Path(clacoto_path_layer_root())
    except Exception:                                             # noqa: BLE001 — no tool root: package parent
        from clacoto_tools.config_.config_root import config_root_layer_up
        return Path(__file__).resolve().parents[config_root_layer_up(__file__)]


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


def _clacoto_hook_widget_happened_take(module: str) -> str:
    """The staged "what happened" line of one module, '' when the hook staged none."""
    try:
        return str(_CLACOTO_HOOK_WIDGETS_HAPPENED.pop(str(module or ''), '') or '')
    except Exception:                                             # noqa: BLE001 — never break the event
        return ''


def _clacoto_hook_widgets_neutral_looks() -> list:
    """One neutral sample of the common widget per role: `package` is empty, it is no hook.

    Every hook of a role may have a look of its own, and then no hook shows what the
    common widget of that role is like; the page takes these rows for its `Default` entry.
    """
    rows = []
    for kind in _CLACOTO_HOOK_WIDGETS_COMMON_EXAMPLES:
        sample = _clacoto_hook_widgets_common_sample(
            'example_hook', {'kinds': {'': kind}, 'does': 'what the hook does'},
            'what happened, one line')
        if sample:
            rows.append({'package': '', 'name': 'example', 'state': 'common', 'text': sample,
                         'on': True, 'off_text': ''})
    return rows


def _clacoto_hook_widgets_common_sample(name: str, meta: dict, happened: str = '') -> str:
    """One sample of the common widget for a hook without approved looks of its own.

    Built from the record with a neutral example line of what happened, so the page
    has a checkbox and `Show` for every registered hook. '' when the kind is unknown.
    """
    kinds = meta.get('kinds') or {}
    kind = next(iter(kinds.values()), '')
    if kind not in _CLACOTO_HOOK_WIDGETS_COMMON_EXAMPLES:
        return ''
    try:
        from clacoto.hook_.hook_widget import hook_widget_common          # noqa: PLC0415
        from clacoto.widget_.widget_terminal import widget_terminal      # noqa: PLC0415
        widget = hook_widget_common(name, kind, str(meta.get('does') or ''),
                                    happened or _CLACOTO_HOOK_WIDGETS_COMMON_EXAMPLES[kind])
        return widget_terminal(widget)
    except Exception:                                                   # noqa: BLE001 — no sample, no row
        return ''


def _clacoto_hook_widgets_title_look(hook: str, row: dict) -> None:
    """Give a look the name in force; `title` is the shown one, `title_start` its own.

    `title_colour` is the colour the name is drawn in, orange by itself. All three are '' for a text that opens with no name: there is nothing to rename in it.
    """
    from clacoto.hook_.hook_title import hook_title, hook_title_colour    # noqa: PLC0415
    from clacoto.widget_.widget_terminal import (                          # noqa: PLC0415
        widget_terminal_retitle, widget_terminal_title)
    start = widget_terminal_title(row['text'])
    chosen = hook_title(hook) if start else ''
    row['title_start'], row['title'] = start, chosen or start
    colour = hook_title_colour(hook) if start else ''
    row['title_colour'] = (colour or 'orange') if start else ''
    row['text'] = widget_terminal_retitle(row['text'], chosen, colour)
    row['off_text'] = widget_terminal_retitle(row['off_text'], chosen, colour)
    _clacoto_hook_widgets_group_look(row)


def _clacoto_hook_widgets_group_look(row: dict) -> None:
    """Paint the tool groups of a look in the colours in force; `groups` lists them for the page's choice."""
    from clacoto.hook_.hook_tool_group import HOOK_TOOL_GROUPS, hook_tool_group_colours    # noqa: PLC0415
    from clacoto.widget_.widget_terminal import widget_terminal_regroup                      # noqa: PLC0415
    words = dict(HOOK_TOOL_GROUPS.values())
    if not any(f'[{word}]' in row['text'] for word in words):
        return
    colours = hook_tool_group_colours()
    row['text'] = widget_terminal_regroup(row['text'], colours)
    row['groups'] = [{'name': word, 'colour': colours[word], 'start': start} for word, start in words.items()]


def _clacoto_hook_widgets_rebadge_look(meta: dict, text: str) -> str:
    """A look's text with the badge in force for its hook's first outcome.

    Hooks with their own badges keep their samples as drawn; the approved
    `.ans` files themselves never change. The badge comes from the hook's
    first event and its first declared outcome that is not `no answer`
    (`no answer` when only that is declared); a record without a declaration
    falls back to its kind the same way the page does.
    """
    if meta.get('badges') or not meta.get('events'):
        return text
    try:
        from clacoto.hook_.hook_event import (  # noqa: PLC0415
            hook_event_badge, hook_event_outcomes, _hook_event_kind_fallback)
        from clacoto.widget_.widget_terminal import widget_terminal_rebadge  # noqa: PLC0415
    except ImportError:                                               # noqa: PLC0415
        return text
    event = sorted(meta['events'])[0]
    declared = [one for one in meta.get('outcomes') or ()
                if one in hook_event_outcomes(event) and one != 'no answer']
    outcome = declared[0] if declared else (
        _hook_event_kind_fallback(event, next(iter(meta.get('kinds', {}).values()), ''))
        or 'no answer')
    try:
        badge = hook_event_badge(event, outcome)
    except Exception:                                       # noqa: BLE001 — a look stays as drawn
        return text
    return widget_terminal_rebadge(text, badge['word'], badge['colour'])

