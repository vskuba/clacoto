"""Tests for `clacoto_alias`: the one deprecated-alias registry — rows, lookup, warn, docs, sites.

The registry records every old name the layer still answers to, derives the env rows from
`config_env.replaces` and the package renames from `clacoto_path` by reference, warns once at the
reader seams, generates the docs page, and scans the tree for alias sites. These tests pin the
record shape, the lookup folding, the warn-once valve, the docs drift, and the site scan.
"""
import datetime
import re
import types
from pathlib import Path

import clacoto_tools.path
from clacoto.clacoto import clacoto_alias as ca
from clacoto.clacoto.clacoto_alias import (CLACOTO_ALIASES, CLACOTO_ALIAS_BY_OLD,
                                           CLACOTO_ALIAS_KINDS, DeprecatedAlias,
                                           clacoto_alias_expired, clacoto_alias_of,
                                           clacoto_alias_page, clacoto_alias_page_drift,
                                           clacoto_alias_rows, clacoto_alias_sites,
                                           clacoto_alias_warn)

_ISO = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def test_module_alias_folds_old_gate_addresses():
    """Old statistics addresses fold to the new stems: the `gate` folder and the old
    `claude_hook_gate_*` / `claude_gate_*` stems both land on `claude_hook_*`, and the
    policy module on `claude_hook_policy` — in both fold tables. The tools fold is
    loaded by file: the `clacoto_tools` package may already be loaded from the main
    checkout, this worktree's file is the one under test."""
    import importlib.util

    from clacoto.clacoto.clacoto_alias_path import clacoto_alias_path_module_alias

    tools_file = (Path(__file__).resolve().parents[3]
                  / 'clacoto-tools' / 'clacoto_tools' / 'path.py')
    spec = importlib.util.spec_from_file_location('clacoto_tools_path_worktree', tools_file)
    tools_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tools_module)
    clacoto_path_module_alias = tools_module.clacoto_path_module_alias

    for fold in (clacoto_alias_path_module_alias, clacoto_path_module_alias):
        assert fold('clacoto.hook_.claude_hook.gate.claude_hook_gate_deploy') == \
            'claude_hook.claude_hook_deploy'
        assert fold('clacoto.hook_.claude_hook.gate.claude_gate_find_first') == \
            'claude_hook.claude_hook_find_first'
        assert fold('clacoto.hook_.claude_hook.gate.claude_hook_gate') == \
            'claude_hook.claude_hook_policy'
        assert fold('claude_.hook.gate.claude_gate_tool_shadow') == \
            'claude_hook.claude_hook_tool_shadow'
        assert fold('claude_hook.claude_hook_deploy') == 'claude_hook.claude_hook_deploy'


def test_every_row_has_a_valid_shape():
    """Each row names a kind, a place, an ISO since date, and an ISO-or-empty remove_after."""
    for row in clacoto_alias_rows():
        assert row.kind in CLACOTO_ALIAS_KINDS, row
        assert row.old and row.new and row.where, row
        assert _ISO.match(row.since), row
        assert row.remove_after == '' or _ISO.match(row.remove_after), row


def test_by_old_covers_the_static_tuple():
    """The static index answers for every static row, once per old name."""
    assert set(CLACOTO_ALIAS_BY_OLD) == {row.old for row in CLACOTO_ALIASES}
    assert all(CLACOTO_ALIAS_BY_OLD[row.old] == row for row in CLACOTO_ALIASES)


def test_of_finds_a_function_alias():
    """A bare old function name answers with its row."""
    row = clacoto_alias_of('project_root')
    assert row is not None and row.new == 'config_root_project_root'
    assert row.kind == 'function'


def test_of_folds_a_module_address():
    """A module address answers short or with the clacoto. prefix, whole or by its dotted head."""
    assert clacoto_alias_of('email_.email_').new == 'email_.email_address'
    assert clacoto_alias_of('clacoto_tools.email_.email_').new == 'email_.email_address'
    assert clacoto_alias_of('project_.project_tools').old == 'project_'      # package head
    assert clacoto_alias_of('project_.project_').new == 'project.project'    # namesake module
    assert clacoto_alias_of('claude_.hook.gate.x').old == 'claude_.hook'     # former address


def test_of_matches_env_exact_family_and_shape():
    """An env key answers exact, by its family, and by the machine shape."""
    assert clacoto_alias_of('PROJECT_AI_NAME').new == 'CLACOTO_NAME'
    assert clacoto_alias_of('PROJECT_AI_FOO').old == 'PROJECT_AI_*'
    assert clacoto_alias_of('XX9_LARGE_API_URL').kind == 'env-var'
    assert clacoto_alias_of('LLM_LARGE_API_URL') is None                     # a live name, not an alias


