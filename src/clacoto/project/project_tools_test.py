"""`project_tools_test`: name resolution, search delegation, the journal, scaffold, the layout move.

The project is a stand-in: a temporary root with `.clacoto/` and a `clacoto` symlink to this
repository — that checks both the dispatcher's mechanics and that a deployed `cct` really runs.
Part of the suite runs on the inherited layout (`src/` + `bin/project_ai`): it must work without
being moved, and `migrate` must move it whole, entry point included. The entry point name is the
same in every project, so the project name for the journal does not come from it either: by
default — from the root's name, over it — `CLACOTO_NAME`. The shared layer takes no part in the
ranking in a single check: here it is name resolution, delegation and files.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from clacoto.project.project import CLACOTO_ARTIFACT_DIRS, CLACOTO_DIR, CLACOTO_ENTRY, \
    CLACOTO_TOOLS_NAME, CLACOTO_SUBMODULE_HOME, CLACOTO_TOOLS_DIR, PROJECT_LEGACY_ENTRY, \
    clacoto_tool_dirs, project_layout_legacy_notice
from clacoto.project.project_tools import (PROJECT_TOOLS_NAME_ENV, PROJECT_TOOLS_NS,
                                    PROJECT_TOOLS_SERVICES_FILE,
                                    project_tools_declaration, project_tools_find_class,
                                    project_tools_local_find, project_tools_index,
                                    project_tools_init, project_tools_init_namespace,
                                    project_tools_journal_labels, project_tools_list_text,
                                    project_tools_main,
                                    project_tools_migrate, project_tools_migrate_plan,
                                    project_tools_project, project_tools_resolve,
                                    project_tools_run, project_tools_usage)

REPO = Path(__file__).resolve().parents[3]
TEMPLATE_ENTRY = (REPO / 'src' / 'clacoto' / 'project' / 'template' / 'bin.sh.tmpl').read_text(encoding='utf-8')

NOTICE = ('⚠ stale layout: src/ and bin/project_ai → .clacoto/tools/ — '
          'cct project.project_tools migrate --layout --from-src')


def test_project_name_is_the_root_dir_by_default(tmp_path):
    root = _project(tmp_path)
    assert project_tools_project(root) == 'acme'
    assert project_tools_project(Path(str(root) + '/..')) == tmp_path.name


def test_project_name_env_wins(tmp_path, monkeypatch):
    root = _project(tmp_path)
    monkeypatch.setenv(PROJECT_TOOLS_NAME_ENV, 'sferum')
    assert project_tools_project(root) == 'sferum'


def test_project_name_legacy_env_still_wins(tmp_path, monkeypatch):
    """A `.env` with the previous `PROJECT_AI_NAME` label after the layer updated — still a name."""
    root = _project(tmp_path)
    monkeypatch.setenv('PROJECT_AI_NAME', 'sferum')
    assert project_tools_project(root) == 'sferum'


def test_project_name_env_file_fallback(tmp_path):
    """An editable or pip install resolves the config base to the layer itself and never reads the
    project's `.env` — the plain parse keeps the label the same: `.env.local` wins over `.env`,
    the folder name is last."""
    root = _project(tmp_path)
    (root / '.env').write_text('# the name\nCLACOTO_NAME=shop-api\nOTHER=1\n', encoding='utf-8')
    assert project_tools_project(root) == 'shop-api'
    assert project_tools_journal_labels('shop-api', root) == {'shop-api', 'acme'}
    (root / '.env.local').write_text('export CLACOTO_NAME=shop-api-live\n', encoding='utf-8')
    assert project_tools_project(root) == 'shop-api-live'
    assert project_tools_journal_labels('shop-api-live', root) == {'shop-api-live', 'shop-api', 'acme'}


def test_resolve_short_full_and_dash(tmp_path):
    root = _project(tmp_path)
    assert project_tools_resolve('hello_world', root)['module'] == 'hello_.hello_world'
    assert project_tools_resolve('hello-world', root)['module'] == 'hello_.hello_world'
    # the layer's full name — by its own file in clacoto, no import
    assert project_tools_resolve('clacoto_tools.text_.text_cyrillic', root)['known']


def test_resolve_legacy_layout_without_migrate(tmp_path):
    """An inherited `src/` resolves until the move happened: compatibility is not a favour."""
    root = _legacy(tmp_path)
    assert project_tools_resolve('hello_world', root)['module'] == 'hello_.hello_world'
    assert [Path(r).name for r in clacoto_tool_dirs(root)] == ['src']


def test_resolve_unknown_suggests(tmp_path):
    root = _project(tmp_path)
    got = project_tools_resolve('hello_worldz', root)
    assert not got['module'] and 'hello_world' in got['suggest']
    # a typo in a layer name is suggested by the full name
    assert any(s.endswith('text_cyrillic') for s in project_tools_resolve('text.text_cyrilic', root)['suggest'])


def test_resolve_layer_short_name(tmp_path):
    """The layer's short names resolve: a project need not know the layer's namespace."""
    root = _project(tmp_path)
    assert project_tools_resolve('circleci_watch', root)['module'] == 'clacoto_tools.circleci_.circleci_watch'
    assert project_tools_resolve('text-cyrillic', root)['module'] == 'clacoto_tools.text_.text_cyrillic'


def test_resolve_project_wins_over_layer_same_name(tmp_path):
    """A project's own name beats the layer's namesake: the root is the entry point's meaning."""
    root = _project(tmp_path)
    _write(root / CLACOTO_DIR / 'shop_' / 'circleci_watch.py', '''
        """Watch one's own circleci — a project tool named like the layer's."""
    ''')
    assert project_tools_resolve('circleci_watch', root)['module'] == 'shop_.circleci_watch'


def test_resolve_layer_short_name_without_submodule(tmp_path):
    """A project without the `clacoto` symlink: short names are looked for in the layer, where the module lives."""
    root = tmp_path / 'bare'
    (root / CLACOTO_DIR).mkdir(parents=True)
    assert project_tools_resolve('circleci_watch', root)['module'] == 'clacoto_tools.circleci_.circleci_watch'


def test_resolve_layer_typo_suggests_short_name(tmp_path):
    """A typo in a layer's short name is suggested by the layer's short name too."""
    root = _project(tmp_path)
    assert 'circleci_watch' in project_tools_resolve('circleci_watc', root)['suggest']


def test_index_accepts_tools_dir_itself(tmp_path):
    """The inventory is built from both the root and the tools directory itself — nothing to block the walk with."""
    root = _project(tmp_path)
    from_root = {r['module'] for r in project_tools_index(root)}
    from_dir = {r['module'] for r in project_tools_index(root / CLACOTO_DIR)}
    assert from_root == from_dir == {'hello_.hello_world'}


def test_declaration_found_from_tools_dir_root(tmp_path):
    """A ROOT computed from the tool's `__file__` points inside `.clacoto/tools/` after the move —
    the declaration is found from such a root too."""
    root = _project(tmp_path)
    decl = root / CLACOTO_DIR / CLACOTO_TOOLS_DIR / PROJECT_TOOLS_NS / 'clacoto_services.py'
    _write(decl, 'X = 1\n')
    found = project_tools_declaration(root / CLACOTO_DIR / CLACOTO_TOOLS_DIR,
                                      PROJECT_TOOLS_SERVICES_FILE)
    assert found == decl


def test_index_skips_artifact_dirs(tmp_path):
    """Artifact subfolders (`report/`) are not tools: they belong in no inventory and no hits."""
    root = _project(tmp_path)
    _write(root / CLACOTO_DIR / CLACOTO_ARTIFACT_DIRS[0] / 'notes.py', '''
        """Notes for runs — a report file, not a tool."""
    ''')
    assert {r['module'] for r in project_tools_index(root)} == {'hello_.hello_world'}
    assert project_tools_local_find('notes for runs', root=root) == []
    assert 'notes' not in project_tools_list_text(root)


def test_resolve_from_records_touches_no_files(tmp_path):
    """With an inventory the resolver works off records: short, hyphen, `_` suffix, hints — all without the disk."""
    records = project_tools_index(_project(tmp_path) / CLACOTO_DIR)
    assert project_tools_resolve('hello_world', records=records)['module'] == 'hello_.hello_world'
    assert project_tools_resolve('hello-world', records=records)['module'] == 'hello_.hello_world'
    assert 'hello_world' in project_tools_resolve('hello_worldz', records=records)['suggest']
    assert not project_tools_resolve('shop_.nothing', records=records)['known']


def test_resolve_records_short_name_with_trailing_underscore():
    """A short name also catches `flat_.py` — the same trick as in the file search."""
    records = [{'package': 'shop_', 'name': 'money_', 'module': 'shop_.money_',
                'path': '', 'summary': 'Exchange a currency at the rate.', 'runnable': True,
                'broken': False}]
    assert project_tools_resolve('money', records=records)['module'] == 'shop_.money_'


def test_main_unknown_module_is_two(tmp_path, capsys):
    root = _project(tmp_path)
    assert _run_root(root, ['no-such-tool']) == 2
    err = capsys.readouterr().err
    assert 'did you mean' in err and 'cct find' in err


def test_main_resolve_hook_renames_before_suggesting(tmp_path, capsys):
    """The `clacoto_resolve` hook names the name's new owner — and runs it instead of giving up."""
    root = _project(tmp_path)
    _write(root / CLACOTO_DIR / 'clacoto_' / 'clacoto_resolve.py', '''
        import sys


        def clacoto_resolve(name):
            """The tool moved: `greet` was it, now it is `hello_world`."""
            if name == 'greet':
                print('⚠ greet was renamed to hello_world', file=sys.stderr)
                return 'hello_world'
            return None
    ''')
    assert _run_root(root, ['greet', 'Ann']) == 0
    out = capsys.readouterr()
    assert 'Hello, Ann!' in out.out and 'renamed' in out.err


def test_main_resolve_hook_failure_falls_to_suggest(tmp_path, capsys):
    """A broken hook does not drop the dispatcher: a note to stderr, the hint by its own route."""
    root = _project(tmp_path)
    _write(root / CLACOTO_DIR / 'clacoto_' / 'clacoto_resolve.py',
           'raise RuntimeError("no database")\n')
    assert _run_root(root, ['hello_worldz']) == 2
    err = capsys.readouterr().err
    assert 'clacoto_resolve' in err and 'did you mean' in err


def test_main_runs_short_name_and_logs(tmp_path, monkeypatch, capsys):
    journal = tmp_path / 'usage.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(journal))
    monkeypatch.delenv('TOOL_USAGE_OFF', raising=False)
    root = _project(tmp_path)
    rc = _run_root(root, ['hello-world', 'Ann'])

    assert rc == 0 and 'Hello, Ann!' in capsys.readouterr().out
    events = [json.loads(line) for line in journal.read_text(encoding='utf-8').splitlines()]
    run = [e for e in events if e['kind'] == 'run']
    assert run and run[-1]['project'] == 'acme' and run[-1]['name'] == 'hello_.hello_world'
    assert run[-1]['rc'] == 0 and run[-1]['sec'] >= 0


def test_main_journal_project_follows_env_name(tmp_path, monkeypatch, capsys):
    """The journal's name is `CLACOTO_NAME`, not the directory's: the entry point is project-independent."""
    journal = tmp_path / 'usage.jsonl'
    monkeypatch.setenv('TOOL_USAGE_FILE', str(journal))
    monkeypatch.setenv(PROJECT_TOOLS_NAME_ENV, 'sferum')
    root = _project(tmp_path)
    assert _run_root(root, ['hello_world']) == 0
    capsys.readouterr()
    events = [json.loads(line) for line in journal.read_text(encoding='utf-8').splitlines()]

    assert [e for e in events if e['kind'] == 'run'][-1]['project'] == 'sferum'


def test_main_run_captures_output(tmp_path, capsys):
    root = _project(tmp_path)
    # a hyphen in a short name is the same as an underscore
    assert _run_root(root, ['hello-world']) == 0
    assert 'Hello, world!' in capsys.readouterr().out


