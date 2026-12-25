"""Tests of the recipe store: root parsing, fields, the trusted-outcome write, the lock and reading.

Root parsing is checked on live git repositories in temporary directories: an ordinary checkout,
a linked worktree (agent worktrees see the same root), a submodule checkout (the root is the
superproject) and a directory outside git. Storage: a save writes a TRUSTED outcome record (2+ Do
steps) through `outcome_store` into `.clacoto/memory/<intent>.json` — the pattern only, the legacy
view rides as machine-local evidence; a duplicate task intent is rejected, a single step is rejected,
an unresolvable Do is lint-stopped, no `.clacoto/` project is a refusal. Reading presents the legacy
view sourced from the store plus the migrate-read of the old `.recipe/`; the `TOOL_RECIPE_DIR`
override reads that legacy folder directly.
"""
import json
import subprocess
from pathlib import Path

import pytest

import clacoto.tool_.recipe.tool_recipe_store as store
from clacoto.tool_.outcome.outcome import outcome_intent_id
from clacoto.tool_.recipe.tool_recipe_store import (
    TOOL_RECIPE_DIR_ENV,
    TOOL_RECIPE_FOLDER,
    tool_recipe_area,
    tool_recipe_check,
    tool_recipe_store_dir,
    tool_recipe_store_load,
    tool_recipe_root,
    tool_recipe_store_save,
    tool_recipe_split_fn,
)


@pytest.fixture(autouse=True)
def isolated_store(tmp_path, monkeypatch):
    """An isolated project root with `.clacoto/` (the outcome store's home); the caches clean.

    The tests do not write into live projects: the cwd is a temporary directory that is a clacoto
    project (`.clacoto/` present), so the store resolves to it and the trusted record lands there.
    """
    monkeypatch.setattr(store, '_ROOT_CACHE', None)
    monkeypatch.setattr(store, '_VIEW_MODMAP_CACHE', {})
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)
    (tmp_path / '.clacoto').mkdir()
    monkeypatch.chdir(tmp_path)


def test_split_fn_parses_where_and_name():
    """A step reference parses into a path and a name; a broken reference — None."""
    assert tool_recipe_split_fn('web_/web_shot.py:web_shot_capture') == \
        ('web_/web_shot.py', 'web_shot_capture')
    assert tool_recipe_split_fn('tool_find.py:tool_find') == ('tool_find.py', 'tool_find')
    assert tool_recipe_split_fn('no colon') is None
    assert tool_recipe_split_fn('file.py:1start') is None  # the name starts with a digit


def test_area_is_first_step_namespace():
    """The area is the first step's namespace directory; a root file — the file name without the extension."""
    assert tool_recipe_area([{'text': 'a', 'fn': 'web_/web_shot.py:fn'}]) == 'web_'
    assert tool_recipe_area([{'text': 'a', 'fn': 'deep/nested/x_/a.py:fn'}]) == 'deep'
    assert tool_recipe_area([{'text': 'a', 'fn': 'tool_find.py:tool_find'}]) == 'tool_find'
    assert tool_recipe_area([]) == ''       # no steps — no area (save will substitute its own)
    assert tool_recipe_area([{'text': 'a', 'fn': 'broken-link'}]) == ''  # fn does not parse


def test_check_accepts_good_and_lists_problems():
    """A fit recipe — an empty list of violations; broken fields — a reason for each."""
    assert tool_recipe_check(_recipe('recipe-1')) == []

    problems = tool_recipe_check({'id': 'bad id!', 'task': '', 'phrases': 'not a list',
                                  'steps': [{'text': 'step', 'fn': 'no-colon'}],
                                  'added': 'today'})
    assert len(problems) >= 4  # id, task, phrases, step, added — every violation named
    assert tool_recipe_check('not an object')  # not a recipe — exactly one problem


def test_check_requires_why_category_and_text():
    """`why` is one of four categories, `why_text` a non-empty text; without them the recipe is unfit."""
    base = {key: value for key, value in _recipe('recipe-1').items() if key != 'added'}
    for why in ('context_choice', 'hidden_step', 'order', 'split'):
        assert tool_recipe_check({**base, 'why': why, 'why_text': 'useful for something'}) == []
    assert tool_recipe_check({**base, 'why': 'because', 'why_text': 'text'})
    assert tool_recipe_check({key: value for key, value in base.items()
                              if key != 'why_text'})  # no why_text — unfit
    assert tool_recipe_check({**base, 'why': 'hidden_step', 'why_text': '   '})


# ── writing the trusted outcome record ──

