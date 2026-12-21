"""`cct`: the pip console entry — the root is found before anything is dispatched.

What the entry owns beyond the dispatch to `project_tools`: the project goes first on
`sys.path`, and the root comes from the layer's resolver. `PYTHONPATH=<checkout>/src cct
usage` run from someone else's project must count that project's history — the resolver
may not hand back the borrowed checkout, or the report shrinks to the folder the checkout
merely sits in.
"""
import json
import sys
import time

from clacoto.cct import cct_main


def test_cct_usage_counts_the_consumer_not_the_borrowed_checkout(tmp_path, monkeypatch, capsys):
    """A pip-layout project, the code borrowed from a checkout that stands elsewhere."""
    from clacoto.project import project as place
    checkout = tmp_path / 'elsewhere' / 'checkout'
    fake = checkout / 'src' / 'clacoto' / 'project' / 'project.py'
    fake.parent.mkdir(parents=True)
    fake.write_text('', encoding='utf-8')
    proj = tmp_path / 'shop-api'
    (proj / '.clacoto').mkdir(parents=True)
    (proj / '.env').write_text('CLACOTO_NAME=shop-api\n', encoding='utf-8')
    journal = tmp_path / 'usage.jsonl'
    now = time.time()
    rows = [{'t': now - 60, 'kind': 'find', 'project': 'shop-api', 'query': 'db check', 'hits': ['db_.db_query']},
            {'t': now - 59, 'kind': 'run', 'project': 'shop-api', 'name': 'db_.db_query', 'rc': 0, 'sec': 0.2,
             'cwd': str(proj)},
            {'t': now - 58, 'kind': 'run', 'project': 'shop-api', 'name': 'logs_.logs_', 'rc': 0, 'sec': 0.1,
             'cwd': str(proj)}]
    journal.write_text('\n'.join(json.dumps(one) for one in rows) + '\n', encoding='utf-8')
    saved_path = list(sys.path)
    monkeypatch.setattr(place, '__file__', str(fake))            # the layer's place: a checkout aside
    monkeypatch.setattr(place, 'CLACOTO_MODULES_DIR', checkout)
    monkeypatch.setenv('TOOL_USAGE_FILE', str(journal))          # the machine journal: the tmp one
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))           # the reports read no real caches
    monkeypatch.setenv('XDG_CACHE_HOME', str(tmp_path / 'home' / '.cache'))
    monkeypatch.delenv('CLACOTO_PROJECT_ROOT', raising=False)
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    monkeypatch.chdir(proj)                                       # the console runs inside the project
    try:
        code = cct_main(['usage', '--days', '14'])
    finally:
        sys.path[:] = saved_path                                  # the entry prepends: the suite must not leak
    out = capsys.readouterr().out
    assert code == 0
    assert 'Search: 1 queries' in out and 'Runs: 2' in out       # the project's whole history, not zero