def test_main_init_rejects_old_name_flag(tmp_path):
    """`init` takes no name: the previous `--name` is a parsing error, not a silent ignore."""
    with pytest.raises(SystemExit) as got:
        _run_root(tmp_path, ['init', '--name', 'acme'])

    assert got.value.code == 2


def test_list_text_marks_broken_and_empty_docstring(tmp_path):
    root = _project(tmp_path)
    _write(root / CLACOTO_DIR / 'misc_' / 'misc_nodoc.py', '''
        if __name__ == '__main__':
            pass
    ''')
    (root / CLACOTO_DIR / 'misc_' / 'misc_broken.py').write_text('def broken(:\n', encoding='utf-8')
    text = project_tools_list_text(root)
    assert 'hello_world' in text and 'run: cct hello_world' in text
    assert 'docstring is empty' in text and 'does not parse' in text
    assert 'hello_world_test' not in text      # tests are not tools


def test_find_local_ranks_module_docstrings(tmp_path):
    """The local index ranks a module by its docstring: `greet by name` finds hello_world, and a
    query the module does not answer (`check a certificate`) returns nothing."""
    root = _project(tmp_path)
    hits = project_tools_local_find('greet by name', root=root)
    assert hits and hits[0]['module'] == 'hello_.hello_world' and hits[0]['score'] > 0
    assert project_tools_local_find('check a certificate', root=root) == []


def test_find_local_reads_search_phrases_and_scores_coverage(tmp_path):
    """The "Search" line takes part in ranking: a module is found by intent, not by
    its first line alone; and coverage is honest — one word in a long query does not look
    like full coverage (otherwise a chain on soft separators glues into one step)."""
    root = _project(tmp_path)
    _write(root / CLACOTO_DIR / 'logs_' / 'logs_errors.py', '''
        """Errors in the log: ERROR lines and the order numbers in them.

        Search: parsing the order log; which orders failed.

            cct logs_errors
        """
        import sys


        if __name__ == '__main__':
            print(sys.argv)
    ''')

    hits = project_tools_local_find('parse a crashed order', root=root)

    assert hits and hits[0]['module'] == 'logs_.logs_errors'
    assert 'parsing the order log' in hits[0]['search']
    assert hits[0]['coverage'] < 1.0                       # one word matched, the query is longer


def test_find_local_russian_query_scores_english_docstrings(tmp_path):
    """A Russian query finds an English-docstring module: the local index expands it by the
    same `tool_find_query_groups` the shared path scores by, so the project tool is found
    first and strong; the English query still finds it with full coverage."""
    root = _queue_project(tmp_path)

    ru = project_tools_local_find('зависла очередь', root=root)
    en = project_tools_local_find('hung queue', root=root)

    assert ru and ru[0]['module'] == 'queue_.queue_unstick'
    # the local scorer's strong line (the old `TOOL_FIND_PROJECT_STRONG`): below it a row weighs too little to head the merged list
    assert ru[0]['score'] >= 2.0
    assert ru[0]['coverage'] == 1.0                        # both concepts answered, by their English forms
    assert en and en[0]['module'] == 'queue_.queue_unstick'
    assert en[0]['coverage'] == 1.0


def test_find_local_latin_token_in_russian_query_is_not_a_whole_answer(tmp_path):
    """A Latin token inside a Russian query (a queue name) is one concept of several: the
    module about the intent outranks the one echoing only the token, and the echo's
    coverage stays honest — before the expansion the echo was the only hit."""
    root = _queue_project(tmp_path)
    _write(root / CLACOTO_DIR / 'pay_' / 'payments_report.py', '''
        """Daily report of payments.

            cct payments_report
        """
        import sys


        if __name__ == '__main__':
            print(sys.argv)
    ''')

    hits = project_tools_local_find('зависла очередь payments', root=root)

    assert hits and hits[0]['module'] == 'queue_.queue_unstick'
    echo = next(hit for hit in hits if hit['module'] == 'pay_.payments_report')
    assert echo['coverage'] < 0.5                          # one concept of three, not a whole answer
    assert hits[0]['coverage'] > echo['coverage']


def test_find_search_russian_query_puts_project_module_first(tmp_path, monkeypatch):
    """The whole project search over English docstrings: a Russian query puts the project
    module first — scored with the shared scorer over the same corpus (`kind` `module`, a real
    `weight`), the English query does the same."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    root = _queue_project(tmp_path)
    finder = project_tools_find_class(root)

    ru = finder.search('зависла очередь')
    en = finder.search('hung queue')

    assert ru and ru[0]['name'] == 'queue_unstick' and ru[0]['kind'] == 'module'
    assert ru[0].get('weight')                                # a scored row now: it heads the list by weight, not by fiat
    assert en and en[0]['name'] == 'queue_unstick'


def test_find_local_substring_does_not_outrank_word_match(tmp_path):
    """A `payment` query: the module that actually says `payment` outranks the one whose name
    only contains `pay` as a substring — before the fix `pay` ⊂ `payment` scored the checkout
    module strong and put it first."""
    root = _substring_project(tmp_path)

    hits = project_tools_local_find('payment', root=root)

    names = [hit['name'] for hit in hits]
    assert 'page_run' in names
    assert 'apple_pay' not in names                    # its only match was the substring
    assert names[0] == 'page_run'


def test_find_search_fragment_locals_do_not_push_shared_top(tmp_path, monkeypatch):
    """The whole search: local modules that match only by substring (`dashboard` ⊃ `board`)
    must not be prepended above the strong shared exact-name match. Before the fix three
    `dashboard_*` fragments pushed `circleci_board_line` from #1 to #4."""
    monkeypatch.setenv('TOOL_USAGE_OFF', '1')
    root = _substring_project(tmp_path)
    finder = project_tools_find_class(root)

    hits = finder.search('show the circleci board line for staging')

    assert hits and hits[0]['name'] == 'circleci_board_line'
    assert not any(hit['name'].startswith('dashboard') for hit in hits[:3])


def test_find_local_generic_word_alone_does_not_surface():
    """The content check: a module matched only by a generic action (`check`) stays out of the
    local block, while the module answering a content word (`deploy`) surfaces. Before the check
    `report_check` rode into the block on the lone generic verb and pushed the real answer down."""
    records = [_content_rec('report_check', 'A check of the report before publication.'),
               _content_rec('deploy_watch', 'Watch the deploy of a branch to production.')]

    names = [hit['name'] for hit in project_tools_local_find('check a deploy in CircleCI', records=records)]

    assert 'report_check' not in names                  # its only match was the generic `check`
    assert 'deploy_watch' in names                      # a content word (`deploy`) matched


def test_find_local_generic_name_match_alone_does_not_surface():
    """A generic word in the module NAME alone (weight 3.0, over the strong threshold) is still
    not an answer: `provider_secret_check` matched `check` in its name and nothing else."""
    records = [_content_rec('provider_secret_check',
                         'Payment-gateway merchant settings against the credentials from a Jira issue.')]

    assert project_tools_local_find('check a deploy in CircleCI', records=records) == []


def test_find_local_content_word_surfaces_with_generic():
    """A module that answers content words surfaces even though it also matches a generic one:
    the check drops generic-ONLY hits, not every hit that touches a generic word."""
    records = [_content_rec('provider_status', 'Check the provider readiness to accept payments.')]

    hits = project_tools_local_find('check provider readiness to accept payments', records=records)

    assert hits and hits[0]['name'] == 'provider_status'


def test_find_local_generic_only_query_is_empty():
    """A query of nothing but generic actions has no local signal: the block stays empty rather
    than admit every module that says `check` or `status`."""
    records = [_content_rec('report_check', 'A check of the report.'),
               _content_rec('provider_status', 'Check the provider status.')]

    assert project_tools_local_find('check status', records=records) == []


def test_find_local_russian_generic_verb_checks_like_english():
    """A Russian generic verb checks exactly like its English twin: the group is judged by its
    first English form (проверить → check), so `report_check` stays out while `deploy_watch`
    (деплой → deploy, a content word) surfaces."""
    records = [_content_rec('report_check', 'A check of the report before publication.'),
               _content_rec('deploy_watch', 'Watch the deploy of a branch to production.')]

    names = [hit['name'] for hit in project_tools_local_find('проверить деплой в CircleCI', records=records)]

    assert 'report_check' not in names
    assert 'deploy_watch' in names


def test_find_local_subject_word_stays_content():
    """A high-DF subject word is content, not generic: `database` outranks `query` in document
    frequency yet must still surface `db_query`, while the module echoing only the generic
    `query` (`dashboard_query`) stays out."""
    records = [_content_rec('dashboard_query', 'The dashboard over GraphQL: a query in one line.'),
               _content_rec('db_query', 'Run one query against a service database.')]

    names = [hit['name'] for hit in project_tools_local_find('query the database', records=records)]

    assert 'dashboard_query' not in names               # only the generic `query`
    assert 'db_query' in names                          # the content subject `database`


def test_find_local_content_match_in_search_line_surfaces():
    """The only route to a tool can be its Search line: a content word matched there surfaces the
    module even when the generic verb of the query is the title's only echo."""
    records = [_content_rec('queue_unstick', 'Unstick a hung queue.',
                         search='hung queue, stuck queue consumers')]

    hits = project_tools_local_find('peek the queue head', records=records)

    assert hits and hits[0]['name'] == 'queue_unstick'  # content `queue`, not the generic `peek`


def test_find_local_old_name_is_a_deprecated_alias():
    """The local scorer moved to the tool_ floor (`tool_find_project_local_find`); both old names
    keep answering from this package as lazy doors to the same object — a consumer project's
    clacoto_find imports them, so the names stay."""
    from clacoto.project import project_tools
    from clacoto.tool_.tool_find_project import tool_find_project_local_find

    assert project_tools.project_tools_find_local is project_tools.project_tools_local_find
    assert project_tools.project_tools_local_find is tool_find_project_local_find
    records = [_content_rec('deploy_watch', 'Watch the deploy of a branch to production.')]
    assert (project_tools.project_tools_find_local('watch the deploy', records=records)
            == project_tools.project_tools_local_find('watch the deploy', records=records))


def test_module_top_stays_free_of_the_search_backend():
    """`cct list`/run must not pay for the search backend: the dispatcher module imports no `tool_`
    module at its top — the local-find doors and the default class reach the backend at call time."""
    import ast

    from clacoto.project import project_tools
    tree = ast.parse(Path(project_tools.__file__).read_text(encoding='utf-8'))
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or '').startswith('clacoto.tool_'), node.module
        if isinstance(node, ast.Import):
            assert not any(a.name.startswith('clacoto.tool_') for a in node.names)


def test_find_class_comes_from_fixed_namespace(tmp_path):
    """The search class comes from `.clacoto/clacoto_/clacoto_find.py`, the entry point name is shared."""
    root = _project(tmp_path)
    _write(root / CLACOTO_DIR / 'clacoto_' / 'clacoto_find.py', '''
        from clacoto.tool_.tool_find_project import ToolFindProject


        class ClacotoFind(ToolFindProject):
            """The stand-in project's search: only its own roots, without the layer."""

            def roots(self):
                return []
    ''')
    finder = project_tools_find_class(root)

    assert type(finder).__name__ == 'ClacotoFind'
    assert finder.entry() == 'cct find'


def test_find_class_of_one_root_survives_another_root(tmp_path):
    """A fixed module name must not mix in a class from another root through `sys.modules`."""
    first, second = _project(tmp_path, 'first'), _project(tmp_path, 'second')
    for root, roots in ((first, f"root / '{CLACOTO_DIR}'"), (second, '')):
        _write(root / CLACOTO_DIR / 'clacoto_' / 'clacoto_find.py', f'''
            from pathlib import Path

            from clacoto.tool_.tool_find_project import ToolFindProject

            root = Path({str(root)!r})


            class ClacotoFind(ToolFindProject):
                """The search of one's own root — the root is named as such."""

                def roots(self):
                    return [{roots}]
        ''')
    assert [Path(r).name for r in project_tools_find_class(first).roots()] == [CLACOTO_DIR]
    assert project_tools_find_class(second).roots() == []


