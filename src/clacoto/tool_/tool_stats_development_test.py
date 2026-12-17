"""Tests for the Development section: the public-tool-file classifier, added/improved from a real
(temporary) git history, the bulk and rename-only exclusions, the per-HEAD cache and the KPI mirror."""
import os
import subprocess
import time

from clacoto.tool_ import tool_stats_development as dev
from clacoto.tool_.tool_stats import tool_stats_kpi_value, tool_stats_model

# Noon of the current local day, not the raw clock: the events sit up to a day before NOW, so a
# real `time.time()` just after midnight pushes them onto the previous day and the day bucket
# vanishes (a daily flake). A stable noon keeps the day buckets predictable whatever the run hour.
NOW = time.mktime(time.localtime()[:3] + (12, 0, 0, 0, 0, -1))
_GIT_ID = ['-c', 'user.name=test', '-c', 'user.email=test@example.com']
# Commits are dated to the tests' fixed NOW: under xdist the module is imported at collection time
# but the test runs later, so a real-time commit would fall outside the window's `--until` cutoff.
_DATE_ENV = {**os.environ, 'GIT_AUTHOR_DATE': f'@{int(NOW)}', 'GIT_COMMITTER_DATE': f'@{int(NOW)}'}


def test_tool_file_classifier():
    """A public tool file lives under a namespace package; tests, private and core modules do not."""
    assert dev._development_tool_file('src/clacoto/tool_/tool_stats.py')
    assert dev._development_tool_file('web_/web_shot.py')
    assert dev._development_tool_file('logs_/logs_.py')
    assert not dev._development_tool_file('src/clacoto/tool_/tool_stats_test.py')
    assert not dev._development_tool_file('src/clacoto/tests_/tests_isolation.py')
    assert not dev._development_tool_file('src/clacoto/tool_/_private.py')
    assert not dev._development_tool_file('src/clacoto/clacoto/clacoto_journal.py')
    assert not dev._development_tool_file('conftest.py')
    assert not dev._development_tool_file('docs_/guide.md')


def test_added_and_improved_from_git(tmp_path):
    """A new tool file is ADDED; a later commit touching it IMPROVES it; counts and console lines."""
    repo = _repo(tmp_path)
    _commit(repo, 'add tool a', {'src/clacoto/tool_/tool_a.py': 'def tool_a():\n    pass\n'})
    _commit(repo, 'improve tool a', {'src/clacoto/tool_/tool_a.py': 'def tool_a():\n    return 1\n'})
    _commit(repo, 'add web b', {'src/clacoto/web_/web_b.py': 'def web_b():\n    pass\n'})
    data, items = {}, {}
    dev.tool_stats_development_collect([repo], NOW - 86400, NOW + 60, data, items)
    bucket = data[sorted(data)[-1]]['layer']
    assert bucket['dev_added'] == 2 and bucket['dev_commits'] == 3
    assert len(items['added']) == 2 and len(items['improved']) == 1
    improved_key = 'layer|src/clacoto/tool_/tool_a.py'
    assert items['improved'][improved_key]['parts'][0]['t'] == '~ src/clacoto/tool_/tool_a.py'
    # the improved file was touched by one commit in this history → its badge count is 1
    assert bucket['improved'][improved_key][0] == 1


def test_bulk_commit_excluded(tmp_path):
    """A commit touching more than ten files is a bulk change — none of its tools count."""
    repo = _repo(tmp_path)
    files = {f'src/clacoto/tool_/tool_{i}.py': f'def tool_{i}():\n    pass\n' for i in range(12)}
    _commit(repo, 'bulk add', files)
    data, items = {}, {}
    dev.tool_stats_development_collect([repo], NOW - 86400, NOW + 60, data, items)
    assert data == {} and items.get('added', {}) == {}


def test_rename_only_excluded_but_rename_edit_counts(tmp_path):
    """A pure move (R100) is not development; a rename that also edits the file is an improvement."""
    repo = _repo(tmp_path)
    body = 'def tool_a():\n' + ''.join(f'    x{i} = {i}\n' for i in range(20)) + '    return x0\n'
    _commit(repo, 'add tool', {'src/clacoto/tool_/tool_a.py': body})
    _git(repo, 'mv', 'src/clacoto/tool_/tool_a.py', 'src/clacoto/tool_/tool_renamed.py')
    _commit_staged(repo, 'pure rename')
    data, items = {}, {}
    dev.tool_stats_development_collect([repo], NOW - 86400, NOW + 60, data, items)
    bucket = data[sorted(data)[-1]]['layer']
    assert bucket['dev_added'] == 1            # only the original add; the pure move adds nothing
    assert bucket.get('improved', {}) == {}    # a 100% rename is not an improvement
    # rename AND edit one line in one commit → git sees R0xx → an improvement of the destination
    edited = body.replace('    x0 = 0\n', '    x0 = 99\n')
    (repo / 'src/clacoto/tool_/tool_renamed.py').write_text(edited, encoding='utf-8')
    _git(repo, 'mv', 'src/clacoto/tool_/tool_renamed.py', 'src/clacoto/tool_/tool_final.py')
    _git(repo, 'add', '-A')
    _commit_staged(repo, 'rename and edit')
    data2, items2 = {}, {}
    dev.tool_stats_development_collect([repo], NOW - 86400, NOW + 60, data2, items2)
    bucket2 = data2[sorted(data2)[-1]]['layer']
    assert 'layer|src/clacoto/tool_/tool_final.py' in bucket2.get('improved', {})


