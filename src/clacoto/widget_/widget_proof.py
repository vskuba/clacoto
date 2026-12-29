"""Proof of the approved hook widget samples declared by their file names.

Search: widget proof, hook widget sample proof, approved look byte for byte, silent sample proof
Documentation: widget

A sample is `<hook id>_<state>.json` beside its expected draw `<hook id>_<state>.ans`.
The `about` key of the `.json` says in plain words when the message appears: the dashboard shows it
as the name of the example.
The silent sample is `<hook id>_silent.json` with an empty `.ans`; its widget has no parts.
A speaking sample may carry `prompt`: the constant text the hook gives the agent as a list of lines
whose run-time places stand as `<snake_case>` gaps. The proof checks it with
`widget_proof_prompt_matches` against the agent text the hook builds for that very sample — the
`<function>_format` of the widget's module, drawn colour-free; a hook whose module offers no such
format is left unchecked, and a blessing run never writes or changes `prompt`.
`widget_proof(folder, widgets)` returns the list of problems, empty when every sample is proven.
"""

import json
import os
import re
from pathlib import Path
import sys

WIDGET_PROOF_BLESS_ENV = 'CLACOTO_HOOK_WIDGETS_BLESS'
# One run-time place of a `prompt` line: `<snake_case>` stands for any text of at least one
# character, over any number of lines; every other character of a prompt is literal.
WIDGET_PROOF_GAP = re.compile(r'<[a-z][a-z0-9_]*>')


def widget_proof_prompt_matches(prompt, text) -> tuple:
    """Whether the `prompt` lines skeleton `text`; on a mismatch, the first line not found.

    Search: prompt matches agent text, snake_case gap skeleton, constant lines of a note

    The prompt lines are joined with `\\n` and read against the text anchored at both ends:
    the literal parts must appear word for word and in order, and each `<snake_case>` gap
    stands for any text of at least one character, over any number of lines. The scan is
    linear — one backtrack pointer, no regular expression over the whole text — so a long
    note never runs away. A text that itself holds a word like `<query>` still matches:
    a gap swallows it, and a literal one compares as it stands.

    Args:
        prompt: the list of the prompt lines.
        text: the agent text to check against the prompt.

    Returns:
        tuple: `(True, '')` when the prompt skeletons the whole text; `(False, line)`
        otherwise — `line` is the first prompt line whose words cannot be placed in the
        text in order, and '' when every line was found but the text runs past the end
        of the prompt (a missing gap for the computed tail).
    """
    lines = [str(one) for one in (prompt or [])]
    if _widget_proof_prompt_scan(_widget_proof_prompt_tokens('\n'.join(lines)), text, True):
        return True, ''
    for index in range(len(lines)):
        tokens = _widget_proof_prompt_tokens('\n'.join(lines[:index + 1]))
        if not _widget_proof_prompt_scan(tokens, text, False):
            return False, lines[index]
    return False, ''