def test_save_writes_trusted_outcome_record(tmp_path):
    """A save lands a trusted outcome record in `.clacoto/memory/<intent>.json` — the pattern only."""
    recipe = _recipe('recipe-1')
    path = tool_recipe_store_save(recipe)
    intent = outcome_intent_id(recipe['task'])
    assert path == tmp_path / '.clacoto' / 'memory' / f'{intent}.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    assert data['kind'] == 'tool'
    assert len(data['do']) == 2                       # a recipe is a chain of 2+ tools
    assert data['do'][0].startswith('cct ')
    assert recipe['task'] in data['queries']
    assert data['outcome']                            # the English Outcome phrase
    # the pattern only — none of the legacy machine shape rides into the trusted record
    for legacy in ('id', 'task', 'steps', 'why', 'why_text', 'added', 'phrases'):
        assert legacy not in data


def test_save_journals_a_recipe_saved_event(tmp_path, monkeypatch):
    """A save writes one `recipe.saved` journal event with the task, why and step count — the
    day's fact the report reads, dated by the event itself."""
    journal = tmp_path / 'events.jsonl'
    monkeypatch.setenv('CLACOTO_JOURNAL_FILE', str(journal))
    recipe = _recipe('recipe-1')
    tool_recipe_store_save(recipe)
    rows = [json.loads(line) for line in journal.read_text(encoding='utf-8').splitlines()]
    saved = [one for one in rows if one['kind'] == 'recipe.saved']
    assert len(saved) == 1
    assert saved[0]['payload']['task'] == recipe['task']
    assert saved[0]['payload']['why'] == 'hidden_step'
    assert saved[0]['payload']['steps'] == 2
    assert saved[0]['cwd'] == str(tmp_path)


def test_save_rides_legacy_view_as_local_evidence(tmp_path):
    """The legacy view (exact fn refs, id, reason) rides as machine-local evidence, gitignored."""
    recipe = _recipe('recipe-1')
    tool_recipe_store_save(recipe)
    intent = outcome_intent_id(recipe['task'])
    local = tmp_path / '.clacoto' / 'memory' / 'local'
    state = json.loads((local / f'{intent}.json').read_text(encoding='utf-8'))
    assert state['source'] == 'recipe'
    assert state['recipe']['id'] == 'recipe-1'
    assert state['recipe']['steps'][0]['fn'] == recipe['steps'][0]['fn']
    assert (local / '.gitignore').read_text(encoding='utf-8') == '*\n'  # the local half ignores itself