def test_of_matches_a_hook_family():
    """A gate stem under the old hook name answers the hook family row."""
    row = clacoto_alias_of('clacoto.hook_.claude_hook.gate.claude_gate_design_review')
    assert row is not None and row.kind == 'hook'


def test_of_returns_none_for_an_unknown_name():
    """A name that is not a registered alias gives None."""
    assert clacoto_alias_of('no_such_name_xyz') is None
    assert clacoto_alias_of('config_root_project_root') is None              # the new name is live


def test_of_kind_filter():
    """The kind argument restricts the match to rows of that kind."""
    assert clacoto_alias_of('project_root', kind='function') is not None
    assert clacoto_alias_of('project_root', kind='module') is None


def test_env_rows_are_derived_from_config_env_replaces():
    """The env rows come from config_env.replaces — the rename is registered there, not copied."""
    env = {row.old: row for row in clacoto_alias_rows(kind='env-var')}
    assert 'PROJECT_AI_NAME' in env and env['PROJECT_AI_NAME'].new == 'CLACOTO_NAME'
    assert 'PROJECT_AI_*' in env and env['PROJECT_AI_*'].new == 'CLACOTO_*'
    assert 'CLACOTO_PLUGIN_PYTHON' in env
    # the static tuple carries no env row — it is derived, never a second copy
    assert all(row.kind != 'env-var' for row in CLACOTO_ALIASES)


def test_path_rows_are_derived_by_reference(monkeypatch):
    """The package rows follow the live CLACOTO_PATH_RENAMED table — a change there shows here."""
    live = dict(clacoto_tools.path.CLACOTO_PATH_RENAMED)
    assert live, 'the bootstrap rename table is empty'
    olds = {row.old for row in clacoto_alias_rows(kind='module')}
    for old in live:
        assert old in olds, old                                            # every live head derived
    monkeypatch.setitem(clacoto_tools.path.CLACOTO_PATH_RENAMED, 'demo_', 'demo')
    after = {row.old for row in clacoto_alias_rows(kind='module')}
    assert 'demo_' in after                                                  # derived, not copied
    assert clacoto_alias_of('demo_.demo_x').old == 'demo_'


def test_rows_kind_filter():
    """rows(kind) returns only that kind; the full set is larger than any one kind."""
    funcs = clacoto_alias_rows(kind='function')
    assert funcs and all(row.kind == 'function' for row in funcs)
    assert len(clacoto_alias_rows()) > len(funcs)


def test_warn_speaks_once_per_old_name(monkeypatch, capsys):
    """The warning is one stderr line per old name per process; a second call is silent."""
    monkeypatch.setenv('CLACOTO_ALIAS_WARN', '1')
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    ca._clacoto_alias_warn_reset()
    clacoto_alias_warn('project_root', 'config_root_project_root', 'function')
    clacoto_alias_warn('project_root', 'config_root_project_root', 'function')
    err = capsys.readouterr().err
    assert err.count('deprecated: project_root -> config_root_project_root') == 1
    assert 'function' in err


def test_warn_carries_the_removal_date(monkeypatch, capsys):
    """A row with a remove_after speaks the date; the lookup supplies new and kind when omitted.

    The row is the test's own, not one borrowed from the registry: which rows carry a date is
    the registry's business (a removal wave changes that set), the line's shape is not.
    """
    sample = DeprecatedAlias('note_book_old_run', 'note_book_run', 'function',
                             'tool_/tool_find.py:1', '2026-12-19', '2027-01-15')
    monkeypatch.setenv('CLACOTO_ALIAS_WARN', '1')
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    saved = ca.CLACOTO_ALIASES
    ca._clacoto_alias_warn_reset()
    try:
        ca.CLACOTO_ALIASES = saved + (sample,)
        clacoto_alias_warn('note_book_old_run')
    finally:
        ca.CLACOTO_ALIASES = saved
    err = capsys.readouterr().err
    assert 'note_book_run' in err and 'removal 2027-01-15' in err


def test_warn_is_silent_under_a_probe(monkeypatch, capsys):
    """CLACOTO_USAGE_PROBE silences the warning even when the pytest valve is open."""
    monkeypatch.setenv('CLACOTO_ALIAS_WARN', '1')
    monkeypatch.setenv('CLACOTO_USAGE_PROBE', '1')
    ca._clacoto_alias_warn_reset()
    clacoto_alias_warn('project_root', 'config_root_project_root', 'function')
    assert capsys.readouterr().err == ''


