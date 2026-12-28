"""Proof of the approved hook widget samples declared by their file names.

Search: widget proof, hook widget sample proof, approved look byte for byte, silent sample proof
Documentation: widget

A sample is `<hook id>_<state>.json` beside its expected draw `<hook id>_<state>.ans`.
The `about` key of the `.json` says in plain words when the message appears: the dashboard shows it
as the name of the example.
The silent sample is `<hook id>_silent.json` with an empty `.ans`; its widget has no parts.
`widget_proof(folder, widgets)` returns the list of problems, empty when every sample is proven.
"""

import json
import os
from pathlib import Path

WIDGET_PROOF_BLESS_ENV = 'CLACOTO_HOOK_WIDGETS_BLESS'


def widget_proof(folder, widgets) -> list:
    """Return every problem of the samples in `folder`, empty when they are proven.

    Search: prove hook widget samples, check sample names and golden files

    Args:
        folder: the folder with the `<hook id>_<state>.json` and `.ans` sample files.
        widgets: a map of hook id to the hook's widget function.

    Returns:
        list: the problems found, empty when every rule is met.
    """
    root = Path(folder)
    problems = []
    if not root.is_dir():
        return [f'{root}: sample folder is missing']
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