def test_save_in_git_repo_trusted_record_committable(tmp_path, monkeypatch):
    """In a git project the trusted record is committable knowledge; the local half stays out of git."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    (repo / '.clacoto').mkdir()
    monkeypatch.chdir(repo)
    store._ROOT_CACHE = None

    recipe = _recipe('recipe-1')
    path = tool_recipe_store_save(recipe)
    assert path == repo / '.clacoto' / 'memory' / f'{outcome_intent_id(recipe["task"])}.json'
    status = _git(repo, 'status', '--porcelain', '-uall')
    assert '.clacoto/memory/local/' not in status     # the machine-local half ignores itself
    assert path.name in status                        # the trusted pattern is untracked, committable


def test_save_rejects_duplicate_intent(tmp_path):
    """A task already trusted — a `ValueError` naming the intent; the record does not change."""
    recipe = _recipe('dup')
    path = tool_recipe_store_save(recipe)
    before = path.read_text(encoding='utf-8')
    with pytest.raises(ValueError) as exc:
        tool_recipe_store_save({**recipe, 'id': 'dup-2'})  # same task — same intent
    assert outcome_intent_id(recipe['task']) in str(exc.value)
    assert path.read_text(encoding='utf-8') == before


def test_save_rejects_single_step():
    """A recipe is a chain of 2+ tools: one step is not an outcome record — a `ValueError`."""
    recipe = _recipe('one')
    recipe['steps'] = recipe['steps'][:1]
    with pytest.raises(ValueError) as exc:
        tool_recipe_store_save(recipe)
    assert '2+' in str(exc.value)


def test_save_rejects_unresolvable_do():
    """A Do module the catalog does not know is a lint STOP — the write is refused."""
    recipe = _recipe('dead')
    recipe['steps'] = [{'text': 'a', 'fn': 'gone_/gone_mod.py:gone_fn'},
                       {'text': 'b', 'fn': 'gone_/gone_other.py:gone_other'}]
    with pytest.raises(ValueError) as exc:
        tool_recipe_store_save(recipe)
    assert 'unfit' in str(exc.value)


def test_save_rejects_unfit_recipe():
    """An unfit recipe does not reach the disk: a `ValueError` with the list of violations."""
    with pytest.raises(ValueError):
        tool_recipe_store_save({'id': 'bad id!', 'task': '', 'steps': []})


def test_save_without_clacoto_project_is_refused(tmp_path, monkeypatch):
    """No `.clacoto/` at the root — the outcome memory is per project, the save is refused."""
    plain = tmp_path / 'plain'
    plain.mkdir()
    monkeypatch.chdir(plain)
    store._ROOT_CACHE = None
    with pytest.raises(ValueError) as exc:
        tool_recipe_store_save(_recipe('recipe-1'))
    assert '.clacoto' in str(exc.value)


# ── reading ──

def test_load_presents_legacy_view_from_store(tmp_path):
    """A saved recipe reads back as the legacy view: id, task, exact fn refs, reason, `_root`/`_area`."""
    recipe = _recipe('recipe-1')
    tool_recipe_store_save(recipe)
    loaded = tool_recipe_store_load()
    assert len(loaded) == 1
    view = loaded[0]
    assert view['id'] == 'recipe-1'
    assert view['task'] == recipe['task']
    assert [s['fn'] for s in view['steps']] == [s['fn'] for s in recipe['steps']]
    assert view['why'] == recipe['why']
    assert view['_area'] == 'web_'
    assert view['_root'] == str(tmp_path)
    assert view['outcome']['kind'] == 'tool'          # the trusted pattern rides along


def test_load_migrate_reads_old_recipe_folder(tmp_path):
    """The old `.recipe/` is migrate-read into the view — read, never rewritten."""
    old = _recipe('old-recipe')
    folder = tmp_path / TOOL_RECIPE_FOLDER
    folder.mkdir()
    (folder / 'web_.jsonl').write_text(json.dumps(old, ensure_ascii=False) + '\n', encoding='utf-8')
    loaded = tool_recipe_store_load()
    assert [r['id'] for r in loaded] == ['old-recipe']
    assert loaded[0]['_area'] == 'web_'
    # the old file is untouched (migrate-read, no rewrite)
    assert json.loads((folder / 'web_.jsonl').read_text(encoding='utf-8'))['id'] == 'old-recipe'
    assert not (tmp_path / '.clacoto' / 'memory').exists()  # nothing written into the store


def test_load_trusted_supersedes_migrate_of_same_task(tmp_path):
    """One intent — one recipe: a trusted record supersedes the migrate-read of the same task."""
    recipe = _recipe('recipe-1')
    folder = tmp_path / TOOL_RECIPE_FOLDER
    folder.mkdir()
    (folder / 'web_.jsonl').write_text(json.dumps(recipe, ensure_ascii=False) + '\n', encoding='utf-8')
    tool_recipe_store_save(recipe)                    # the same task now trusted
    loaded = tool_recipe_store_load()
    assert len(loaded) == 1
    assert loaded[0]['outcome']['kind'] == 'tool'     # the trusted record wins


def test_load_missing_store_is_empty():
    """No saved recipe — an empty list: this is a project's ordinary state."""
    assert tool_recipe_store_load() == []


def test_load_override_reads_legacy_folder(tmp_path, monkeypatch, capsys):
    """`TOOL_RECIPE_DIR` reads that legacy folder directly: a broken line and an unfit recipe skipped."""
    folder = tmp_path / 'override'
    folder.mkdir()
    monkeypatch.setenv(TOOL_RECIPE_DIR_ENV, str(folder))
    (folder / 'web_.jsonl').write_text(
        json.dumps(_recipe('whole'), ensure_ascii=False) + '\n' +
        '{broken line\n' +
        json.dumps({**_recipe('unfit'), 'why': 'because'}, ensure_ascii=False) + '\n',
        encoding='utf-8')
    loaded = tool_recipe_store_load()
    assert [recipe['id'] for recipe in loaded] == ['whole']
    assert loaded[0]['_area'] == 'web_'
    err = capsys.readouterr().err
    assert 'web_.jsonl:2' in err and 'because' in err


# ── parsing the project root ──

def test_root_plain_repo_and_nested_dir(tmp_path, monkeypatch):
    """In a git repository the root is its toplevel; from a nested directory — the same root."""
    repo = tmp_path / 'repo'
    (repo / 'a' / 'b').mkdir(parents=True)
    _git(repo, 'init', '-q')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)

    monkeypatch.chdir(repo)
    assert tool_recipe_root() == repo
    monkeypatch.chdir(repo / 'a' / 'b')
    monkeypatch.setattr(store, '_ROOT_CACHE', None)
    assert tool_recipe_root() == repo


