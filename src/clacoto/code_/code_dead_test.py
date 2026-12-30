"""Checks for `code_dead`: verdicts by layer, blindness to comments, live marks."""
import subprocess
import textwrap
from pathlib import Path

import pytest
from clacoto.clacoto.clacoto_git_test_helpers import _commit, _git, _real_repo

from clacoto.code_.code_dead import (CODE_DEAD_DOC_ONLY, CODE_DEAD_GONE, CODE_DEAD_TESTS_ONLY,
                             _repo_of, code_dead, code_dead_format)


def test_unused_names_get_a_verdict(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def _unused_helper():
            return 1


        def public_unused():
            return 2


        class NeverUsed:
            pass
    ''')

    found = _dead(tmp_path)

    assert [(one['name'], one['kind'], one['verdict']) for one in found] == [
        ('_unused_helper', 'func', CODE_DEAD_GONE),
        ('public_unused', 'func', CODE_DEAD_GONE),
        ('NeverUsed', 'class', CODE_DEAD_GONE)]
    assert found[0]['file'].endswith('mod.py') and found[0]['line'] == 1


def test_search_stays_inside_a_plugin_package(tmp_path):
    """A name used only by a sibling plugin is still dead for this plugin package."""
    plugins = tmp_path / 'plugins'
    alpha = plugins / 'alpha'
    beta = plugins / 'beta'
    _file(plugins, '.git', 'gitdir: test\n')
    _file(alpha, '.clacoto/env.json', '{"vars": []}\n')
    _file(alpha, 'pyproject.toml', '[project]\nname = "alpha"\n')
    _file(alpha, 'src/mod.py', 'def _only_here():\n    return 1\n')
    _file(beta, 'use.py', 'from mod import _only_here\n')

    found = code_dead(str(alpha))

    assert [(one['name'], one['verdict']) for one in found] == [('_only_here', CODE_DEAD_GONE)]


def test_read_in_code_keeps_name_alive(tmp_path):
    _file(tmp_path, 'mod.py', "def _helper():\n    return 1\n")
    # the reader is main: it is excluded from judgment, otherwise it would land in the dead list itself
    _file(tmp_path, 'user.py', "def main():\n    return _helper()\n")

    assert _dead(tmp_path) == []


def test_comment_and_docstring_mentions_stay_dead(tmp_path):
    _file(tmp_path, 'mod.py', "def _helper():\n    return 1\n")
    _file(tmp_path, 'note.py', '''
        # _helper is mentioned here as a reminder
        def main():
            """See _helper for history."""
            return 1
    ''')

    found = _dead(tmp_path)

    assert [(one['name'], one['verdict']) for one in found] == [('_helper', CODE_DEAD_GONE)]


def test_name_met_only_in_tests(tmp_path):
    _file(tmp_path, 'mod.py', "def _legacy():\n    return 1\n")
    _file(tmp_path / 'tests', 'test_a.py', "def test_it():\n    return _legacy()\n")

    found = _dead(tmp_path)

    assert [(one['name'], one['verdict'], one['seen']) for one in found] == \
        [('_legacy', CODE_DEAD_TESTS_ONLY, ['tests'])]


def test_name_met_only_in_docs(tmp_path):
    _file(tmp_path, 'mod.py', "def _deprecated():\n    return 1\n")
    _file(tmp_path, 'readme.md', 'Function _deprecated is gone from the flow.\n')

    found = _dead(tmp_path)

    assert [(one['name'], one['verdict'], one['seen']) for one in found] == \
        [('_deprecated', CODE_DEAD_DOC_ONLY, ['docs'])]


def test_frame_marks_and_prefixes_are_never_judged(tmp_path):
    _file(tmp_path, 'srv.py', '''
        @router.get('/x')
        def endpoint():
            return 1


        @pytest.fixture
        def session():
            return 1


        def main():
            return 1


        def test_helper():
            return 1


        def __internal__():
            return 1
    ''')

    assert _dead(tmp_path) == []


def test_name_defined_twice_is_not_judged(tmp_path):
    _file(tmp_path, 'a.py', "def _dup():\n    return 1\n")
    _file(tmp_path, 'b.py', "def _dup():\n    return 2\n")

    assert _dead(tmp_path) == []


def test_methods_are_left_alone(tmp_path):
    _file(tmp_path, 'box.py', "class Box:\n    def _never_used(self):\n        return 1\n")
    _file(tmp_path, 'user.py', "def main():\n    return Box()\n")

    assert _dead(tmp_path) == []


def test_private_only_narrows_to_underscore(tmp_path):
    _file(tmp_path, 'mod.py', '''
        def public_unused():
            return 1


        def _private_unused():
            return 2
    ''')

    assert [one['name'] for one in _dead(tmp_path)] == ['public_unused', '_private_unused']
    assert [one['name'] for one in _dead(tmp_path, private_only=True)] == ['_private_unused']


def test_shared_layer_invisible_when_judging_defs(tmp_path):
    _file(tmp_path, 'pkg/mod.py', "def _hidden():\n    return 1\n")
    _file(tmp_path, 'clacoto/lib.py', "x = _hidden()\n")

    assert [(one['name'], one['verdict']) for one in _dead(tmp_path)] == [
        ('_hidden', CODE_DEAD_GONE)]


def test_shared_layer_seen_when_judging_keys(tmp_path):
    _file(tmp_path, 'pkg/mod.py', "def build():\n    return {'key_qa': 1}\n")
    _file(tmp_path, 'clacoto/lib.py', "y = payload['key_qa']\n")

    assert _dead(tmp_path, keys=True) == []
    # without the keys mode the key itself is not judged at all: only definitions are judged.
    assert [one['name'] for one in _dead(tmp_path)] == ['build']


def test_key_set_but_never_read(tmp_path):
    _file(tmp_path, 'mod.py', "D = {'only_set_key': 1}\n")

    found = _dead(tmp_path, keys=True)

    assert [(one['name'], one['kind'], one['verdict']) for one in found] == \
        [('only_set_key', 'key', CODE_DEAD_GONE)]


def test_search_grows_to_repository_with_dotgit_file(tmp_path):
    repo = tmp_path / 'repo'
    _file(repo, '.git', 'gitdir: ../here\n')
    _file(repo / 'pkg', 'mod.py', "def _far_away():\n    return 1\n")
    _file(repo, 'other.py', "from pkg.m import _far_away\n")

    assert code_dead(root=str(repo / 'pkg')) == []


def test_format_sums_up_candidates():
    assert code_dead_format([]) == 'No dead names were found.'

    report = code_dead_format([{'name': '_gone', 'kind': 'func', 'file': '/x/mod.py',
                                'line': 9, 'verdict': CODE_DEAD_GONE, 'seen': []}],
                              root='/x')

    assert 'Candidates: 1.' in report
    assert '9' in report and '_gone' in report
    assert '⚠ These are candidates' in report


def test_repo_of_answers_nested_pyproject_worktree_and_plugins(tmp_path):
    """Real git: nested pyproject never wins; worktree and both plugin markers own their folders."""
    repo = _real_repo(tmp_path, 'repo')
    _file(repo, '.clacoto/env.json', '{"vars": []}\n')
    _file(repo, 'backend/pyproject.toml', '[project]\nname = "backend"\n')
    _commit(repo)

    assert _repo_of(repo / 'backend') == repo.resolve()
    worktree = tmp_path / 'worktree'
    _git(repo, 'worktree', 'add', '-q', '--detach', str(worktree))
    assert _repo_of(worktree / 'backend') == worktree.resolve()

    plugins = _real_repo(tmp_path, 'plugins')
    alpha = plugins / 'alpha'
    _file(alpha, '.clacoto/env.json', '{"vars": []}\n')
    _file(alpha, 'pyproject.toml', '[project]\nname = "alpha"\n')
    beta = plugins / 'beta'
    _file(beta, '.claude-plugin/plugin.json', '{"name": "beta", "version": "0.1.0"}\n')
    _file(beta, 'pyproject.toml', '[project]\nname = "beta"\n')
    _commit(plugins)

    assert _repo_of(alpha / 'src') == alpha.resolve()
    assert _repo_of(beta / 'src') == beta.resolve()








# ── implementation details ──

def _dead(root, **kw):
    return code_dead(root=str(root), search=str(root), **kw)


def _file(root, name: str, code: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(code).lstrip(), encoding='utf-8')