def test_find_class_falls_back_to_default(tmp_path):
    root = _project(tmp_path)
    finder = project_tools_find_class(root)
    # the entry point name is shared: a search without one's own class is called exactly as hints print it
    assert finder.entry() == 'cct find'
    assert [Path(r).name for r in finder.roots()] == [CLACOTO_DIR]


def test_find_class_falls_back_to_default_on_legacy(tmp_path):
    """Without one's own class the default search also names the inherited `src` — before the move too."""
    finder = project_tools_find_class(_legacy(tmp_path))
    assert [Path(r).name for r in finder.roots()] == ['src']


def test_find_class_broken_file_falls_back(tmp_path, capsys):
    """A broken search file is not a traceback: a note and the default search over the tool roots."""
    root = _project(tmp_path)
    (root / CLACOTO_DIR / 'clacoto_').mkdir(parents=True)
    (root / CLACOTO_DIR / 'clacoto_' / 'clacoto_find.py').write_text('def broken(:\n',
                                                                              encoding='utf-8')
    finder = project_tools_find_class(root)

    assert finder.entry() == 'cct find'
    assert 'clacoto_find' in capsys.readouterr().err


def test_usage_filters_own_project(tmp_path):
    journal = tmp_path / 'usage.jsonl'
    lines = [{'t': 1, 'kind': 'run', 'project': 'acme', 'name': 'hello_.hello_world', 'rc': 0},
             {'t': 2, 'kind': 'run', 'project': 'other', 'name': 'db_.db_query', 'rc': 0}]
    journal.write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in lines), encoding='utf-8')
    root = _project(tmp_path, name='store')      # the folder name is a label too — kept apart here
    text = project_tools_usage('acme', root, path=str(journal))
    assert 'hello_.hello_world' in text and 'db_.db_query' not in text
    assert 'the journal is empty' in project_tools_usage('empty', root, path=str(journal))


def test_usage_counts_a_label_split_history(tmp_path):
    """The pip migration split one project's journal between the `.env` name and the folder name;
    the reader counts both, plus events whose `cwd` lies under the root — a foreign label without
    a cwd stays out."""
    journal = tmp_path / 'usage.jsonl'
    lines = [{'t': 100, 'kind': 'run', 'project': 'shop-api', 'name': 'a_.a_x', 'rc': 0},      # the old label
             {'t': 200, 'kind': 'run', 'project': 'store', 'name': 'clacoto.b_.b_y', 'rc': 0}, # the folder name, pip form
             {'t': 300, 'kind': 'run', 'project': 'worktree-x', 'name': 'c_.c_z', 'rc': 0,
              'cwd': str(tmp_path / 'store' / '.claude' / 'worktrees' / 'wt')},                # a cwd under the root
             {'t': 400, 'kind': 'run', 'project': 'foreign', 'name': 'd_.d_w', 'rc': 0}]       # no label, no cwd — out
    journal.write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in lines), encoding='utf-8')
    root = _project(tmp_path, name='store')
    (root / '.env').write_text('CLACOTO_NAME=shop-api\n', encoding='utf-8')
    text = project_tools_usage('shop-api', root, path=str(journal))
    for name in ('a_.a_x', 'b_.b_y', 'c_.c_z'):
        assert name in text
    assert 'd_.d_w' not in text


def test_usage_all_projects_aggregates_the_machine_journal(tmp_path):
    journal = _weak_journal(tmp_path)
    root = _project(tmp_path)
    own = project_tools_usage('acme', root, path=str(journal))
    assert 'Missing tools — candidates: 1 clusters' in own and '\n  2 |' in own
    every = project_tools_usage('acme', root, path=str(journal), all_projects=True)
    assert 'Missing tools — candidates: 1 clusters' in every and '\n  3 |' in every
    assert 'Projects' in every                              # the cross-project column appears


def test_usage_roots_narrow_by_cwd(tmp_path):
    journal = _weak_journal(tmp_path)
    root = _project(tmp_path)
    (tmp_path / 'other').mkdir(exist_ok=True)
    text = project_tools_usage('acme', root, path=str(journal), roots=[str(tmp_path / 'acme')])
    assert '\n  2 |' in text and '\n  3 |' not in text      # only the acme events remain


def test_usage_json_is_the_versioned_contract(tmp_path, monkeypatch):
    """The usage JSON carries the versioned contract: scope, weak finds and the create decision."""
    # Isolate from the machine: installed extensions contribute real usage_signals and the
    # settled-decisions file carries live records; this test asserts the fixture's decisions.
    monkeypatch.setattr('clacoto.tool_.tool_usage_decisions.tool_usage_decisions_signals', lambda: [])
    monkeypatch.setattr('clacoto.tool_.tool_usage_decisions.tool_usage_decisions_state_load',
                        lambda: {})
    journal = _weak_journal(tmp_path)
    root = _project(tmp_path, name='shop')     # the folder name is a label too — apart from the journal's
    data = json.loads(project_tools_usage('acme', root, path=str(journal), as_json=True,
                                          all_projects=True))
    assert data['version'] == 1 and data['scope'] == 'all-projects'
    assert data['finds']['weak'] == 3
    create = [d for d in data['decisions'] if d['kind'] == 'create']
    assert create and create[0]['occurrences'] == 3 and create[0]['projects'] == 2
    assert {'id', 'kind', 'key', 'weight', 'occurrences', 'sessions', 'projects',
            'evidence', 'nearest', 'suggest'} <= set(create[0])
    assert data['counts']['create'] >= 1
    empty = json.loads(project_tools_usage('nobody', root, path=str(journal), as_json=True))
    assert empty['finds']['weak'] == 0 and empty['counts']['create'] == 0   # no searches → no create


def test_usage_weak_lifts_the_top_cap(tmp_path):
    journal = tmp_path / 'usage.jsonl'
    lines = [{'t': 100, 'kind': 'find', 'project': 'acme', 'query': 'send a fax to email',
              'hits': [], 'best': 0.0, 'weak': True},
             {'t': 200, 'kind': 'find', 'project': 'acme', 'query': 'rotate the pdf pages',
              'hits': [], 'best': 0.0, 'weak': True}]
    journal.write_text('\n'.join(json.dumps(e) for e in lines), encoding='utf-8')
    root = _project(tmp_path)
    capped = project_tools_usage('acme', root, path=str(journal), top=1)
    assert '2 clusters, top 1' in capped
    full = project_tools_usage('acme', root, path=str(journal), top=1, weak=True)
    assert '2 clusters' in full and 'top 1' not in full


# ------------------------------------------------------------- layout


def test_layout_fresh_project_needs_no_notice(tmp_path):
    assert project_layout_legacy_notice(_project(tmp_path)) == ''


def test_layout_legacy_project_names_both_moves(tmp_path):
    root = _legacy(tmp_path)
    assert project_layout_legacy_notice(root) == NOTICE


def test_layout_fresh_layer_with_tools_is_silent(tmp_path):
    """The layer is in place, topics are gathered into `tools/` — nothing to remind about."""
    root = _skeleton(tmp_path / 'half', f'{CLACOTO_DIR}/tools')
    (root / 'clacoto').symlink_to(REPO)
    (root / CLACOTO_DIR / 'core').mkdir(parents=True)
    assert project_layout_legacy_notice(root) == ''


# ----------------------------------------------------------------- migrate


def test_migrate_plan_moves_src_with_from_src_flag(tmp_path):
    plan = project_tools_migrate_plan(_legacy(tmp_path, git=True), submodule=False, layout=True,
                                      from_src=True)
    shows = [what for _, _, what, _ in plan]
    assert any(s == 'git mv src .clacoto' for s in shows)
    assert any('git rm bin/project_ai' in s for s in shows)   # the entry point is retired — removal, not a move
    assert any(s.startswith('conftest.py') for s in shows)


def test_migrate_plan_leaves_src_without_the_flag(tmp_path):
    """src/ without --from-src is ordinary code: the folder stays, only the entry point moves."""
    plan = project_tools_migrate_plan(_legacy(tmp_path, git=True), submodule=False, layout=True)
    shows = [what for _, _, what, _ in plan]
    assert not any('git mv src' in s for s in shows)
    assert any('git rm bin/project_ai' in s for s in shows)


def test_migrate_dry_run_touches_nothing(tmp_path):
    root = _legacy(tmp_path, git=True)
    before = (root / 'bin' / 'project_ai').read_bytes()
    text, rc = project_tools_migrate(root, submodule=False, layout=True,
                                     from_src=True)            # without --apply
    assert rc == 0 and '--apply' in text
    assert (root / 'src').is_dir() and (root / 'bin' / 'project_ai').read_bytes() == before
    assert not (root / CLACOTO_ENTRY).exists()


def test_migrate_apply_moves_tools_entry_and_edits_text(tmp_path):
    root = _legacy(tmp_path, git=True)
    text, rc = project_tools_migrate(root, submodule=False, layout=True, from_src=True,
                                     apply=True)
    assert rc == 0, text

    assert not (root / 'src').exists() \
        and (root / '.clacoto' / CLACOTO_TOOLS_NAME / 'hello_' / 'hello_world.py').is_file()
    # the entry point is retired: `git rm`, an empty `bin/` disappears with the file; no new entry point
    assert not (root / PROJECT_LEGACY_ENTRY).exists() and not (root / 'bin').exists()
    assert not (root / CLACOTO_ENTRY).exists()
    assert f"ROOT / '{CLACOTO_DIR}'" in (root / 'conftest.py').read_text(encoding='utf-8')
    find = (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'clacoto_' / 'clacoto_find.py').read_text(encoding='utf-8')
    assert 'return clacoto_tool_dirs(ROOT)' in find
    assert find.count('clacoto_tool_dirs') == 2              # the edit is idempotent about the import
    tracked = subprocess.run(['git', 'ls-files'], cwd=str(root), capture_output=True, text=True).stdout
    assert f'{CLACOTO_DIR}/{CLACOTO_TOOLS_NAME}/hello_/hello_world.py' in tracked.split()
    assert f'{PROJECT_LEGACY_ENTRY}' not in tracked.split()  # a removed entry point is out of the index
    assert project_layout_legacy_notice(root) == ''

    text, rc = project_tools_migrate(root, submodule=False, layout=True, from_src=True,
                                     apply=True)                  # nothing left to repeat
    assert rc == 0 and 'nothing to move' in text
    assert _run_root(root, ['hello_world', 'Ann']) is not None


def test_migrate_coexisting_roots_is_a_check_line(tmp_path):
    """`src/` next to `.clacoto/` — nothing is decided for a person: a plan with a warning, rc 1."""
    root = _legacy(tmp_path, git=True)
    _skeleton(root, CLACOTO_DIR)
    text, rc = project_tools_migrate(root, submodule=False, layout=True, from_src=True,
                                     apply=True)
    assert rc == 1 and 'merge' in text
    assert (root / 'src').is_dir()                              # nobody went and merged the folders