def test_root_shared_with_linked_worktree(tmp_path, monkeypatch):
    """A linked worktree (the agent `<repo>/.claude/worktrees/…`) sees the main checkout's root."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    _git(repo, 'commit', '-q', '--allow-empty', '-m', 'start')
    worktree = tmp_path / 'wt'
    _git(repo, 'worktree', 'add', '-q', str(worktree), 'HEAD')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)
    monkeypatch.chdir(worktree)

    assert tool_recipe_root() == repo  # not the worktree's toplevel — one recipe folder for all sessions


def test_root_inside_submodule_is_superproject(tmp_path, monkeypatch):
    """A submodule checkout: the root is the superproject, not the submodule (`clacoto` in a project)."""
    sub_src = tmp_path / 'sub-src'
    sub_src.mkdir()
    _git(sub_src, 'init', '-q')
    _git(sub_src, 'commit', '-q', '--allow-empty', '-m', 'start')
    super_ = tmp_path / 'super'
    super_.mkdir()
    _git(super_, 'init', '-q')
    _git(super_, 'commit', '-q', '--allow-empty', '-m', 'start')
    _git(super_, 'submodule', 'add', '-q', str(sub_src), 'sub')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)
    monkeypatch.chdir(super_ / 'sub')

    assert tool_recipe_root() == super_


def test_root_worktree_of_submodule_is_superproject(tmp_path, monkeypatch):
    """A submodule worktree — the same shared recipes: the root is still the superproject."""
    sub_src = tmp_path / 'sub-src'
    sub_src.mkdir()
    _git(sub_src, 'init', '-q')
    _git(sub_src, 'commit', '-q', '--allow-empty', '-m', 'start')
    super_ = tmp_path / 'super'
    super_.mkdir()
    _git(super_, 'init', '-q')
    _git(super_, 'commit', '-q', '--allow-empty', '-m', 'start')
    _git(super_, 'submodule', 'add', '-q', str(sub_src), 'sub')
    worktree = tmp_path / 'wt-of-sub'
    _git(super_ / 'sub', 'worktree', 'add', '-q', str(worktree), 'HEAD')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)
    monkeypatch.chdir(worktree)

    assert tool_recipe_root() == super_


def test_root_outside_git_is_cwd(tmp_path, monkeypatch):
    """Outside git the root is the current directory: recipes live without a repository too."""
    plain = tmp_path / 'plain'
    plain.mkdir()
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)
    monkeypatch.chdir(plain)
    assert tool_recipe_root() == plain


def test_root_resolved_once_and_cached(tmp_path, monkeypatch):
    """Parsing is once per process: a cwd change mid-run does not change the root."""
    repo_a = tmp_path / 'a'
    repo_b = tmp_path / 'b'
    for repo in (repo_a, repo_b):
        repo.mkdir()
        _git(repo, 'init', '-q')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)

    monkeypatch.chdir(repo_a)
    assert tool_recipe_root() == repo_a
    monkeypatch.chdir(repo_b)
    assert tool_recipe_root() == repo_a  # the process cache
    monkeypatch.setattr(store, '_ROOT_CACHE', None)
    assert tool_recipe_root() == repo_b  # a new process would parse anew


def test_dir_env_override_skips_git(tmp_path, monkeypatch):
    """`TOOL_RECIPE_DIR` is the absolute path of the folder itself: neither git nor `.recipe` is parsed."""
    monkeypatch.setenv(TOOL_RECIPE_DIR_ENV, str(tmp_path / 'recetas'))
    assert tool_recipe_store_dir() == tmp_path / 'recetas'


def test_dir_without_env_is_folder_under_root(tmp_path, monkeypatch):
    """Without the override the folder is `<project root>/.recipe/`."""
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q')
    monkeypatch.delenv(TOOL_RECIPE_DIR_ENV, raising=False)
    monkeypatch.chdir(repo)
    assert tool_recipe_store_dir() == repo / TOOL_RECIPE_FOLDER


def _recipe(recipe_id: str, fn: str = 'web_/web_shot.py:web_shot_capture') -> dict:
    """A fit recipe with two real layer steps — the common constructor of the write tests."""
    return {'id': recipe_id, 'task': 'take a page screenshot and send it to the bot', 'phrases': [],
            'steps': [{'text': 'capture the page', 'fn': fn},
                      {'text': 'send to the bot', 'fn': 'telegram_/telegram_ask.py:telegram_ask_send'}],
            'why': 'hidden_step', 'why_text': 'hidden step', 'added': '2026-12-07'}


# ── implementation details ──

def _git(cwd: Path, *args: str) -> str:
    """One git command with neutral settings; a misfire — the test fails with stderr."""
    done = subprocess.run(['git', '-c', 'user.email=test@test', '-c', 'user.name=test',
                           '-c', 'commit.gpgsign=false', '-c', 'init.defaultBranch=main',
                           '-c', 'protocol.file.allow=always', *args],
                          cwd=str(cwd), capture_output=True, text=True)
    assert done.returncode == 0, f'git {" ".join(args)}: {done.stderr}'
    return done.stdout.strip()