def test_warn_is_silent_under_pytest_unless_asked(monkeypatch, capsys):
    """Under pytest (PYTEST_CURRENT_TEST set) the warning stays silent without CLACOTO_ALIAS_WARN."""
    monkeypatch.delenv('CLACOTO_ALIAS_WARN', raising=False)
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    monkeypatch.setenv('PYTEST_CURRENT_TEST', 'x')
    ca._clacoto_alias_warn_reset()
    clacoto_alias_warn('project_root', 'config_root_project_root', 'function')
    assert capsys.readouterr().err == ''


def test_committed_docs_page_matches_the_registry():
    """docs/reference/alias_registry.md in the checkout is the generated page — the drift check stays green."""
    page = Path(__file__).resolve().parents[3] / 'docs' / 'reference' / 'alias_registry.md'
    assert clacoto_alias_page_drift(str(page)) == []


def test_page_notes_the_plugin_registry_boundary():
    """The page sends plugin-side deprecated names to the plugin's own repo (§3.7), and the
    base registry stays base-only: every row's `where` resolves in this checkout (core rows)
    or in the installed clacoto-tools distribution (moved universal rows), so a folded plugin
    row — the one shape rule 6 forbids here — could not pass unnoticed."""
    page = clacoto_alias_page()
    assert 'docs/rule/extension_declarations.md' in page and '§3' in page
    root = Path(__file__).resolve().parents[3]
    tools_root = Path(clacoto_tools.path.__file__).resolve().parent
    for row in clacoto_alias_rows():
        rel = row.where.split(':')[0]
        assert ((root / rel).is_file()
                or (root / 'src' / 'clacoto' / rel).is_file()
                or (tools_root / rel).is_file()
                or (tools_root / 'clacoto' / rel).is_file()
                or (tools_root / 'src' / 'clacoto' / rel).is_file()
                or (tools_root.parent / rel).is_file()), row


def test_page_drift_flags_a_missing_or_edited_page(tmp_path):
    """A missing page and a hand-edited page are both drift; the generated page is in sync."""
    spot = tmp_path / 'alias_registry.md'
    assert clacoto_alias_page_drift(str(spot))                               # missing
    spot.write_text(clacoto_alias_page(), encoding='utf-8')
    assert clacoto_alias_page_drift(str(spot)) == []                         # in sync
    spot.write_text(clacoto_alias_page() + 'hand edit\n', encoding='utf-8')
    assert len(clacoto_alias_page_drift(str(spot))) == 1                     # drifted


def test_sites_finds_an_object_alias_rebind(tmp_path):
    """A module-level old = new rebind of kin names is an alias site."""
    spot = tmp_path / 'widget.py'
    spot.write_text('"""A module."""\nwidget_root = config_root_widget_root\n', encoding='utf-8')
    sites = clacoto_alias_sites(spot, tmp_path)
    assert {'old': 'widget_root', 'line': 2, 'shape': 'assign'} in sites


def test_sites_skips_a_non_alias_rebind_and_pytest_hook(tmp_path):
    """An unrelated constant rebind and a pytest_* hook are not alias sites."""
    spot = tmp_path / 'widget.py'
    spot.write_text('"""A module."""\n'
                    'TOOL_FIND_SEMANTIC_HITS = TOOL_FIND_CARD_TOP\n'
                    'pytest_configure = tests_isolation_configure\n', encoding='utf-8')
    assert clacoto_alias_sites(spot, tmp_path) == []


def test_sites_finds_a_reexport_shim(tmp_path):
    """A re-export-only shim module is a site at its module address."""
    spot = tmp_path / 'widget_old.py'
    spot.write_text('"""Deprecated alias of widget_new."""\n'
                    'from widget_new import widget_run as widget_old_run\n', encoding='utf-8')
    sites = clacoto_alias_sites(spot, tmp_path)
    assert any(s['shape'] == 'shim' and s['old'] == 'widget_old' for s in sites)
    assert any(s['shape'] == 'reexport' and s['old'] == 'widget_old_run' for s in sites)


def test_sites_skips_a_test_file(tmp_path):
    """A test file's local shorthand is not a consumer-facing alias site."""
    spot = tmp_path / 'widget_test.py'
    spot.write_text('"""Tests."""\nwidget_root = config_root_widget_root\n', encoding='utf-8')
    assert clacoto_alias_sites(spot, tmp_path) == []