def test_migrate_submodule_part_moves_folder_to_core(tmp_path):
    """The submodule part: `git mv py_modules .clacoto/core`, `.gitmodules`, links in texts;
    the url is untouched, by default no compat symlink stays."""
    root = _consumer(tmp_path)
    url_before = next(line for line in (root / '.gitmodules').read_text(encoding='utf-8')
                      .splitlines() if line.strip().startswith('url'))
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert rc == 0, text
    assert (root / '.clacoto' / 'core' / 'project_' / 'project_.py').is_file()
    assert not (root / 'py_modules').exists() and not (root / 'clacoto').exists()
    gitmodules = (root / '.gitmodules').read_text(encoding='utf-8')
    assert 'path = .clacoto/core' in gitmodules and 'submodule ".clacoto/core"' in gitmodules
    assert next(line for line in gitmodules.splitlines()
                if line.strip().startswith('url')) == url_before   # the same barrier
    assert 'PYTHONPATH=.clacoto/core' in (root / 'README.md').read_text(encoding='utf-8')
    assert 'report/' in (root / '.clacoto' / '.gitignore').read_text(encoding='utf-8')
    staged = subprocess.run(['git', 'status', '--porcelain'], cwd=str(root),
                            capture_output=True, text=True).stdout
    assert not any(line.startswith('??') for line in staged.splitlines())   # no junk
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert 'nothing to move' in text                                  # a repeat is empty


def test_migrate_submodule_from_clacoto_to_core(tmp_path):
    """`clacoto/` → `.clacoto/core/`: git mv, `.gitmodules`, `/app/…`, `./clacoto`, a repeat is empty."""
    root = _consumer_clacoto(tmp_path)
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert rc == 0, text
    assert (root / '.clacoto' / 'core' / 'project_' / 'project_.py').is_file()
    assert not (root / 'clacoto').exists() and not (root / 'py_modules').exists()
    compose = (root / 'docker-compose.yml').read_text(encoding='utf-8')
    assert (root / '.claude' / 'docs-common').readlink() == Path('../.clacoto/core/project_')
    assert (root / '.claude' / 'docs-common' / 'project_.py').is_file()
    assert (root / 'migrations' / '1.sql').read_text(encoding='utf-8') == '-- clacoto/x.py\n'
    entry = (root / '.clacoto' / 'bin' / 'cct').read_text(encoding='utf-8')
    # the entry point is retired: moving the layer does not rewrite it — the layout migrate removes it
    assert entry == 'PYTHONPATH="$ROOT/clacoto"\n'
    state = subprocess.run(['git', 'submodule', 'status'], cwd=str(root),
                           capture_output=True, text=True).stdout
    assert state and not state.startswith('-')                          # the submodule is attached
    assert '- ./.clacoto/core:/app/.clacoto/core' in compose
    assert 'PYTHONPATH=/app/.clacoto/core' in compose
    gitmodules = (root / '.gitmodules').read_text(encoding='utf-8')
    assert 'path = .clacoto/core' in gitmodules and 'submodule ".clacoto/core"' in gitmodules
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert 'nothing to move' in text                                  # a repeat is empty


def test_migrate_core_rules_keep_urls_and_new_paths(tmp_path):
    """The move rules: a repository url and already current paths are not edited; `/app` is."""
    from clacoto.project.project_tools import _PROJECT_MIGRATE_CORE_RULES, _project_migrate_rewritten
    file = tmp_path / 'a.md'
    file.write_bytes(
        'https://github.com/vskuba/clacoto.git\nhttps://github.com/vskuba/clacoto/blob/x.md\n'
        'git clone https://github.com/vskuba/clacoto\n.clacoto/core/x\n./.clacoto/core\n'
        'PYTHONPATH=.clacoto/core python3\n/app/clacoto/x\n`clacoto`\npath = .clacoto/core\n'
        '[submodule ".clacoto/core"]\n'.encode())
    text, _ = _project_migrate_rewritten(file, _PROJECT_MIGRATE_CORE_RULES, tmp_path)
    assert text.splitlines() == [
        'https://github.com/vskuba/clacoto.git', 'https://github.com/vskuba/clacoto/blob/x.md',
        'git clone https://github.com/vskuba/clacoto', '.clacoto/core/x', './.clacoto/core',
        'PYTHONPATH=.clacoto/core python3', '/app/.clacoto/core/x', '`clacoto`',
        'path = .clacoto/core', '[submodule ".clacoto/core"]']


def test_migrate_core_rules_keep_library_name(tmp_path):
    """A bare `clacoto` is a library name and a section label: only paths, code and commands change."""
    from clacoto.project.project_tools import _PROJECT_MIGRATE_CORE_RULES, _project_migrate_rewritten
    same = ['<!-- clacoto:begin -->', 'nothing works without clacoto (clacoto): clacoto, that is all', '`clacoto` — a name',
            'git commit -m "clacoto: bump"']
    moved = {'git -C clacoto pull && git add clacoto': 'git -C .clacoto/core pull && git add .clacoto/core',
             "ROOT / 'clacoto'": "ROOT / '.clacoto/core'", 'COPY clacoto /app/clacoto':
             'COPY .clacoto/core /app/.clacoto/core', 'clacoto': '.clacoto/core',
             'PYTHONPATH=.:clacoto python3': 'PYTHONPATH=.:.clacoto/core python3',
             'pythonpath = .clacoto clacoto': 'pythonpath = .clacoto .clacoto/core',
             'git submodule update --init clacoto': 'git submodule update --init .clacoto/core'}
    file = tmp_path / 'a.md'
    file.write_text('\n'.join(same + list(moved)), encoding='utf-8')
    text, _ = _project_migrate_rewritten(file, _PROJECT_MIGRATE_CORE_RULES, tmp_path)
    assert text.split('\n') == same + list(moved.values())


def test_migrate_layout_rules_rewrite_absolute_cct_entry(tmp_path):
    """A call of the retired entry point by path: `<root>/…` → `cd <root> && cct`, a foreign path → `cct`;
    the relative form and urls the layout rules leave as they are."""
    from clacoto.project.project_tools import _project_migrate_layout_rules, _project_migrate_rewritten
    root = tmp_path / 'proj'
    file = tmp_path / 'runbook.md'
    file.write_text(
        f'run `{root}/.clacoto/bin/cct logs -f`\n'
        'see `/srv/other/.clacoto/bin/cct deploy`\n'
        'in place `.clacoto/bin/cct list`\n'
        'link https://git.example/x/.clacoto/bin/cct\n', encoding='utf-8')
    text, diffs = _project_migrate_rewritten(file, _project_migrate_layout_rules(root), root)
    assert text.splitlines() == [
        f'run `cd {root} && cct logs -f`', 'see `cct deploy`', 'in place `cct list`',
        'link https://git.example/x/.clacoto/bin/cct']
    assert diffs, 'line edits show as a diff — a dry run lists them'


def test_migrate_rewrites_absolute_cct_and_skips_core(tmp_path):
    """Applying: the `<root>/.clacoto/bin/cct …` lines are rewritten (listed in a dry run),
    `.clacoto/core/` is the layer's sources — no edit there; a repeat is empty."""
    root = _legacy(tmp_path, git=True)
    (root / 'docs').mkdir()
    (root / 'docs' / 'runbook.md').write_text(
        f'run: `{root}/.clacoto/bin/cct logs -f`\n', encoding='utf-8')
    core = root / CLACOTO_SUBMODULE_HOME / 'notes.md'      # the layer: someone else's tree, hands off
    core.parent.mkdir(parents=True, exist_ok=True)
    core.write_text(f'`{root}/.clacoto/bin/cct logs`\n', encoding='utf-8')
    _git(root, 'add', '-A')
    _git(root, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'runbook')

    text, rc = project_tools_migrate(root, submodule=False, layout=True)
    assert rc == 0, text
    assert f'cd {root} && cct logs -f' in text             # the dry run listed the line
    before = core.read_text(encoding='utf-8')
    text, rc = project_tools_migrate(root, submodule=False, layout=True, apply=True)
    assert rc == 0, text
    assert (root / 'docs' / 'runbook.md').read_text(encoding='utf-8') == \
        f'run: `cd {root} && cct logs -f`\n'
    assert core.read_text(encoding='utf-8') == before      # `.clacoto/core` untouched
    text, rc = project_tools_migrate(root, submodule=False, layout=True)
    assert 'nothing to move' in text                     # a repeat is empty, idempotent


def test_migrate_submodule_refuses_dirty_core_checkout(tmp_path):
    """From `clacoto/` the move fears a dirty submodule just the same — the gitlink is protected."""
    root = _consumer_clacoto(tmp_path)
    (root / 'clacoto' / 'project_' / 'project_.py').write_text('dirt\n', encoding='utf-8')
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert rc == 1 and ('uncommitted' in text or 'not pushed' in text)
    assert (root / 'clacoto' / 'project_' / 'project_.py').is_file()
    assert not (root / '.clacoto' / 'core').exists()


def test_migrate_submodule_compat_link_keeps_old_path(tmp_path):
    """`--compat-link`: the old `clacoto` path stays a symlink to `.clacoto/core`, out of git."""
    root = _consumer(tmp_path)
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True,
                                     compat_link=True)
    assert rc == 0, text
    assert (root / 'clacoto').is_symlink()
    assert (root / 'clacoto' / 'project_' / 'project_.py').is_file()   # the live layer through the symlink
    assert 'clacoto' in (root / '.git' / 'info' / 'exclude').read_text(encoding='utf-8')
    staged = subprocess.run(['git', 'status', '--porcelain'], cwd=str(root),
                            capture_output=True, text=True).stdout
    assert not any(line.startswith('??') for line in staged.splitlines())


def test_migrate_refuses_dirty_submodule_and_staged_index(tmp_path):
    """A dirty submodule and a busy index — the move never starts."""
    root = _consumer(tmp_path)
    (root / 'py_modules' / 'project_' / 'project_.py').write_text('dirt\n', encoding='utf-8')
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert rc == 1 and ('uncommitted' in text or 'not pushed' in text)
    assert (root / 'py_modules' / 'project_' / 'project_.py').is_file()   # nothing shifted

    (root / 'py_modules' / 'project_' / 'project_.py').write_text('# the layer\n', encoding='utf-8')
    (root / 'README.md').write_text('text\n', encoding='utf-8')
    _git(root, 'add', 'README.md')
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert rc == 1 and 'staged edits' in text
    assert (root / 'py_modules').is_dir() and not (root / 'clacoto').exists()


def test_migrate_leaves_unrelated_dirty_files_alone(tmp_path):
    """Someone else's dirt is no obstacle: ours is rewritten, dirty things are not staged, foreign stays untouched."""
    root = _consumer(tmp_path)
    (root / 'notes.md').write_text('one of my own notes\n', encoding='utf-8')   # foreign, uncommitted
    readme = root / 'README.md'
    readme.write_text(readme.read_text(encoding='utf-8') + 'a note\n', encoding='utf-8')

    text, rc = project_tools_migrate(root, apply=True)
    assert rc == 0, text
    body = readme.read_text(encoding='utf-8')
    assert 'a note' in body and 'py_modules' not in body                         # the person's line is whole
    assert 'the file was modified — rewritten but NOT staged' in text
    status = subprocess.run(['git', 'status', '--porcelain'], cwd=str(root),
                            capture_output=True, text=True).stdout
    assert any(line.strip().endswith('README.md') and line[:2] == ' M'
               for line in status.splitlines())                                 # still unstaged
    assert (root / 'notes.md').read_text(encoding='utf-8') == 'one of my own notes\n'
    assert Path('notes.md') in [Path(line[3:]) for line in status.splitlines()
                                if line.startswith('??')]

    text, rc = project_tools_migrate(root, apply=True)
    assert 'nothing to move' in text                                           # a repeat is empty


def test_migrate_cli_verb(tmp_path, capsys):
    """The `migrate` verb in the dispatcher: no flag — the plan only, with `--apply` — it acts."""
    root = _consumer(tmp_path)
    assert project_tools_main(['--root', str(root), 'migrate']) == 0
    assert 'plan' in capsys.readouterr().out.lower()
    assert (root / 'py_modules').is_dir() and not (root / 'clacoto').exists()   # a plan moved nothing
    assert project_tools_main(['--root', str(root), 'migrate', '--apply']) == 0
    assert (root / '.clacoto' / 'core' / 'project_' / 'project_.py').is_file()


