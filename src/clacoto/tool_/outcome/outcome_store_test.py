"""Tests for the per-project outcome store: the main-root resolution (a worktree writes the main
checkout), the no-op without .clacoto/, trusted/local read-write atomicity, the parallel-writer
lock, the watermark, the self-ignoring local dir and the migrate-read of old recipes."""
import json
import os
import subprocess
import threading

import pytest

from clacoto.tool_.outcome import outcome_base
from clacoto.tool_.outcome import outcome_store as S
from clacoto.tool_.outcome.outcome import OutcomeRecord, outcome_intent_id

_GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME='vskuba', GIT_AUTHOR_EMAIL='vskuba@users.noreply.github.com',
                GIT_COMMITTER_NAME='vskuba', GIT_COMMITTER_EMAIL='vskuba@users.noreply.github.com')


@pytest.fixture
def repo(tmp_path):
    """A temp git project with a `.clacoto/` and one commit (so worktrees resolve)."""
    main = tmp_path / 'main'
    (main / '.clacoto').mkdir(parents=True)
    (main / 'README.md').write_text('# demo\n', encoding='utf-8')
    _git(main, 'init', '-q')
    _git(main, 'add', '.')
    _git(main, 'commit', '-qm', 'init')
    return main


def test_root_resolves_worktree_to_main(repo, tmp_path):
    """A linked worktree's store root is the MAIN checkout — every worktree writes one store."""
    work = tmp_path / 'work'
    _git(repo, 'worktree', 'add', '-q', str(work))
    assert S.outcome_store_root(work) == repo
    assert S.outcome_store_root(repo) == repo
    dirs = S.outcome_store_dirs(work)
    assert dirs is not None and dirs[0] == repo
    assert dirs[1] == repo / '.clacoto' / 'memory'


def test_dirs_noop_without_clacoto(tmp_path):
    """No `.clacoto/` at the root — None (the design's no-op)."""
    bare = tmp_path / 'bare'
    bare.mkdir()
    assert S.outcome_store_dirs(bare) is None


def test_trusted_save_load_drop(repo):
    """A trusted record is the pattern only, sorted keys; load reads it; drop removes it."""
    intent = outcome_intent_id('resend callback')
    record = OutcomeRecord(outcome='Resend a callback', kind='tool', do=['cct demo_.demo_tool run'],
                           queries=['resend callback'])
    assert S.outcome_store_trusted_save(repo, intent, record)
    path = repo / '.clacoto' / 'memory' / f'{intent}.json'
    data = json.loads(path.read_text(encoding='utf-8'))
    assert set(data) == {'outcome', 'kind', 'do', 'look', 'avoid', 'guard', 'queries'}
    assert path.read_text(encoding='utf-8') == json.dumps(data, ensure_ascii=False, sort_keys=True, indent=1) + '\n'
    assert S.outcome_store_trusted_one(repo, intent)['outcome'] == 'Resend a callback'
    assert intent in S.outcome_store_trusted_load(repo)
    assert S.outcome_store_trusted_drop(repo, intent)
    assert S.outcome_store_trusted_one(repo, intent) is None
    assert not S.outcome_store_trusted_drop(repo, intent)     # already gone — False


def test_local_save_load_list(repo):
    """Local states carry machine fields; the list skips the watermark; a broken file is skipped."""
    intent = outcome_intent_id('a task')
    state = {'intent': intent, 'query': 'a task', 'repeats': 1, 'record': {'kind': 'shell'}}
    assert S.outcome_store_local_save(repo, intent, state)
    assert S.outcome_store_local_load(repo, intent)['repeats'] == 1
    S.outcome_store_watermark_save(repo, {'s1': 123.0})
    listed = S.outcome_store_local_list(repo)
    assert intent in listed and S.OUTCOME_STORE_WATERMARK not in listed
    (repo / '.clacoto' / 'memory' / 'local' / 'broken.json').write_text('{not json', encoding='utf-8')
    assert 'broken' not in S.outcome_store_local_list(repo)
    assert S.outcome_store_local_load(repo, 'absent') is None


def test_folder_and_trusted_path_name_the_same_files(repo):
    """The owner names the folder and the record file — the same places the hand-built paths used."""
    intent = outcome_intent_id('resend callback')
    assert S.outcome_store_folder(repo) == repo / '.clacoto' / 'memory'
    assert S.outcome_store_trusted_path(repo, intent) == repo / '.clacoto' / 'memory' / f'{intent}.json'


def test_local_drop_removes_the_state_under_the_lock(repo):
    """A local drop removes exactly the draft state (lock sidecar stays); a second drop is False."""
    intent = outcome_intent_id('a task')
    S.outcome_store_local_save(repo, intent, {'intent': intent, 'repeats': 1})
    assert S.outcome_store_local_drop(repo, intent) is True
    assert S.outcome_store_local_load(repo, intent) is None
    assert (repo / '.clacoto' / 'memory' / 'local' / f'{intent}.lock').is_file()  # the lock sidecar stays
    assert S.outcome_store_local_drop(repo, intent) is False     # already gone
    assert S.outcome_store_local_drop(repo, 'never-saved') is False


