"""Recipe liveness tests: a dead step is marked, not hidden.

The fixtures are temporary search roots. Checked: a live step (`dead: False`),
a renamed function (`dead: True`), a vanished file (`dead: True`), a chain from different
roots (a step is alive when the file is found under any of them), the dead-reference list
and the soft measure for a file that does not parse (liveness by the file's existence).
"""
import textwrap
from pathlib import Path

import pytest

import clacoto.tool_.recipe.tool_recipe_live as live


@pytest.fixture
def tree(tmp_path):
    """A root with `web_/web_shot.py` and two functions; a recipe for them."""
    _write(tmp_path / 'web_/web_shot.py', '''
        def web_shot_capture(src, out):
            """Take a page screenshot."""

        def web_shot_crop(path):
            """Crop the frame."""
        ''')
    return tmp_path


def test_alive_step_is_not_dead(tree):
    """The existing step function — `dead: False`; the original recipe is not mutated."""
    recipe = {'id': 'recipe', 'task': 'task', 'phrases': [], 'steps': [
        {'text': 'take', 'fn': 'web_/web_shot.py:web_shot_capture'}]}
    annotated = live.tool_recipe_live(recipe, roots=[tree])
    assert annotated['steps'][0]['dead'] is False
    assert recipe['steps'][0] == {'text': 'take', 'fn': 'web_/web_shot.py:web_shot_capture'}


def test_renamed_function_is_dead(tree):
    """The function was renamed: the step is marked dead, the recipe stays in the output."""
    _write(tree / 'web_/web_shot.py', '''
        def web_shot_capture(src, out):
            """Take a page screenshot."""

        def crop_frame(path):  # was web_shot_crop
            """Crop the frame."""
        ''')
    live._LIVE_FILE_NAMES.clear()  # the per-process file-names cache — cleared between fixture edits
    annotated = live.tool_recipe_live(
        _recipe('web_/web_shot.py:web_shot_capture', 'web_/web_shot.py:web_shot_crop'),
        roots=[tree])
    assert [step['dead'] for step in annotated['steps']] == [False, True]
    assert [step['fn'] for step in annotated['steps'] if step['dead']] == \
        ['web_/web_shot.py:web_shot_crop']


def test_missing_file_is_dead(tree):
    """The step file vanished — the step is dead for sure, no catalog needed."""
    annotated = live.tool_recipe_live(_recipe('no_/gone.py:gone_fn'), roots=[tree])
    assert annotated['steps'][0]['dead'] is True
    assert [step['fn'] for step in annotated['steps'] if step['dead']] == ['no_/gone.py:gone_fn']


def test_step_alive_under_any_root(tmp_path):
    """A chain from different roots: a step is alive when the file was found under at least one root."""
    project, shared = tmp_path / 'proj', tmp_path / 'shared'
    _write(project / 'web_/web_shot.py', 'def web_shot_capture(src, out): pass\n')
    _write(shared / 'telegram_/telegram_ask.py', 'def telegram_ask_send(client, text): pass\n')
    steps = _recipe('web_/web_shot.py:web_shot_capture',
                    'telegram_/telegram_ask.py:telegram_ask_send')

    annotated = live.tool_recipe_live(steps, roots=[project, shared])
    assert [step['dead'] for step in annotated['steps']] == [False, False]

    partial = live.tool_recipe_live(steps, roots=[project])  # without the shared layer the second step is dead
    assert [step['dead'] for step in partial['steps']] == [False, True]


def test_unparseable_file_counts_as_alive(tree):
    """The step file does not parse (syntax error) — liveness by the file's existence."""
    _write(tree / 'web_/web_shot.py', 'def web_shot_capture(src, out)  # no colon — SyntaxError\n')
    live._LIVE_FILE_NAMES.clear()  # the file-names cache — cleared after the fixture edit
    annotated = live.tool_recipe_live(
        _recipe('web_/web_shot.py:web_shot_capture', 'no_/gone.py:fn'), roots=[tree])
    assert [step['dead'] for step in annotated['steps']] == [False, True]  # the broken file is alive, the vanished one is dead
    live._LIVE_FILE_NAMES.clear()


def test_roots_default_to_search_roots(monkeypatch, tmp_path):
    """Without `roots` — the same auto-roots and shared layer as `tool_find` without `--root`."""
    import clacoto.tool_.tool_find_roots as roots_module   # the roots law lives in its leaf
    monkeypatch.delenv('TOOL_FIND_ROOTS', raising=False)
    monkeypatch.chdir(tmp_path)  # outside git: no auto-roots, the liveness measures the shared layer
    _write(tmp_path / 'web_/web_shot.py', 'def web_shot_capture(src, out): pass\n')
    monkeypatch.setattr(roots_module, 'TOOL_CATALOG_ROOT', tmp_path)

    steps = _recipe('web_/web_shot.py:web_shot_capture', 'no_/gone.py:fn')
    annotated = live.tool_recipe_live(steps)
    assert [step['dead'] for step in annotated['steps']] == [False, True]


def _recipe(*refs: str) -> dict:
    """A recipe with steps from the list of `path.py:fn` references."""
    return {'id': 'recipe', 'task': 'task', 'phrases': [],
            'steps': [{'text': 'step', 'fn': ref} for ref in refs]}


# ── implementation details ──

def _write(path: Path, text: str) -> None:
    """Write a file, creating the parents; the triple-quoted indents are removed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip('\n'), encoding='utf-8')