def test_status_verb_dispatches_to_the_versions_report(tmp_path, monkeypatch):
    """The `status` verb runs the read-only versions report module, passing the rest through."""
    import clacoto.project.project_tools as pt
    seen = {}

    def _fake_run(module, argv, project):
        seen['module'], seen['argv'], seen['project'] = module, argv, project
        return 0

    monkeypatch.setattr(pt, 'project_tools_run', _fake_run)
    root = _consumer(tmp_path)
    assert project_tools_main(['--root', str(root), 'status', '--json']) == 0
    assert seen['module'] == 'clacoto.clacoto.clacoto_versions'
    assert seen['argv'] == ['--json']


def test_status_verb_appears_in_the_help(tmp_path, capsys):
    """The dispatcher help names `status` among the verbs."""
    root = _consumer(tmp_path)
    assert project_tools_main(['--root', str(root), '--help']) == 0
    assert 'status' in capsys.readouterr().err


def test_migrate_rewrite_keeps_foreign_paths_and_crlf(tmp_path):
    from clacoto.project.project_tools import _PROJECT_MIGRATE_SUB_RULES, _project_migrate_rewritten
    file = tmp_path / 'a.md'
    file.write_bytes(f'~/code/py_modules/x\r\n/srv/py_modules/y\r\npy_modules/z\r\n'
                     f'{tmp_path}/py_modules/q\r\n$ROOT/py_modules\r\n'
                     'https://github.com/vskuba/py_modules.git\r\n`<root>/py_modules`\r\n'.encode())
    text, _ = _project_migrate_rewritten(file, _PROJECT_MIGRATE_SUB_RULES, tmp_path)
    assert text.split('\r\n') == ['~/code/py_modules/x', '/srv/py_modules/y', 'clacoto/z',
                                  f'{tmp_path}/clacoto/q', '$ROOT/clacoto',
                                  'https://github.com/vskuba/clacoto.git', '`<root>/clacoto`', '']


def test_migrate_never_touches_keys_or_symlinks(tmp_path):
    from clacoto.project.project_tools import _project_migrate_texts
    (tmp_path / '.env.local').write_text('PROJECT_AI_X=secret')
    (tmp_path / 'link.md').symlink_to('/etc/hostname')
    (tmp_path / 'a.md').write_text('x')
    assert _project_migrate_texts(tmp_path) == ['a.md']


def test_migrate_floor_rewrites_layer_addresses(tmp_path):
    """A project on `.clacoto/core`: flat package addresses in texts move to floors; SQL does not; a repeat is empty."""
    root = _skeleton(tmp_path / 'lay', CLACOTO_DIR)
    core = root / CLACOTO_SUBMODULE_HOME
    for d in ('tools/dev/tool_', 'src/clacoto/hook_/claude_hook', 'src/clacoto/claude_', 'skills'):
        (core / d).mkdir(parents=True)
    (core / 'report_').mkdir()                       # the flat folder still stands — the layer has not moved
    _write(root / 'run.sh', """
        cat "$PWD/.clacoto/core/tool_/tool_find.py"
        ln -s "$PWD/.clacoto/core/harness_skills/clacoto-first" .claude/skills/clacoto-first
        grep x .clacoto/core/claude_/hook/claude_hook_files.py .clacoto/core/report_/x.md
        cat .clacoto/core/claude_/claude_ext.py
        """)
    _write(root / 'migrations' / '0001_init.sql', 'INSERT INTO t VALUES (\'/app/.clacoto/core/tool_\');\n')
    text, rc = project_tools_migrate(root, apply=True)
    assert rc == 0, text
    run = (root / 'run.sh').read_text(encoding='utf-8')
    assert 'core/tools/dev/tool_/tool_find.py' in run and 'core/skills/clacoto-first' in run
    assert 'core/src/clacoto/hook_/claude_hook/claude_hook_files.py' in run and 'harness_skills' not in run
    assert 'core/src/clacoto/claude_/claude_plugin_ext.py' in run and 'claude_ext' not in run
    assert '.clacoto/core/report_/x.md' in run       # where to move is unknown — hands off
    assert "'/app/.clacoto/core/tool_'" in (root / 'migrations' / '0001_init.sql').read_text()
    text, rc = project_tools_migrate(root, apply=True)
    assert 'nothing to move' in text                 # idempotent


def test_migrate_conftest_gets_layer_import(tmp_path):
    """A pytest-ini that names `.clacoto/core` — conftest must get `import clacoto_tools.path`."""
    root = _skeleton(tmp_path / 'ini', CLACOTO_DIR)
    _write(root / 'pytest.ini', """
        [pytest]
        pythonpath = . .clacoto/core
        """)
    _write(root / 'conftest.py', """
        import sys
        from pathlib import Path

        ROOT = Path(__file__).resolve().parent
        sys.path.insert(0, str(ROOT))
        """)
    text, rc = project_tools_migrate(root, apply=True)
    assert rc == 0, text
    conf = (root / 'conftest.py').read_text(encoding='utf-8')
    assert conf.index('import clacoto_tools.path') > conf.index('sys.path.insert')
    assert conf.count('import clacoto_tools.path') == 1
    text, rc = project_tools_migrate(root, apply=True)
    assert 'nothing to move' in text


def test_migrate_creates_conftest_when_absent(tmp_path):
    """No conftest but `pythonpath` names the layer — the file is created with one plumbing line."""
    root = _skeleton(tmp_path / 'ini2', CLACOTO_DIR)
    _write(root / 'pytest.ini', """
        [pytest]
        pythonpath = .clacoto/core
        """)
    text, rc = project_tools_migrate(root, apply=True)
    assert rc == 0, text
    assert 'import clacoto_tools.path' in (root / 'conftest.py').read_text(encoding='utf-8')


# ------------------------------------------------ migrate: inside the src move


def test_migrate_core_only_project_gets_find(tmp_path):
    """A core-only project: the layer's move creates the search — no entry point, no example, no section.

    The project had no tools at all; leaving the layer without a search declaration after the move
    is not an option — the plugin puts `cct` on PATH, the project starts no entry point of its own.
    But the move does not push `hello_`, `.env` or the CLAUDE.md section — that is `init`'s work,
    which a person starts themselves when they decide to.
    """
    root = _consumer(tmp_path)
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert rc == 0, text
    assert not (root / CLACOTO_DIR / 'bin').exists()          # the project starts no entry point
    assert not (root / CLACOTO_ENTRY).exists()
    find = (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'clacoto_' / 'clacoto_find.py')
    assert 'class ClacotoFind(ToolFindProject)' in find.read_text(encoding='utf-8')
    assert not (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'hello_').exists()  # the example is not for here
    assert not (root / 'CLAUDE.md').exists()                                 # nor is the section
    staged = subprocess.run(['git', 'status', '--porcelain'], cwd=str(root),
                            capture_output=True, text=True).stdout
    assert not any(line.startswith('??') for line in staged.splitlines())   # the new files are in the index
    text, rc = project_tools_migrate(root, submodule=True, layout=False, apply=True)
    assert rc == 0 and 'nothing to move' in text                            # a repeat is empty