def test_trusted_any_is_a_cheap_folder_check(repo, tmp_path):
    """Any-trusted answers from the folder listing only: no store, no folder, no json — False."""
    bare = tmp_path / 'bare'
    bare.mkdir()
    assert S.outcome_store_trusted_any(bare) is False            # no .clacoto/ at all
    assert S.outcome_store_trusted_any(repo) is False            # .clacoto/, but no memory folder yet
    (repo / '.clacoto' / 'memory').mkdir()
    assert S.outcome_store_trusted_any(repo) is False            # a folder with no record file
    intent = outcome_intent_id('resend callback')
    assert S.outcome_store_trusted_save(repo, intent, OutcomeRecord(
        outcome='Resend a callback', kind='tool', do=['cct demo_.demo_tool run'],
        queries=['resend callback']))
    assert S.outcome_store_trusted_any(repo) is True
    assert S.outcome_store_trusted_drop(repo, intent)
    assert S.outcome_store_trusted_any(repo) is False


def test_lock_serializes_parallel_writers(repo):
    """Many threads increment one counter under the intent lock — no update is lost."""
    intent = outcome_intent_id('shared counter')
    S.outcome_store_local_save(repo, intent, {'n': 0})

    def bump():
        for _ in range(20):
            with S.outcome_store_lock(repo, intent):
                state = S.outcome_store_local_load(repo, intent)
                state['n'] += 1
                S.outcome_store_local_save(repo, intent, state)

    threads = [threading.Thread(target=bump) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert S.outcome_store_local_load(repo, intent)['n'] == 120


def test_watermark_round_trip(repo):
    """The per-session cursors survive a save/load round trip."""
    assert S.outcome_store_watermark_load(repo) == {}
    S.outcome_store_watermark_save(repo, {'s1': 10.0, 's2': 20.0})
    assert S.outcome_store_watermark_load(repo) == {'s1': 10.0, 's2': 20.0}


def test_local_write_leaves_the_repo_clean(repo):
    """A draft and a watermark write in a git repo leave `git status --porcelain` empty."""
    intent = outcome_intent_id('a task')
    with S.outcome_store_lock(repo, intent):
        S.outcome_store_local_save(repo, intent, {'intent': intent, 'repeats': 1})
    S.outcome_store_watermark_save(repo, {'s1': 1.0})
    assert _porcelain(repo) == ''
    assert not (repo / '.gitignore').exists()          # the project's tracked file was never touched


def test_local_dir_ignores_itself_once(repo):
    """The first local write puts one `*` ignore inside the dir; a later write rewrites nothing."""
    with S.outcome_store_lock(repo, outcome_intent_id('x')):
        pass
    file = repo / '.clacoto' / 'memory' / 'local' / '.gitignore'
    assert file.read_text(encoding='utf-8') == S.OUTCOME_STORE_LOCAL_IGNORE + '\n'
    stamp = file.stat().st_mtime_ns
    assert S.outcome_store_local_ignore(repo) is False     # the ignore is already in place
    assert file.stat().st_mtime_ns == stamp


def test_migrate_reads_old_recipes(repo):
    """An old `.recipe/*.jsonl` recipe reads as an outcome record — no rewrite of the recipe."""
    recipe_dir = repo / '.recipe'
    recipe_dir.mkdir()
    recipe = {'id': 'resend-callback', 'task': 'resend a callback', 'phrases': ['resend callback'],
              'steps': [{'text': 'resend it', 'fn': 'provider_/provider_callback.py:resend'}],
              'why': 'order', 'why_text': 'the resend must follow the lookup'}
    (recipe_dir / 'r.jsonl').write_text(json.dumps(recipe) + '\n', encoding='utf-8')
    migrated = S.outcome_store_migrate(repo)
    intent = outcome_intent_id('resend a callback')
    assert intent in migrated
    assert migrated[intent]['kind'] == 'tool'
    assert migrated[intent]['do'] == ['cct provider_.provider_callback resend']
    assert (recipe_dir / 'r.jsonl').is_file()              # the recipe itself is untouched
    assert S.outcome_store_trusted_load(repo) == {}        # migrate-read writes no trusted record


def test_trusted_load_re_reads_when_a_record_file_changes(repo):
    """The cached trusted load answers while the file stamps hold, and re-reads after a save."""
    import clacoto.tool_.outcome.outcome_base as base_module

    base_module._TRUSTED_LOAD_CACHE.clear()
    assert S.outcome_store_trusted_load(repo) == {}
    intent = outcome_intent_id('send the widget')
    S.outcome_store_trusted_save(repo, intent, OutcomeRecord.from_dict(
        {'outcome': 'Send the widget', 'kind': 'tool',
         'do': ['cct acme_.acme_widget "<query>"'], 'look': [], 'avoid': '', 'guard': '',
         'queries': ['send the widget']}))
    loaded = S.outcome_store_trusted_load(repo)
    assert intent in loaded
    assert S.outcome_store_trusted_load(repo) is loaded      # the same cached dict, no re-read
    S.outcome_store_trusted_drop(repo, intent)
    assert S.outcome_store_trusted_load(repo) == {}          # the drop moved a stamp: fresh read


def test_catalog_modules_never_answer_for_another_list():
    """A freed list may leave its address to the next one: each inventory gets its own modules."""
    for number in range(50):
        records = [{'kind': 'module', 'where': f'ns_/ns_{number}.py', 'name': f'ns_{number}'}]
        modules = outcome_base._outcome_catalog_modules([{'base': '/fake', 'records': records}])
        assert any(f'ns_{number}' in one for one in modules), (number, modules)


def _git(repo, *args):
    subprocess.run(['git', '-C', str(repo), *args], check=True, env=_GIT_ENV,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _porcelain(repo) -> str:
    """The repo's porcelain status — empty means the store's writes left no git trace."""
    done = subprocess.run(['git', '-C', str(repo), 'status', '--porcelain'], check=True,
                          env=_GIT_ENV, capture_output=True, text=True)
    return done.stdout.strip()