def test_cache_per_head(tmp_path, monkeypatch):
    """The git answer is cached per HEAD: a second call does not re-run git; a new commit does."""
    repo = _repo(tmp_path)
    _commit(repo, 'add tool', {'src/clacoto/tool_/tool_a.py': 'def tool_a():\n    pass\n'})
    calls = []
    import clacoto.git_.git_command as gc
    original = gc.git_command_ask

    def counting_ask(root, *args, **kw):
        calls.append(args)
        return original(root, *args, **kw)

    monkeypatch.setattr(gc, 'git_command_ask', counting_ask)
    dev._development_log_cache.clear()
    log_calls = lambda: sum(1 for c in calls if c and c[0] == 'log')
    dev.tool_stats_development_collect([repo], NOW - 86400, NOW + 60, {}, {})
    assert log_calls() == 1                    # rev-parse HEAD + one log
    dev.tool_stats_development_collect([repo], NOW - 86400, NOW + 60, {}, {})
    assert log_calls() == 1                    # same HEAD → the log answer is reused
    _commit(repo, 'another', {'src/clacoto/tool_/tool_b.py': 'def tool_b():\n    pass\n'})
    dev.tool_stats_development_collect([repo], NOW - 86400, NOW + 60, {}, {})
    assert log_calls() == 2                    # a new HEAD invalidates the cache


def test_development_kpi_mirror(tmp_path, monkeypatch):
    """The Development KPIs mirror the page: added count, distinct improved files, commit count."""
    repo = _repo(tmp_path)
    _commit(repo, 'add a', {'src/clacoto/tool_/tool_a.py': 'def tool_a():\n    pass\n'})
    _commit(repo, 'improve a', {'src/clacoto/tool_/tool_a.py': 'def tool_a():\n    return 1\n'})
    _commit(repo, 'add b', {'src/clacoto/web_/web_b.py': 'def web_b():\n    pass\n'})
    monkeypatch.setattr('clacoto.tool_.tool_stats.tool_stats_development_roots',
                        lambda root='': [repo])
    import json
    for name in ('u.jsonl', 'r.jsonl', 'm.jsonl', 'j.jsonl'):
        (tmp_path / name).write_text('', encoding='utf-8')
    model = tool_stats_model(days=30, root=str(repo), now=NOW, catalog=[],
                             usage_path=str(tmp_path / 'u.jsonl'),
                             recipes_path=str(tmp_path / 'r.jsonl'),
                             missing_path=str(tmp_path / 'm.jsonl'),
                             journal_path=str(tmp_path / 'j.jsonl'),
                             tokens_cache_path=str(tmp_path / 't.json'))
    dv = next(s for s in model['sections'] if s['id'] == 'development')
    kpis = {w['id']: w for w in dv['widgets'] if w['type'] == 'kpi'}
    val = lambda kid: tool_stats_kpi_value(model, 'development', kpis[kid], model['days'])
    assert val('dev_added') == 2 and val('dev_improved') == 1 and val('dev_commits') == 3
    ov = next(s for s in model['sections'] if s['id'] == 'overview')
    ovw = next(w for w in ov['widgets'] if w.get('id') == 'dev_added')
    assert tool_stats_kpi_value(model, 'overview', ovw, model['days']) == 2


# ── implementation details ──────────────────────────────────────────────────
def _git(repo, *args):
    return subprocess.run(['git', *_GIT_ID, *args], cwd=str(repo), capture_output=True,
                          text=True, check=True).stdout


def _commit_staged(repo, message):
    """Commit whatever is staged, dated to the fixed NOW so it lands inside the test window."""
    subprocess.run(['git', *_GIT_ID, 'commit', '-q', '-m', message], cwd=str(repo),
                   env=_DATE_ENV, capture_output=True, text=True, check=True)


def _repo(tmp_path):
    repo = tmp_path / 'layer'
    repo.mkdir()
    _git(repo, 'init', '-q')
    return repo


def _commit(repo, message, files):
    """Write the given {path: content} files and commit them as one commit."""
    for path, content in files.items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding='utf-8')
        _git(repo, 'add', path)
    _commit_staged(repo, message)