def test_migrate_apply_survives_module_moving_with_layer(tmp_path):
    """A core-only migrate from inside the layer: templates are snapshotted before the first step, the move does not fail.

    In a live project `migrate` runs the code of the layer being moved — after `git mv clacoto
    .clacoto/core` the templates are gone from the old path. You cannot catch this in the process:
    the module here is loaded from REPO and does not move, so the move runs as a subprocess.
    """
    import shutil
    root = tmp_path / 'live'
    root.mkdir()
    _git(root, 'init', '-q')
    _git(root, 'config', 'user.name', 't')
    _git(root, 'config', 'user.email', 't@t')
    (root / 'README.md').write_text('PYTHONPATH=clacoto python3 -m project_.project_tools\n',
                                    encoding='utf-8')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'start')
    layer = tmp_path / 'layer'
    layer.mkdir()
    shutil.copytree(REPO / 'src' / 'clacoto' / 'project', layer / 'project_')
    (layer / '.gitignore').write_text('__pycache__/\n*.pyc\n', encoding='utf-8')
    _git(layer, 'init', '-qb', 'main')
    _git(layer, 'add', '-A')
    _git(layer, 'commit', '-qm', 'the layer')
    _git(root, '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', str(layer), 'clacoto')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'the submodule')
    _git(root, '-c', 'protocol.file.allow=always', 'submodule', 'update', '--init', '-q')
    proc = subprocess.run([sys.executable, '-m', 'clacoto.project.project_tools', '--root', str(root),
                           'migrate', '--submodule', '--apply'], cwd=str(root),
                          env=dict(os.environ, PYTHONPATH=os.pathsep.join([str(REPO / 'src'), str(root / 'clacoto')]),
                                   PYTHONDONTWRITEBYTECODE='1'),
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not (root / CLACOTO_DIR / 'bin').exists()          # no entry point was created, none stayed
    assert 'class ClacotoFind' in (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'clacoto_' /
                                   'clacoto_find.py').read_text(encoding='utf-8')


def test_migrate_roots_fix_bumps_levels_and_shows_the_rest(tmp_path):
    """The moved .py files: a simple root form is reached with a link, the rest is a file:line for a person."""
    root = _skeleton(tmp_path / 'roots', CLACOTO_DIR)
    _write(root / CLACOTO_DIR / 'db_' / 'db_query.py', '''
        """Run a query against the database."""
        import os
        from pathlib import Path

        ROOT = Path(__file__).resolve().parents[2]
        HERE = Path(__file__).resolve().parent.parent
        OLD = os.path.dirname(os.path.dirname(__file__))
    ''')
    text, rc = project_tools_migrate(root, submodule=False, layout=True, apply=True)
    assert rc == 1, text                                          # there is something to check by hand
    body = (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'db_' / 'db_query.py').read_text(encoding='utf-8')
    assert 'Path(__file__).resolve().parents[3]' in body           # the path to the root — the same link
    assert 'Path(__file__).resolve().parent.parent.parent' in body
    assert 'OLD = os.path.dirname(os.path.dirname(__file__))' in body    # the complex form was left alone
    assert f'{CLACOTO_TOOLS_DIR}/db_/db_query.py:7 — the root is computed by no simple form' in text
    text, rc = project_tools_migrate(root, submodule=False, layout=True, apply=True)
    assert rc == 0 and 'nothing to move' in text                   # a repeat is empty


def test_migrate_pytest_pythonpath_moves_bare_token(tmp_path):
    """pytest-ini: a bare `.clacoto` in pythonpath becomes `.clacoto/tools`; a line's own root keeps its own."""
    root = _skeleton(tmp_path / 'ini3', CLACOTO_DIR)
    _write(root / 'pytest.ini', """
        [pytest]
        pythonpath = . .clacoto
        """)
    text, rc = project_tools_migrate(root, apply=True)
    assert rc == 0, text
    assert 'pythonpath = . .clacoto/tools' in (root / 'pytest.ini').read_text(encoding='utf-8')
    text, rc = project_tools_migrate(root, apply=True)
    assert rc == 0 and 'nothing to move' in text                    # the edit happens once


def test_migrate_conftest_list_gains_src_and_root_ref_moves(tmp_path):
    """conftest: a list item gains its `src` pair; a path in parentheses is rewritten; an assignment stays whole."""
    root = _skeleton(tmp_path / 'conf', CLACOTO_DIR)
    _write(root / 'conftest.py', f'''
        import sys
        from pathlib import Path

        ROOT = Path(__file__).resolve().parent
        TOOLS = (ROOT / '{CLACOTO_DIR}')
        KEEP = Path('{CLACOTO_DIR}')
        for _p in (ROOT / '{CLACOTO_DIR}', ROOT / 'py_modules'):
            if _p.is_dir() and str(_p) not in sys.path:
                sys.path.insert(0, str(_p))
    ''')
    text, rc = project_tools_migrate(root, submodule=False, layout=True, apply=True)
    assert rc == 0, text
    conf = (root / 'conftest.py').read_text(encoding='utf-8')
    assert "TOOLS = (ROOT / '.clacoto' / 'tools')" in conf             # a path in parentheses — the root rule
    assert "ROOT / '.clacoto', ROOT / '.clacoto' / 'tools', ROOT / 'py_modules'" in conf
    assert "KEEP = Path('.clacoto')" in conf                            # not a list item — untouched
    text, rc = project_tools_migrate(root, submodule=False, layout=True, apply=True)
    assert rc == 0 and 'nothing to move' in text                      # a repeat is empty


def test_migrate_edited_entry_warns_and_stays_byte_for_byte(tmp_path):
    """The layout part does not overwrite a hand-edited entry point: a warning, rc 1, the file intact."""
    root = _skeleton(tmp_path / 'ent', CLACOTO_DIR)
    entry = root / CLACOTO_ENTRY
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text(TEMPLATE_ENTRY.replace('$ROOT/.clacoto/tools:$ROOT/.clacoto', '$ROOT/.clacoto')
                     .replace('exec "$PY"', 'echo mine\nexec "$PY"'), encoding='utf-8')
    before = entry.read_bytes()
    text, rc = project_tools_migrate(root, submodule=False, layout=True, apply=True)
    assert rc == 1 and 'was edited by hand' in text
    assert f'{CLACOTO_TOOLS_DIR}' in text and 'PYTHONPATH' in text
    assert entry.read_bytes() == before                              # neither overwritten nor appended
    assert (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'hello_' / 'hello_world.py').is_file()
    assert 'hello_' not in entry.read_text(encoding='utf-8')         # and no edit went into it


# ----------------------------------------------------------------- scaffold


def test_init_creates_and_is_idempotent(tmp_path):
    root = tmp_path / 'proj'
    root.mkdir()
    (root / 'CLAUDE.md').write_text('\n\n'.join(('# Project', 'text')) + '\n', encoding='utf-8')
    first = dict(project_tools_init(root))
    assert first[f'{CLACOTO_DIR}/{CLACOTO_TOOLS_NAME}/clacoto_/clacoto_find.py'] == 'created'
    assert first['CLAUDE.md'] == 'appended'
    assert not (root / CLACOTO_DIR / 'bin').exists()   # the entry point is retired: the plugin puts `cct` on PATH
    find = (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'clacoto_' / 'clacoto_find.py').read_text(encoding='utf-8')
    assert 'class ClacotoFind(ToolFindProject)' in find
    assert first[f'{CLACOTO_DIR}/{CLACOTO_TOOLS_NAME}/clacoto_/__init__.py'] == 'created'   # the glue is in the package, not beside it
    assert (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'clacoto_' / '__init__.py').exists()
    assert ('${CLACOTO_PYTHON:-${PROJECT_AI_PYTHON:-}}'
            in (REPO / 'bin' / 'cct').read_text(encoding='utf-8'))   # the env chain is in the plugin's entry point
    assert 'CLACOTO_NAME' in (root / '.env.example').read_text(encoding='utf-8')
    assert '.venv' in (root / '.gitignore').read_text(encoding='utf-8')
    assert '.clacoto/.env' in (root / '.gitignore').read_text(encoding='utf-8')
    machine = root / CLACOTO_DIR / '.env'
    assert first[f'{CLACOTO_DIR}/.env'] == 'created'
    assert machine.is_file() and not machine.stat().st_mode & 0o077   # 0600 — secrets may live here
    # the registry fills the file: every key with its generic default, the name — the folder's.
    assert f'CLACOTO_NAME={root.name}' in machine.read_text(encoding='utf-8')

    second = dict(project_tools_init(root))
    assert second[f'{CLACOTO_DIR}/.env'] == 'skipped'
    assert set(second.values()) == {'skipped'}

    # a trimmed machine file: the next init returns only the missing keys, values it never edits
    machine.write_text('LLM_MODEL=mine\n', encoding='utf-8')
    third = dict(project_tools_init(root))
    added = third[f'{CLACOTO_DIR}/.env']
    assert added.startswith('updated: ') and 'LLM_MODEL' not in added.split(': ', 1)[1].split(', ')
    assert 'LLM_LARGE_API_URL' in added
    text = machine.read_text(encoding='utf-8')
    assert 'LLM_MODEL=mine' in text and f'CLACOTO_NAME={root.name}' in text   # the edit stays
    assert not machine.stat().st_mode & 0o077
    assert (root / 'CLAUDE.md').read_text(encoding='utf-8').count('## Tools') == 1
    assert (root / '.gitignore').read_text(encoding='utf-8').count('.env.local') == 1
    # our own is not overwritten: the person's edit stays
    (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'hello_' / 'hello_world.py').write_text('# an edit\n', encoding='utf-8')
    assert dict(project_tools_init(root))[f'{CLACOTO_DIR}/{CLACOTO_TOOLS_NAME}/hello_/hello_world.py'] == 'skipped'
    assert 'an edit' in (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'hello_' / 'hello_world.py').read_text(encoding='utf-8')


def test_init_keeps_legacy_entry_where_it_stands(tmp_path):
    """A project with the previous entry point: scaffold creates no new one — there are no entry points anymore."""
    root = _skeleton(tmp_path / 'proj', 'src')
    _entry(root, legacy=True)
    report = dict(project_tools_init(root))
    assert CLACOTO_ENTRY not in report
    assert not (root / CLACOTO_ENTRY).exists()
    assert (root / PROJECT_LEGACY_ENTRY).is_file()      # and the old one is untouched: migrate removes it


def test_init_namespace_glues_colliding_package(tmp_path):
    """A namespace collided with the layer's: the glue is in, a repeated edit is already skipped."""
    root = tmp_path / 'proj'
    (root / CLACOTO_DIR / 'text_').mkdir(parents=True)
    assert project_tools_init_namespace(root, 'text_') == (f'{CLACOTO_DIR}/text_/__init__.py', 'created')
    assert 'extend_path' in (root / CLACOTO_DIR / 'text_' / '__init__.py').read_text(encoding='utf-8')
    assert project_tools_init_namespace(root, 'text_') == (f'{CLACOTO_DIR}/text_/__init__.py', 'skipped')


def test_init_namespace_without_collision_touches_nothing(tmp_path):
    """No collision — the file might as well not exist: the edit is out of it."""
    root = tmp_path / 'proj'
    (root / CLACOTO_DIR / 'shop_').mkdir(parents=True)
    assert project_tools_init_namespace(root, 'shop_') == (f'{CLACOTO_DIR}/shop_/__init__.py', 'skipped')
    assert not (root / CLACOTO_DIR / 'shop_' / '__init__.py').exists()


def test_init_namespace_appends_to_filled_init(tmp_path):
    """Foreign code in the glue gets an append only; the content stays byte for byte."""
    root = tmp_path / 'proj'
    (root / CLACOTO_DIR / 'text_').mkdir(parents=True)
    (root / CLACOTO_DIR / 'text_' / '__init__.py').write_text('import os\n', encoding='utf-8')
    assert project_tools_init_namespace(root, 'text_')[1] == 'appended'
    text = (root / CLACOTO_DIR / 'text_' / '__init__.py').read_text(encoding='utf-8')
    assert text.startswith('import os\n') and 'extend_path' in text


def test_init_namespace_needs_a_checkout_not_a_wheel(tmp_path, monkeypatch):
    """A wheel install ships no clacoto_tools.path.py: the glue says so instead of a bare ImportError."""
    monkeypatch.setitem(sys.modules, 'clacoto_tools.path', None)
    with pytest.raises(ImportError, match='needs a clacoto checkout'):
        project_tools_init_namespace(tmp_path / 'proj', 'config_')


def test_init_scans_existing_namespaces(tmp_path):
    """`init` finds the colliding packages in the tools directory itself — no need to hunt them by hand."""
    root = tmp_path / 'proj'
    (root / CLACOTO_DIR / 'text_').mkdir(parents=True)
    report = dict(project_tools_init(root))
    assert report[f'{CLACOTO_DIR}/text_/__init__.py'] == 'created'
    assert f'{CLACOTO_DIR}/{CLACOTO_TOOLS_NAME}/hello_/__init__.py' in report     # hello_ was made by scaffold, not by glue
    assert 'extend_path' not in (root / CLACOTO_DIR / CLACOTO_TOOLS_NAME / 'hello_' / '__init__.py').read_text(encoding='utf-8')


def test_namespace_glue_makes_both_halves_importable(tmp_path):
    """The glue's mechanics: the tools directory first — both our modules and the layer's import as one package."""
    root = tmp_path / 'proj'
    (root / CLACOTO_DIR / 'text_').mkdir(parents=True)
    (root / CLACOTO_DIR / 'text_' / 'text_own.py').write_text('VALUE = "ours"\n', encoding='utf-8')
    project_tools_init_namespace(root, 'text_')
    code = ('import text_.text_own, text_.text_cyrillic;'
            'print(text_.text_own.VALUE, text_.text_cyrillic.__name__)')
    done = subprocess.run(
        [sys.executable, '-c', code],
        env={'PYTHONPATH': f'{root / CLACOTO_DIR}{os.pathsep}{REPO}', 'HOME': str(tmp_path)},
        capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert 'ours' in done.stdout and 'clacoto_tools.text_.text_cyrillic' in done.stdout


def test_init_bin_end_to_end(tmp_path):
    root = tmp_path / 'proj'
    project_tools_init(root)
    (root / 'clacoto').symlink_to(REPO)
    env = _subprocess_env(root, tmp_path)

    def run(*args):
        # the project's entry point is retired: the same set of commands — through the plugin's `cct`
        return subprocess.run([str(REPO / 'bin' / 'cct'), *args], cwd=str(root),
                              capture_output=True, text=True, env=env, timeout=120)

    listing = run('list')
    assert listing.returncode == 0 and 'hello_world' in listing.stdout
    assert 'run: cct hello_world' in listing.stdout
    greet = run('hello_world', 'Ann')
    assert greet.returncode == 0 and 'Hello, Ann!' in greet.stdout
    wrong = run('hello_word')
    assert wrong.returncode == 2 and 'did you mean' in wrong.stderr
    # the layer's full name works through the same entry point
    layer = run('clacoto_tools.text_.text_cyrillic', 'Привет')
    assert layer.returncode == 0
    # the journal signs with the directory's name — the entry point name does not depend on the project
    usage = run('usage')
    assert usage.returncode == 0 and 'hello_world' in usage.stdout


def test_legacy_entry_end_to_end(tmp_path):
    """The old `bin/project_ai` works before the move: the previous depth and PYTHONPATH — and everything is alive."""
    root = _legacy(tmp_path)
    done = subprocess.run([str(root / PROJECT_LEGACY_ENTRY), 'hello_world', 'Ann'],
                          capture_output=True, text=True,
                          env=_subprocess_env(root, tmp_path), timeout=120)
    assert done.returncode == 0 and 'Hello, Ann!' in done.stdout, done.stderr


# ------------------------------------------------------------- CLAUDE.md: the layer's section

NL = '\n'   # a newline as its own token: `\n` glued to a word, tool_typo reads it as a collision


def test_claude_state_after_fresh_init_is_current(tmp_path):
    from clacoto.project.project_tools import project_tools_claude_state
    root = tmp_path / 'proj'
    root.mkdir()
    assert project_tools_claude_state(root) == (False, False)   # no file — no section
    project_tools_init(root)
    assert project_tools_claude_state(root) == (True, True)     # a fresh section is current


def test_claude_state_names_outdated_text(tmp_path):
    from clacoto.project.project_tools import (PROJECT_TOOLS_CLAUDE_BEGIN, PROJECT_TOOLS_CLAUDE_END,
                                        project_tools_claude_state)
    root = tmp_path / 'proj'
    root.mkdir()
    project_tools_init(root)
    file = root / 'CLAUDE.md'
    text = file.read_text(encoding='utf-8')
    start, end = text.index(PROJECT_TOOLS_CLAUDE_BEGIN), text.index(PROJECT_TOOLS_CLAUDE_END)
    file.write_text(text[:start] + PROJECT_TOOLS_CLAUDE_BEGIN + NL + NL + 'old words'
                    + NL + NL + text[end:], encoding='utf-8')
    assert project_tools_claude_state(root) == (True, False)    # there is one, but it is stale


def test_init_replaces_stale_section_between_markers(tmp_path):
    """The layer between the markers is touched, the project's text is not: outside them the file stays byte for byte."""
    from clacoto.project.project_tools import PROJECT_TOOLS_CLAUDE_BEGIN, PROJECT_TOOLS_CLAUDE_END
    root = tmp_path / 'proj'
    root.mkdir()
    head = '# The Daisy project' + NL + NL + 'Our own preface.' + NL + NL
    tail = NL + NL + '## Project rules' + NL + NL + 'Do not touch production.' + NL
    (root / 'CLAUDE.md').write_text(head + PROJECT_TOOLS_CLAUDE_BEGIN + NL + NL + 'old text'
                                    + NL + NL + PROJECT_TOOLS_CLAUDE_END + tail, encoding='utf-8')
    assert dict(project_tools_init(root))['CLAUDE.md'] == 'replaced'
    have = (root / 'CLAUDE.md').read_text(encoding='utf-8')
    assert 'old text' not in have and 'Tools' in have
    assert have.startswith(head) and have.endswith(tail)       # the project's text — byte for byte
    assert have.count(PROJECT_TOOLS_CLAUDE_BEGIN) == 1
    assert dict(project_tools_init(root))['CLAUDE.md'] == 'skipped'   # a repeat — not a byte


def test_init_replaces_legacy_markerless_section(tmp_path):
    """A section from before the markers: found by its heading, replaced up to the next `## `, the rest is alive."""
    root = tmp_path / 'proj'
    root.mkdir()
    (root / 'CLAUDE.md').write_text(
        '# The project' + NL + NL + '## Инструменты: сначала поиск' + NL + NL + 'old layer words'
        + NL + NL + '## Our own' + NL + NL + 'leave the rest alone' + NL, encoding='utf-8')
    assert dict(project_tools_init(root))['CLAUDE.md'] == 'replaced'
    have = (root / 'CLAUDE.md').read_text(encoding='utf-8')
    assert 'old layer words' not in have
    assert '# The project' in have and '## Our own' + NL + NL + 'leave the rest alone' in have
    assert have.count('## Tools') == 1                         # a replacement, not a duplicate


def test_init_replaces_legacy_section_at_file_end(tmp_path):
    """An old section at the end of the file (no next chapter) — it is replaced too, no tail is left."""
    root = tmp_path / 'proj'
    root.mkdir()
    (root / 'CLAUDE.md').write_text('# The project' + NL + NL + '## Инструменты: сначала поиск'
                                    + NL + NL + 'the old one' + NL, encoding='utf-8')
    assert dict(project_tools_init(root))['CLAUDE.md'] == 'replaced'
    assert 'the old one' not in (root / 'CLAUDE.md').read_text(encoding='utf-8')


# --------------------------------------------------------------- scaffold: env and conftest


def test_init_layers_env_example_when_root_one_taken(tmp_path):
    """A Laravel plot: the root `.env.example` is taken by the project — the layer's key example goes to `.clacoto/`."""
    root = tmp_path / 'proj'
    root.mkdir()
    (root / '.env.example').write_text('APP_KEY=\nDB_PASSWORD="a secret in quotes"\n', encoding='utf-8')
    before = (root / '.env.example').read_bytes()
    report = dict(project_tools_init(root))
    assert report['.env.example'] == 'skipped'
    assert (root / '.env.example').read_bytes() == before       # a foreign file — byte for byte
    layered = (root / CLACOTO_DIR / '.env.example').read_text(encoding='utf-8')
    assert 'CLACOTO_NAME' in layered                        # the layer's keys are under .clacoto/


def test_conftest_ignores_the_layer_dir(tmp_path):
    """pytest from the project root does not collect the submodule's tests: `collect_ignore` in conftest."""
    root = tmp_path / 'proj'
    root.mkdir()
    project_tools_init(root)
    have = (root / 'conftest.py').read_text(encoding='utf-8')
    assert "collect_ignore = ['.clacoto/core', 'clacoto', 'py_modules']" in have


def test_migrate_testpaths_keeps_tests_and_adds_tools(tmp_path):
    """pytest `testpaths` after the move: `tests` stays (it does hold tests), topics are added.

    The live plot: the topics with tests moved to `.clacoto/tools/`, the project's tests stayed
    in `tests/`. A pytest-ini the move did not touch collects only `tests` — the topics' tests
    silently stop taking part in the run.
    """
    root = _legacy(tmp_path, git=True)
    _write(root / 'pytest.ini', """
        [pytest]
        python_files = *_test.py
        testpaths = tests
    """)
    _write(root / 'tests' / 'smoke_test.py', 'def test_smoke():\n    assert True\n')
    _write(root / 'src' / 'hello_' / 'hello_helper_test.py', 'def test_helper():\n    assert True\n')

    text, rc = project_tools_migrate(root, submodule=False, layout=True, from_src=True, apply=True)
    assert rc == 0, text
    ini = (root / 'pytest.ini').read_text(encoding='utf-8')
    assert f'testpaths = tests {CLACOTO_TOOLS_DIR}' in ini
    assert f'{CLACOTO_DIR}/hello_' not in ini               # a topic's path is a directory, not a topic

    text, rc = project_tools_migrate(root, submodule=False, layout=True, from_src=True,
                                     apply=True)
    assert rc == 0 and 'nothing to move' in text
    assert f'testpaths = tests {CLACOTO_TOOLS_DIR}' in (root / 'pytest.ini').read_text(encoding='utf-8')


def test_migrate_testpaths_pyproject_drops_empty_tests(tmp_path):
    """`testpaths` in pyproject: an empty `tests` leaves the list, the tools directory comes."""
    root = _legacy(tmp_path, git=True)
    _write(root / 'pyproject.toml', '''
        [project]
        name = "acme"

        [tool.pytest.ini_options]
        testpaths = ["tests"]
    ''')
    _write(root / 'src' / 'hello_' / 'hello_helper_test.py', 'def test_helper():\n    assert True\n')

    text, rc = project_tools_migrate(root, submodule=False, layout=True, from_src=True, apply=True)
    assert rc == 0, text
    toml = (root / 'pyproject.toml').read_text(encoding='utf-8')
    assert f'testpaths = ["{CLACOTO_TOOLS_DIR}"]' in toml        # tests is empty — we do not keep it
    assert '[tool.pytest.ini_options]' in toml and '[project]' in toml


def test_migrate_testpaths_without_tests_token_is_untouched(tmp_path):
    """A foreign `testpaths` (not about the layout) — edited by appending the directory only, foreign addresses stay."""
    root = _legacy(tmp_path, git=True)
    _write(root / 'setup.cfg', '''
        [flake8]
        max-line-length = 120

        [tool:pytest]
        testpaths = packages/core/tests
    ''')
    _write(root / 'src' / 'hello_' / 'hello_helper_test.py', 'def test_helper():\n    assert True\n')
    (root / 'packages' / 'core' / 'tests').mkdir(parents=True)
    _write(root / 'packages' / 'core' / 'tests' / 'core_test.py', 'def test_core():\n    assert True\n')

    text, rc = project_tools_migrate(root, submodule=False, layout=True, from_src=True, apply=True)
    assert rc == 0, text
    cfg = (root / 'setup.cfg').read_text(encoding='utf-8')
    assert f'testpaths = packages/core/tests {CLACOTO_TOOLS_DIR}' in cfg
    assert 'max-line-length' in cfg


def test_init_namespace_without_a_checkout_raises(tmp_path, monkeypatch):
    """A wheel install has no layer tree to stitch: the operation says so instead of climbing
    into `lib/pythonX`."""
    from clacoto.project import project_files as files
    from clacoto.project import project_tools as pt
    monkeypatch.setattr(files, 'config_root_layer_checkout', lambda path=None: None)
    with pytest.raises(ImportError, match='checkout'):
        pt.project_tools_init_namespace(tmp_path, 'db_')   # the door answers, the leaf works


def test_setup_cmd_missing_dependency_in_a_wheel_names_the_extra(tmp_path, monkeypatch, capsys):
    from clacoto.project import project_tools as pt
    monkeypatch.setitem(sys.modules, 'clacoto.project.project_setup', None)   # the import fails
    monkeypatch.setattr(pt, 'config_root_layer_checkout', lambda path=None: None)
    assert pt._project_tools_setup_cmd(tmp_path, []) == 1
    err = capsys.readouterr().err
    assert 'clacoto[tools]' in err and 'requirements-tools.txt' not in err


def test_setup_cmd_missing_dependency_in_a_checkout_names_the_file(tmp_path, monkeypatch, capsys):
    from clacoto.project import project_tools as pt
    monkeypatch.setitem(sys.modules, 'clacoto.project.project_setup', None)   # the import fails
    assert pt._project_tools_setup_cmd(tmp_path, []) == 1
    assert 'requirements-tools.txt' in capsys.readouterr().err


def test_project_tools_run_crash_writes_the_error_into_the_journal(tmp_path, monkeypatch, capsys):
    """A 70 run writes `error` with the exception's class, masked text and own frame."""
    calls = _run_capture(monkeypatch)
    name = _run_module(tmp_path, monkeypatch,
                       'raise ValueError("bad token=abc123 thing")\n')
    assert project_tools_run(name, [], 'demo') == 70
    assert len(calls) == 1
    kind, project, fields = calls[0]
    assert (kind, project, fields['name'], fields['rc']) == ('run', 'demo', name, 70)
    error = fields['error']
    assert error['type'] == 'ValueError'
    assert error['text'] == 'bad token=*** thing'
    assert error['where'].endswith(f'{name.rsplit(".", 1)[-1]}.py:1')
    assert str(tmp_path) not in error['where']
    assert fields['args'] == ''
    assert 'Traceback' in capsys.readouterr().err


def test_a_failed_run_keeps_masked_arguments_and_success_keeps_nothing_new(tmp_path, monkeypatch):
    """rc != 0 writes `args` as one masked line; rc 0 writes no new field."""
    calls = _run_capture(monkeypatch)
    name = _run_module(tmp_path, monkeypatch, 'raise SystemExit(2)\n')
    assert project_tools_run(name, ['--password', 'hunter2', '-p', 'pw123',
                                    'https://user:pw@example.com/x?q=1',
                                    str(Path.home() / 'secret')], 'demo') == 2
    fields = calls[0][2]
    assert 'args' in fields and 'error' not in fields
    for gone in ('hunter2', 'pw123', 'user:pw', str(Path.home())):
        assert gone not in fields['args']
    assert '--password ***' in fields['args'] and '-p ***' in fields['args']
    assert '~/secret' in fields['args']
    calls.clear()
    name = _run_module(tmp_path, monkeypatch, 'print("ok")\n')
    assert project_tools_run(name, ['--password', 'hunter2'], 'demo') == 0
    assert 'args' not in calls[0][2]


def test_project_tools_run_success_and_refusal_write_no_error(tmp_path, monkeypatch):
    """A normal run and an ordinary non-zero exit get no `error` field at all."""
    calls = _run_capture(monkeypatch)
    assert project_tools_run(_run_module(tmp_path, monkeypatch, 'print("ok")\n'), [], 'demo') == 0
    assert project_tools_run(
        _run_module(tmp_path, monkeypatch, 'raise SystemExit(1)\n'), [], 'demo') == 1
    assert len(calls) == 2
    assert 'error' not in calls[0][2] and 'error' not in calls[1][2]
    assert 'args' not in calls[0][2] and 'args' in calls[1][2]


def test_project_tools_run_crash_without_a_kept_error_still_logs(tmp_path, monkeypatch):
    """If the runner kept no error, the run still logs — just without the field."""
    import clacoto.tool_.tool_run as tr
    monkeypatch.setattr(tr, 'tool_run_last_error', lambda: (_ for _ in ()).throw(RuntimeError('lost')))
    calls = _run_capture(monkeypatch)
    assert project_tools_run(_run_module(tmp_path, monkeypatch, 'raise KeyError("boom")\n'),
                             [], 'demo') == 70
    assert len(calls) == 1 and 'error' not in calls[0][2]

@pytest.fixture(autouse=True)
def _clean_project_name():
    """`project_tools_main` writes `CLACOTO_NAME` into the process environment directly.

    `monkeypatch.delenv` remembers nothing when the variable is absent — and would not undo the
    dispatcher's edit either: tests would poison someone else's checks with the `acme` label.
    """
    old = os.environ.pop(PROJECT_TOOLS_NAME_ENV, None)
    old_twin = os.environ.pop('PROJECT_AI_NAME', None)
    yield
    os.environ.pop(PROJECT_TOOLS_NAME_ENV, None)
    os.environ.pop('PROJECT_AI_NAME', None)
    for key, value in ((PROJECT_TOOLS_NAME_ENV, old), ('PROJECT_AI_NAME', old_twin)):
        if value is not None:
            os.environ[key] = value


def _project(tmp_path, name='acme'):
    """A root of the new layout: `.clacoto/hello_/hello_world.py` and `clacoto` to this repository."""
    root = _skeleton(tmp_path / name, CLACOTO_DIR)
    (root / 'clacoto').symlink_to(REPO)
    return root


def _legacy(tmp_path, name='old', git: bool = False):
    """The same project in the inherited layout: `src/` plus the `bin/project_ai` entry of the old template."""
    root = _skeleton(tmp_path / name, 'src')
    (root / 'clacoto').symlink_to(REPO)
    _entry(root, legacy=True)
    _write(root / 'conftest.py', f'''
        import sys
        from pathlib import Path

        ROOT = Path(__file__).resolve().parent
        for _p in (ROOT / 'src', ROOT / 'clacoto'):
            if _p.is_dir() and str(_p) not in sys.path:
                sys.path.insert(0, str(_p))
    ''')
    _write(root / 'src' / 'clacoto_' / 'clacoto_find.py', '''
        from pathlib import Path

        from project_.project_tools import project_tools_local_find, project_tools_index
        from clacoto.tool_.tool_find_project import ToolFindProject, tool_find_project_main

        ROOT = Path(__file__).resolve().parents[4]


        class ClacotoFind(ToolFindProject):
            """The stand-in project's search: its own roots, without the layer."""

            def roots(self):
                return [ROOT / 'src']


        if __name__ == '__main__':
            tool_find_project_main(ClacotoFind)
    ''')
    if git:
        for cmd in (['init', '-q'], ['-c', 'user.name=t', '-c', 'user.email=t@t', 'add', '-A'],
                    ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'start']):
            subprocess.run(['git', *cmd], cwd=str(root), check=True, capture_output=True)
    return root


def _skeleton(root, tools_dir):
    """A root with `hello_/hello_world.py` under the chosen tools directory."""
    (root / tools_dir / 'hello_').mkdir(parents=True)
    (root / tools_dir / 'hello_' / '__init__.py').write_text('', encoding='utf-8')
    _write(root / tools_dir / 'hello_' / 'hello_world.py', '''
        """Greet a person and pick the language by name — a sample tool."""
        import sys


        def hello_world_greet(name):
            """Greets a person by name — the words do not matter."""
            return f'Hello, {name}!'


        if __name__ == '__main__':
            print(hello_world_greet(sys.argv[1] if len(sys.argv) > 1 else 'world'))
    ''')
    return root


def _entry(root, legacy: bool = False):
    """The template's entry point: in the new place as is, in the old one the previous depth and PYTHONPATH."""
    text = TEMPLATE_ENTRY
    rel = CLACOTO_ENTRY
    if legacy:
        # the previous entry point of the AI era: depth from bin/ and PYTHONPATH with the old roots
        import re as _re
        text = (text.replace('/../..', '/..')
                .replace('export PYTHONPATH="$ROOT/.clacoto/src:$ROOT/.clacoto:'
                         '$ROOT/.clacoto/core:$ROOT/project_ai:$ROOT/src:$ROOT/clacoto:'
                         '$ROOT/py_modules${PYTHONPATH:+:$PYTHONPATH}"',
                         'export PYTHONPATH="$ROOT/src:$ROOT/clacoto${PYTHONPATH:+:$PYTHONPATH}"'))
        rel = PROJECT_LEGACY_ENTRY
    file = root / rel
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding='utf-8')
    file.chmod(0o755)
    return file