def test_sites_marks_a_cross_module_constant_reuse(tmp_path):
    """An imported cross-prefix UPPER_CASE rebind is a constant_reuse site, not an assign alias."""
    spot = tmp_path / 'deps_js.py'
    spot.write_text('"""A walker."""\n'
                    'from clacoto_tools.file_.file_walk import FILE_WALK_SKIP\n'
                    'DEPS_JS_SKIP = FILE_WALK_SKIP\n', encoding='utf-8')
    sites = clacoto_alias_sites(spot, tmp_path)
    assert {'old': 'DEPS_JS_SKIP', 'line': 3, 'shape': 'constant_reuse'} in sites


def test_sites_keeps_a_same_prefix_constant_rebind_an_assign(tmp_path):
    """A same-module-prefix UPPER_CASE rebind stays an assign alias candidate, not a reuse."""
    spot = tmp_path / 'note_book.py'
    spot.write_text('"""A module."""\n'
                    'from note_book_walk import NOTE_BOOK_SKIP\n'
                    'NOTE_BOOK_OLD_SKIP = NOTE_BOOK_SKIP\n', encoding='utf-8')
    sites = clacoto_alias_sites(spot, tmp_path)
    assert {'old': 'NOTE_BOOK_OLD_SKIP', 'line': 3, 'shape': 'assign'} in sites


def test_sites_keeps_a_non_imported_constant_rebind_an_assign(tmp_path):
    """A cross-prefix rebind of a locally defined constant is not an imported reuse — stays assign."""
    spot = tmp_path / 'deps_js.py'
    spot.write_text('"""A walker."""\n'
                    "FILE_WALK_SKIP = ('node_modules',)\n"
                    'DEPS_JS_SKIP = FILE_WALK_SKIP\n', encoding='utf-8')
    sites = clacoto_alias_sites(spot, tmp_path)
    assert {'old': 'DEPS_JS_SKIP', 'line': 3, 'shape': 'assign'} in sites


def test_expired_reports_only_past_dates():
    """A row strictly before today is expired; a future date and an empty date are not."""
    today = datetime.date.today().isoformat()
    past = DeprecatedAlias('old_past', 'new', 'function', 'x.py:1', '2020-01-01', '2020-01-02')
    future = DeprecatedAlias('old_future', 'new', 'function', 'x.py:1', '2020-01-01', '2999-01-01')
    undated = DeprecatedAlias('old_open', 'new', 'function', 'x.py:1', '2020-01-01', '')
    rows = ca.CLACOTO_ALIASES + (past, future, undated)
    saved = ca.CLACOTO_ALIASES
    try:
        ca.CLACOTO_ALIASES = rows
        got = {row.old for row in clacoto_alias_expired(today)}
        assert 'old_past' in got and 'old_future' not in got and 'old_open' not in got
    finally:
        ca.CLACOTO_ALIASES = saved


def test_every_row_carries_a_removal_date():
    """No base row is undated: an alias without a deadline is a bridge with no end.

    Wave 3 of the temporary-code sweep dated the whole registry — 2027-01-15 the no-consumer set,
    2027-02-15 the project_ai* brand surface with SQLLITE3_DIR and `/tool-stats`, 2027-03-15 the
    unmigrated-tree reads and the statistics folds, 2027-06-15 the address folds. A row that fits
    none of them states its own event rather than joining the undated set, so the count of undated
    rows stays zero.
    """
    rows = clacoto_alias_rows()
    assert rows
    undated = [row.old for row in rows if not row.remove_after]
    assert not undated, f'rows without a remove_after: {undated}'
    assert all(_ISO.match(row.remove_after) for row in rows)
    assert clacoto_alias_expired() == []              # a date already past would hold the deploy


def test_env_rows_take_their_dates_from_the_env_registry():
    """An env row's dates are declared with its rename, in `config_env` — never copied here.

    `ConfigEnvVar.replaces` says which name is a fallback of which, `renamed_on` and `remove_after`
    date it; the derived row carries the same pair. The map of env dates this replaced had already
    drifted into a second place where the same fact lived.
    """
    from clacoto_tools.config_.config_env import CONFIG_ENV_VARS

    dated = {var.name: var for var in CONFIG_ENV_VARS if var.replaces}
    assert dated, 'the env registry declares no fallback'
    for name, var in dated.items():
        assert var.renamed_on and var.remove_after, name
        assert var.renamed_on < var.remove_after, name
    env = {row.old: row for row in clacoto_alias_rows(kind='env-var')}
    for var in dated.values():
        row = env.get(var.name) or env.get(var.replaces)       # a shape family names the pattern
        assert row is not None, var.name
        assert row.since == var.renamed_on, var.name
        assert row.remove_after == var.remove_after, var.name
    assert not hasattr(ca, '_CLACOTO_ALIAS_ENV_SINCE')