def widget_proof(folder, widgets) -> list:
    """Return every problem of the samples in `folder`, empty when they are proven.

    Search: prove hook widget samples, check sample names and golden files

    A sample that declares `prompt` is checked against the agent text the hook builds for
    that same payload — the `<function>_agent` or `<function>_format` of the widget's own module, colour-free;
    a sample without `prompt` or without a reachable format is left as it was always proven.
    A blessing run (`CLACOTO_HOOK_WIDGETS_BLESS=1`) rewrites only the `.ans` files.
    A hook of these packages must not carry the shown name of another registered hook, of any
    package: by the name the person tells which hook spoke.

    Args:
        folder: the folder with the `<hook id>_<state>.json` and `.ans` sample files.
        widgets: a map of hook id to the hook's widget function.

    Returns:
        list: the problems found, empty when every rule is met.
    """
    root = Path(folder)
    if not root.is_dir():
        return [f'{root}: sample folder is missing']
    problems = _widget_proof_same_names(
        {str(getattr(one, '__module__', '')).split('.')[0].replace('_', '-') for one in widgets.values()})
    rows = {}
    for path in sorted(one for one in root.iterdir() if one.is_file()):
        if path.suffix not in ('.json', '.ans'):
            problems.append(f'{path.name}: file is not a widget sample')
            continue
        stem = path.stem
        hook = _widget_proof_hook(stem, widgets)
        if hook is None:
            problems.append(f'{path.name}: file belongs to no hook of the map')
            continue
        state = stem[len(hook) + 1:]
        rows.setdefault((hook, state), {})[path.suffix[1:]] = path
    for hook in widgets:
        mine = [(state, paths) for (owner, state), paths in rows.items() if owner == hook]
        speaking = [state for state, _ in mine if state != 'silent']
        silent = [state for state, _ in mine if state == 'silent']
        if not speaking:
            problems.append(f'{hook}: hook has no speaking sample')
        if len(silent) != 1:
            problems.append(f'{hook}: hook has {len(silent)} silent samples, expected 1')
    for (hook, state), paths in sorted(rows.items()):
        json_path = paths.get('json')
        ans_path = paths.get('ans')
        if json_path is None:
            problems.append(f'{hook}/{state}: .ans has no .json')
        if ans_path is None:
            problems.append(f'{hook}/{state}: .json has no .ans')
        if json_path is None:
            continue
        try:
            payload = json.loads(json_path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as bad:
            problems.append(f'{hook}/{state}: sample input is not JSON: {bad}')
            continue
        if state not in ('silent', 'failure') and not (isinstance(payload, dict) and payload.get('about')):
            problems.append(f'{hook}/{state}: sample has no `about`, the plain words for this example')
        prompt = payload.get('prompt') if isinstance(payload, dict) else None
        if prompt is not None:
            problems.extend(_widget_proof_prompt(hook, state, widgets[hook], payload, prompt))
        try:
            widget = widgets[hook](payload)
        except Exception as bad:                              # noqa: BLE001 — reported as a problem
            problems.append(f'{hook}/{state}: widget failed: {type(bad).__name__}: {bad}')
            continue
        got_state = str(getattr(widget, 'state', ''))
        if got_state != state:
            problems.append(f'{hook}/{state}: widget state is {got_state!r}, expected {state!r}')
        if state == 'silent' and getattr(widget, 'parts', ()):
            problems.append(f'{hook}/{state}: silent sample has parts')
        if ans_path is None:
            continue
        color = payload.get('color') if isinstance(payload, dict) and 'color' in payload else False
        try:
            from clacoto.widget_.widget_terminal import widget_terminal
            drawn = widget_terminal(widget, color=color)
        except Exception as bad:                              # noqa: BLE001 — reported as a problem
            problems.append(f'{hook}/{state}: draw failed: {type(bad).__name__}: {bad}')
            continue
        if os.environ.get(WIDGET_PROOF_BLESS_ENV) == '1':
            ans_path.write_text(drawn, encoding='utf-8')
            expected = drawn
        else:
            try:
                expected = ans_path.read_text(encoding='utf-8')
            except OSError as bad:
                problems.append(f'{hook}/{state}: cannot read .ans: {bad}')
                continue
        if drawn != expected:
            problems.append(f'{hook}/{state}: drawn text differs from {ans_path.name}')
    return problems


def _widget_proof_hook(stem: str, widgets) -> str:
    """The hook id that starts `stem`, longest first; None when no hook of the map owns it."""
    matches = [hook for hook in widgets if stem.startswith(f'{hook}_')]
    return max(matches, key=len) if matches else None


def _widget_proof_prompt(hook: str, state: str, widget_func, payload, prompt) -> list:
    """The prompt problems of one sample: its `prompt` against the agent text of the same payload.

    The agent text is the `<function>_agent` of the widget's own module, else its `<function>_format`
    (`<name>_widget` swapped), drawn colour-free; a module without either builds no sample text,
    and the prompt is left unchecked — the same absence the page reads as an unknown prompt.
    """
    if not isinstance(prompt, list) or not all(isinstance(one, str) for one in prompt) or not prompt:
        return [f'{hook}/{state}: sample `prompt` is not a list of lines']
    agent = _widget_proof_format_text(widget_func, payload)
    if agent is None:
        return []
    if not agent.strip():
        return [f'{hook}/{state}: sample has a `prompt`, but the hook says nothing to the agent here']
    matched, bad = widget_proof_prompt_matches(prompt, agent)
    if matched:
        return []
    if bad:
        return [f'{hook}/{state}: sample `prompt` does not match the agent text: line {bad!r}']
    return [f'{hook}/{state}: sample `prompt` ends before the agent text runs out']


def _widget_proof_format_text(widget_func, payload):
    """The agent text the widget's module builds for `payload`; None when the module has none.

    The hook's own `<name>_agent` (when the agent reads other words than the person) or `<name>_format`
    of the same module as its `<name>_widget`, the text drawn
    plain; a broken format or a non-text answer is no text to check against.
    """
    name = str(getattr(widget_func, '__name__', '') or '')
    module = sys.modules.get(getattr(widget_func, '__module__', '') or '')
    if not name.endswith('_widget') or module is None:
        return None
    stem = name[:-len('_widget')]
    format_func = getattr(module, stem + '_agent', None) or getattr(module, stem + '_format', None)
    if not callable(format_func):
        return None
    try:
        out = format_func(payload)
    except Exception:                                             # noqa: BLE001 — unchecked, like a silent row
        return None
    if not isinstance(out, str):
        return None
    from clacoto.widget_.widget_terminal import _widget_terminal_plain
    return _widget_terminal_plain(out)


def _widget_proof_prompt_tokens(pattern: str) -> list:
    """The joined prompt pattern as `(kind, value)` tokens: `lit`, `one`, `star`.

    Each gap becomes `one` + `star`: the gap must consume at least one character, the
    star takes the rest of the free span. Empty literal runs vanish.
    """
    tokens, pos = [], 0
    for gap in WIDGET_PROOF_GAP.finditer(pattern):
        if gap.start() > pos:
            tokens.append(('lit', pattern[pos:gap.start()]))
        tokens.append(('one', ''))
        tokens.append(('star', ''))
        pos = gap.end()
    if pos < len(pattern):
        tokens.append(('lit', pattern[pos:]))
    return tokens


def _widget_proof_prompt_scan(tokens, text: str, whole: bool) -> bool:
    """Whether the prompt tokens run off the head of `text`; `whole` — to its last character.

    The classic one-star-pointer glob scan: literals compare in place, `one` takes any single
    character, `star` takes what is left of the text until the following token misses, then the
    star grows by one character and the tail retries. A star that closes the token run is the
    free tail: it takes everything left. Linear in the text, whatever the prompt.
    """
    index, token, star_at, star_from = 0, 0, -1, 0
    size = len(text)
    while True:
        if token == len(tokens):
            if not whole or index == size or star_at == token - 1 >= 0:
                return True
            # Every token is placed but the text goes on: the last words met too early, the star takes more.
            kind, value = '', ''
        else:
            kind, value = tokens[token]
        if kind == 'lit' and text.startswith(value, index):
            index += len(value)
            token += 1
            continue
        if kind == 'one' and index < size:
            index += 1
            token += 1
            continue
        if kind == 'star':
            star_at, star_from = token, index
            token += 1
            continue
        if star_at < 0 or star_from >= size:
            return False
        star_from += 1
        index, token = star_from, star_at + 1


def _widget_proof_same_names(packages: set) -> list:
    """One problem per shown name which a hook of `packages` shares with another registered hook."""
    from clacoto.clacoto.clacoto_hook_widgets import clacoto_hook_widgets_looks
    owners = {}
    for look in clacoto_hook_widgets_looks():
        first = re.sub(r'\x1b\[[0-9;]*m', '', str(look.get('text') or '')).lstrip().split('\n', 1)[0]
        name = re.split(r'\s{2,}|\s*\[', first, maxsplit=1)[0].strip()
        if name and look.get('package'):
            owners.setdefault(name, set()).add((str(look['package']), str(look['name'])))
    return [f'the name {name} is shown by several hooks: ' + ', '.join('/'.join(one) for one in sorted(hooks))
            for name, hooks in sorted(owners.items())
            if len(hooks) > 1 and any(package in packages for package, _ in hooks)]