def _write(file, text):
    from textwrap import dedent
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(dedent(text).lstrip('\n'), encoding='utf-8')


def _run_root(root, argv, env=None):
    """`project_tools_main` on behalf of a root: PYTHONPATH — the tool roots plus the layer."""
    old = list(sys.path)
    sys.path[:] = [str(root / CLACOTO_DIR), str(root / 'src'), str(root / 'clacoto'), *old]
    try:
        return project_tools_main(['--root', str(root), *argv])
    finally:
        sys.path[:] = old


def _subprocess_env(root, tmp_path):
    return {'HOME': str(tmp_path / 'home'), 'PATH': '/usr/bin:/bin',
            'CLACOTO_PYTHON': sys.executable}


def _queue_project(tmp_path):
    """A project whose module docstrings are English: a queue tool the Russian query must find."""
    root = _project(tmp_path)
    _write(root / CLACOTO_DIR / 'queue_' / 'queue_unstick.py', '''
        """Unstick a hung queue and resume the stuck consumers.

        Search: hung queue, stuck queue consumers.

            cct queue_unstick
        """
        import sys


        if __name__ == '__main__':
            print(sys.argv)
    ''')
    return root


def _content_rec(name, summary, search='', package='demo_'):
    """A synthetic inventory record for the content check: no disk, no real project files."""
    return {'package': package, 'name': name, 'module': f'{package}.{name}',
            'path': f'/synthetic/{package}/{name}.py', 'summary': summary,
            'search': search, 'runnable': True, 'broken': False}