def test_the_wall_fires_on_a_fake_clock(monkeypatch):
    """One day past the earliest date the wall speaks, and it speaks of that bucket only.

    A fake clock rather than an edited row: which row carries which date is the registry's
    business, this seam only answers to it. `clacoto_alias_expired` is what the precheck `alias`
    check and the `code_lint` `alias_use` wall read, so the test is the wall being armed.
    """
    class _ClockDate:
        @classmethod
        def today(cls):
            return datetime.date(2027, 1, 16)

    earliest = min(row.remove_after for row in clacoto_alias_rows())
    assert ca.clacoto_alias_expired() == []                    # nothing is due today
    monkeypatch.setattr(ca, 'datetime', types.SimpleNamespace(date=_ClockDate))
    expired = ca.clacoto_alias_expired()
    assert expired, 'the dated registry gives no wall at all'
    assert {row.remove_after for row in expired} == {earliest}


def test_cli_of_lookup(capsys):
    """--of prints the row for a known name (exit 0) and says so for an unknown one (exit 1)."""
    assert ca._main(['--of', 'project_root']) == 0
    assert 'config_root_project_root' in capsys.readouterr().out
    assert ca._main(['--of', 'no_such_name_xyz']) == 1


def test_cli_docs_and_check(tmp_path, capsys):
    """--docs prints the page; --check reports drift (exit 1) and sync (exit 0)."""
    assert ca._main(['--docs']) == 0
    assert '# Deprecated alias registry' in capsys.readouterr().out
    spot = tmp_path / 'alias_registry.md'
    spot.write_text(clacoto_alias_page(), encoding='utf-8')
    assert ca._main(['--check', str(spot)]) == 0
    spot.write_text('drifted', encoding='utf-8')
    assert ca._main(['--check', str(spot)]) == 1


def test_env_reader_warns_when_the_old_name_supplies_the_value(monkeypatch, capsys):
    """clacoto_env_value warns once when the PROJECT_AI_* fallback supplies the value."""
    from clacoto.project.project import clacoto_env_value
    monkeypatch.setenv('CLACOTO_ALIAS_WARN', '1')
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    monkeypatch.delenv('CLACOTO_NAME', raising=False)
    monkeypatch.setenv('PROJECT_AI_NAME', 'demo')
    ca._clacoto_alias_warn_reset()
    assert clacoto_env_value('CLACOTO_NAME') == 'demo'
    # the line shape, not the date: every row is dated now, and which date is the registry's
    err = capsys.readouterr().err
    assert 'deprecated: PROJECT_AI_NAME -> CLACOTO_NAME (env-var' in err


def test_env_reader_is_silent_when_the_new_name_supplies_the_value(monkeypatch, capsys):
    """No warning when the current CLACOTO_* name answers — the old name was not read."""
    from clacoto.project.project import clacoto_env_value
    monkeypatch.setenv('CLACOTO_ALIAS_WARN', '1')
    monkeypatch.delenv('CLACOTO_USAGE_PROBE', raising=False)
    monkeypatch.setenv('CLACOTO_NAME', 'demo')
    monkeypatch.setenv('PROJECT_AI_NAME', 'other')
    ca._clacoto_alias_warn_reset()
    assert clacoto_env_value('CLACOTO_NAME') == 'demo'
    assert capsys.readouterr().err == ''


def test_tool_find_marks_a_deprecated_alias():
    """A deprecated function hit carries its live twin and removal date, and ranks below the twin.

    The pinned door is `mysql_seed_split` (a live row of `mysql_/mysql_seed.py`); the date is read
    off the row, not hard-coded, so the day the row joins the dated set the test still holds.
    """
    from clacoto.tool_.tool_find import tool_find
    hits = tool_find('sql split statements', limit=8)
    marked = {h['name']: h for h in hits if h.get('deprecated')}
    row = clacoto_alias_of('mysql_seed_split')
    assert 'mysql_seed_split' in marked
    assert marked['mysql_seed_split']['deprecated'] == row.new
    assert marked['mysql_seed_split']['remove_after'] == row.remove_after
    names = [h['name'] for h in hits]
    if row.new in names and 'mysql_seed_split' in names:
        assert names.index(row.new) < names.index('mysql_seed_split')   # live twin ranks above