def _substring_project(tmp_path):
    """A project whose module names only contain the query word as a substring: `dashboard`
    holds `board`, `apple_pay` holds `pay`. None of them has a function docstring, so the
    shared layer does not index them — only the local index sees them."""
    root = _project(tmp_path)
    for name, doc in (('dashboard', 'The staging dashboard overview.'),
                      ('dashboard_shot', 'Screenshot of the staging dashboard.'),
                      ('dashboard_gql', 'Query the staging dashboard data.')):
        _write(root / CLACOTO_DIR / 'dash_' / f'{name}.py', f'''
            """{doc}

                cct {name}
            """
            if __name__ == '__main__':
                pass
        ''')
    _write(root / CLACOTO_DIR / 'pay_' / 'apple_pay.py', '''
        """Apple Pay checkout.

            cct apple_pay
        """
        if __name__ == '__main__':
            pass
    ''')
    _write(root / CLACOTO_DIR / 'page_' / 'page_run.py', '''
        """Run a page and report the payment result.

            cct page_run
        """
        if __name__ == '__main__':
            pass
    ''')
    return root


def _weak_journal(tmp_path):
    """A synthetic machine journal: weak searches of two projects about the sample tool's topic.

    The queries are on-topic to the project inventory (greet / person / name) so the topic check
    keeps the missing-tool cluster; a foreign-topic query is noise the decisions report drops.
    The timestamps sit near now so the active decisions stay inside the 30-day archive window."""
    journal = tmp_path / 'usage.jsonl'
    base = int(time.time()) - 1000
    lines = [{'t': base, 'kind': 'find', 'project': 'acme', 'session': 's1',
              'cwd': str(tmp_path / 'acme'),
              'query': 'greet a person by name', 'hits': [], 'n': 0, 'best': 0.0, 'weak': True},
             {'t': base + 100, 'kind': 'find', 'project': 'acme', 'session': 's2',
              'cwd': str(tmp_path / 'acme'),
              'query': 'greet a person', 'hits': [], 'n': 0, 'best': 0.1, 'weak': True},
             {'t': base + 200, 'kind': 'find', 'project': 'other', 'session': 's3',
              'cwd': str(tmp_path / 'other'),
              'query': 'greet a person by name', 'hits': [], 'n': 0, 'best': 0.0, 'weak': True}]
    journal.write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in lines), encoding='utf-8')
    return journal


def _consumer(tmp_path, name='cons', where='py_modules'):
    """A consumer project: a git repository with the layer's submodule under the old `py_modules/`.

    Without the `clacoto` symlink from `_legacy`: there the symlink is the layer's future folder,
    while in this plot migrate moves it itself, and the collision would have been fictitious.
    """
    root = tmp_path / name
    root.mkdir()
    _git(root, 'init', '-q')
    _git(root, 'config', 'user.name', 't')
    _git(root, 'config', 'user.email', 't@t')
    (root / 'README.md').write_text('PYTHONPATH=py_modules python3 -m project_.project_tools\n',
                                    encoding='utf-8')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'start')
    sub = tmp_path / 'layer_remote'
    sub.mkdir()
    _git(sub, 'init', '-qb', 'main')
    (sub / 'project_').mkdir()
    (sub / 'project_' / 'project_.py').write_text('# the layer\n', encoding='utf-8')
    _git(sub, 'add', '-A')
    _git(sub, 'commit', '-qm', 'the layer')
    _git(root, '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', str(sub),
         where)
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'the submodule')
    _git(root, '-c', 'protocol.file.allow=always', 'submodule', 'update', '--init', '-q')
    return root


def _consumer_clacoto(tmp_path):
    """A project of the canonical layout: the submodule in `clacoto/`, container paths `/app/clacoto`."""
    root = _consumer(tmp_path, where='clacoto')
    (root / '.claude').mkdir()
    (root / '.claude' / 'docs-common').symlink_to('../clacoto/project_')
    (root / 'migrations').mkdir()
    (root / 'migrations' / '1.sql').write_text('-- clacoto/x.py\n', encoding='utf-8')
    (root / '.clacoto' / 'bin').mkdir(parents=True)      # the old layout's entry point: the layer in clacoto/
    (root / '.clacoto' / 'bin' / 'cct').write_text('PYTHONPATH="$ROOT/clacoto"\n', encoding='utf-8')
    (root / 'docker-compose.yml').write_text(
        'services:\n  app:\n    volumes:\n      - ./clacoto:/app/clacoto\n'
        '    environment:\n      - PYTHONPATH=/app/clacoto:$PYTHONPATH\n', encoding='utf-8')
    _git(root, 'add', '-A')
    _git(root, 'commit', '-qm', 'compose')
    return root


def _git(root, *args):
    subprocess.run(['git', *args], cwd=str(root), check=True, capture_output=True)


def _claude_body() -> str:
    """The current text of the layer's section — as init lays it down, with no edit by the test."""
    from clacoto.project.project_tools import _project_tools_template
    return _project_tools_template('claude_section.md.tmpl').read_text(encoding='utf-8').rstrip('\n')


def _run_module(tmp_path, monkeypatch, body):
    """A file of its own for each case: bodies equal in size within one second share a .pyc."""
    pkg = tmp_path / 'zz_'
    pkg.mkdir(exist_ok=True)
    name = f'zz_mod{len(list(pkg.glob("zz_mod*.py")))}'
    (pkg / f'{name}.py').write_text(body)
    monkeypatch.syspath_prepend(str(tmp_path))
    return f'zz_.{name}'


def _run_capture(monkeypatch):
    """The journal writer as a list of (kind, project, fields) — no real journal file."""
    calls = []

    def log(kind, project, path='', **fields):
        calls.append((kind, project, fields))
        return True

    monkeypatch.setattr('clacoto.tool_.tool_usage.tool_usage_log', log)
    return calls
