"""Checks for `code_import_prefix`: the import codemod — statements, usages, strings, refusals."""
import textwrap

from clacoto.code_.code_import_prefix import (code_import_prefix, code_import_prefix_file,
                                      code_import_prefix_format, code_import_prefix_names_dir,
                                      code_import_prefix_modules_file, code_import_rename_file)

NAMES = {'mysql_', 'config', 'jira_'}


def test_from_import_gains_the_prefix(tmp_path):
    path = _file(tmp_path, 'a.py', 'from mysql_.mysql_ import mysql_connect\n')

    row = code_import_prefix_file(path, NAMES)

    assert row['text'] == 'from clacoto.mysql_.mysql_ import mysql_connect\n'
    assert row['changes'] == 1
    assert row['unrewritten'] == []


def test_from_package_import_and_multiline(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        from config import config_get
        from jira_.jira_api import (
            jira_api_issue_text,
            jira_api_issue_branches,
        )
    '''))

    row = code_import_prefix_file(path, NAMES)

    assert row['text'] == textwrap.dedent('''\
        from clacoto.config import config_get
        from clacoto.jira_.jira_api import (
            jira_api_issue_text,
            jira_api_issue_branches,
        )
    ''')
    assert row['changes'] == 2


def test_import_dotted_rewrites_usages(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        import mysql_.mysql_query


        def go():
            return mysql_.mysql_query.mysql_query('SELECT 1')
    '''))

    row = code_import_prefix_file(path, NAMES)

    assert row['text'] == textwrap.dedent('''\
        import clacoto.mysql_.mysql_query


        def go():
            return clacoto.mysql_.mysql_query.mysql_query('SELECT 1')
    ''')
    assert row['changes'] == 2


def test_import_as_keeps_the_alias_usages(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        import mysql_.mysql_query as mq
        import config


        def go():
            return mq.mysql_query('SELECT 1'), config.config_get('X')
    '''))

    row = code_import_prefix_file(path, NAMES)

    assert row['text'] == textwrap.dedent('''\
        import clacoto.mysql_.mysql_query as mq
        import clacoto.config


        def go():
            return mq.mysql_query('SELECT 1'), clacoto.config.config_get('X')
    ''')
    assert row['changes'] == 3


def test_bare_module_usage_after_import(tmp_path):
    path = _file(tmp_path, 'a.py', 'import config\n\n\nVALUE = config\n')

    row = code_import_prefix_file(path, NAMES)

    assert row['text'] == 'import clacoto.config\n\n\nVALUE = clacoto.config\n'


def test_dotted_strings_rewritten_docstrings_left(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        """The module mysql_.mysql_query does the query."""
        import importlib
        from unittest import mock


        def go():
            importlib.import_module('mysql_.mysql_query')
            with mock.patch('mysql_.mysql_.mysql_connect'):
                pass
            return 'config.config'
    '''))

    row = code_import_prefix_file(path, NAMES)

    assert "importlib.import_module('clacoto.mysql_.mysql_query')" in row['text']
    assert "mock.patch('clacoto.mysql_.mysql_.mysql_connect')" in row['text']
    assert "'clacoto.config.config'" in row['text']
    assert '"""The module mysql_.mysql_query does the query."""' in row['text']
    assert row['changes'] == 3


def test_no_strings_flag_leaves_literals(tmp_path):
    path = _file(tmp_path, 'a.py', "X = 'mysql_.mysql_query'\n")

    row = code_import_prefix_file(path, NAMES, strings=False)

    assert row is None


def test_file_name_strings_left_alone(tmp_path):
    path = _file(tmp_path, 'a.py',
                 "NAME = 'project_.py'\nOTHER = 'mysql_.py'\nAREA = 'web_.jsonl'\n")

    assert code_import_prefix_file(path, NAMES | {'project_', 'web_'}) is None


def test_foreign_names_untouched(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        import os.path
        from numpy import array
        X = 'os.path.join'
    '''))

    assert code_import_prefix_file(path, NAMES) is None


def test_relative_imports_left_alone(tmp_path):
    path = _file(tmp_path, 'a.py', 'from . import mysql_\nfrom .mysql_ import x\n')

    assert code_import_prefix_file(path, NAMES) is None


def test_module_rebinding_reported_not_rewritten(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        import config.config


        config = None
    '''))

    row = code_import_prefix_file(path, NAMES)

    assert row['changes'] == 0
    assert row['text'] == path.read_text(encoding='utf-8')
    assert any('rebound at module level' in line for line in row['unrewritten'])


def test_function_local_shadow_keeps_its_own_usages(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        import config.config


        def go(config):
            return config.config_get('X')


        def other():
            return config.config_get('Y')
    '''))

    row = code_import_prefix_file(path, NAMES)

    assert row['text'] == textwrap.dedent('''\
        import clacoto.config.config


        def go(config):
            return config.config_get('X')


        def other():
            return clacoto.config.config_get('Y')
    ''')
    assert row['changes'] == 2
    assert row['unrewritten'] == []


def test_fstring_and_odd_tail_reported(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        NAME = 'mysql_query'
        A = f'mysql_.{NAME}'
        B = 'mysql_.mysql_query:attr'
    '''))

    row = code_import_prefix_file(path, NAMES)

    assert row['changes'] == 0
    assert len(row['unrewritten']) == 2
    assert any('f-string' in line for line in row['unrewritten'])
    assert any('non-name tail' in line for line in row['unrewritten'])


def test_syntax_error_reported(tmp_path):
    path = _file(tmp_path, 'a.py', 'def broken(:\n')

    row = code_import_prefix_file(path, NAMES)

    assert row['changes'] == 0
    assert any('syntax error' in line for line in row['unrewritten'])


def test_non_ascii_before_import_keeps_spans(tmp_path):
    path = _file(tmp_path, 'a.py', "LABEL = 'Привет'; import mysql_.mysql_query\n")

    row = code_import_prefix_file(path, NAMES)

    assert row['text'] == "LABEL = 'Привет'; import clacoto.mysql_.mysql_query\n"


def test_tree_walk_exclude_and_dry_run(tmp_path):
    _file(tmp_path, 'pkg/a.py', 'from mysql_.mysql_ import x\n')
    _file(tmp_path, 'skip/b.py', 'from mysql_.mysql_ import x\n')

    rows = code_import_prefix([tmp_path], NAMES, exclude=['*/skip/*'])

    assert [row['file'] for row in rows] == [str(tmp_path / 'pkg' / 'a.py')]
    # dry-run: the file on disk is untouched
    assert (tmp_path / 'pkg' / 'a.py').read_text(encoding='utf-8') == 'from mysql_.mysql_ import x\n'


def test_names_dir_lists_packages(tmp_path):
    (tmp_path / 'mysql_').mkdir()
    (tmp_path / 'config').mkdir()
    (tmp_path / '__pycache__').mkdir()
    (tmp_path / 'cct.py').write_text('', encoding='utf-8')
    (tmp_path / '__init__.py').write_text('', encoding='utf-8')

    assert code_import_prefix_names_dir(tmp_path) == {'mysql_', 'config', 'cct'}


def test_format_counts_and_refusals(tmp_path):
    path = _file(tmp_path, 'a.py', 'from mysql_.mysql_ import x\n')
    rows = code_import_prefix([path], NAMES)

    report = code_import_prefix_format(rows)

    assert '1 file(s), 1 spot(s)' in report
    assert code_import_prefix_format([]) == 'Nothing to rewrite.'


RENAMES = {'project_': 'project', 'browser_': 'browser', 'video_': 'video'}


def test_rename_from_module_and_namesake(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        from clacoto.project_ import project_tools
        from clacoto.project_ import project_
        from clacoto.project_.project_ import project_root
    '''))

    row = code_import_rename_file(path, RENAMES)

    assert row['text'] == textwrap.dedent('''\
        from clacoto.project import project_tools
        from clacoto.project import project
        from clacoto.project.project import project_root
    ''')
    assert row['unrewritten'] == []


def test_rename_component_to_subpackage(tmp_path):
    """A dotted new name moves a package under another one: one component becomes two."""
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        from clacoto.tests_e2e.tests_e2e_run import tests_e2e_run_case
        import clacoto.tests_e2e.tests_e2e_probe
    '''))

    row = code_import_rename_file(path, {'tests_e2e': 'tests_.e2e'})

    assert row['text'] == textwrap.dedent('''\
        from clacoto.tests_.e2e.tests_e2e_run import tests_e2e_run_case
        import clacoto.tests_.e2e.tests_e2e_probe
    ''')
    assert row['unrewritten'] == []


def test_rename_import_dotted_attribute_chain(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        import clacoto.project_.project_tools
        import clacoto.browser_.browser


        def go():
            return clacoto.project_.project_tools.project_tools_scan(), clacoto.browser_.browser.x
    '''))

    row = code_import_rename_file(path, RENAMES)

    assert row['text'] == textwrap.dedent('''\
        import clacoto.project.project_tools
        import clacoto.browser.browser


        def go():
            return clacoto.project.project_tools.project_tools_scan(), clacoto.browser.browser.x
    ''')


def test_rename_bound_namesake_usages(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        from clacoto.project_ import project_


        def go():
            return project_.project_root()
    '''))

    row = code_import_rename_file(path, RENAMES)

    assert row['text'] == textwrap.dedent('''\
        from clacoto.project import project


        def go():
            return project.project_root()
    ''')


def test_rename_alias_keeps_bound_name(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        from clacoto.browser_ import browser_ as b


        def go():
            return b.browser_login()
    '''))

    row = code_import_rename_file(path, RENAMES)

    assert row['text'] == textwrap.dedent('''\
        from clacoto.browser import browser as b


        def go():
            return b.browser_login()
    ''')


def test_rename_leaves_other_packages_and_foreign_attrs(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        import clacoto.mysql_.mysql_query
        import clacoto.project_.project_tools


        def go(obj):
            return clacoto.mysql_.mysql_query.x, obj.project_, clacoto.project_.project_tools.y
    '''))

    row = code_import_rename_file(path, RENAMES)

    assert row['text'] == textwrap.dedent('''\
        import clacoto.mysql_.mysql_query
        import clacoto.project.project_tools


        def go(obj):
            return clacoto.mysql_.mysql_query.x, obj.project_, clacoto.project.project_tools.y
    ''')


def test_rename_dotted_string(tmp_path):
    path = _file(tmp_path, 'a.py', "MOD = 'clacoto.project_.project_'\n")

    row = code_import_rename_file(path, RENAMES)

    assert row['text'] == "MOD = 'clacoto.project.project'\n"


def test_rename_module_level_rebind_refused(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        from clacoto.project_ import project_
        project_ = None
    '''))

    row = code_import_rename_file(path, RENAMES)

    assert row['unrewritten'] == [] or any('rebound' in u for u in row['unrewritten'])
    assert 'project = None' not in row['text']


MODULES = {'jira_.jira_api', 'slack_.slack_', 'slack_.slack_alerts', 'sentry_.sentry_api'}


def test_modules_from_module_gains_the_prefix(tmp_path):
    path = _file(tmp_path, 'a.py', 'from jira_.jira_api import jira_api_env\n')

    row = code_import_prefix_modules_file(path, MODULES)

    assert row['text'] == 'from clacoto.jira_.jira_api import jira_api_env\n'
    assert row['changes'] == 1
    assert row['unrewritten'] == []


def test_modules_from_package_of_layer_module(tmp_path):
    path = _file(tmp_path, 'a.py', 'from jira_ import jira_api\nfrom slack_ import slack_ as m\n')

    row = code_import_prefix_modules_file(path, MODULES)

    assert row['text'] == ('from clacoto.jira_ import jira_api\n'
                           'from clacoto.slack_ import slack_ as m\n')
    assert row['changes'] == 2


def test_modules_project_module_stays(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        from jira_.jira_branches import gh_json
        import jira_.jira_branches as jb
        from sentry_ import sentry_ as mod
        from slack_ import slack_env
    '''))

    assert code_import_prefix_modules_file(path, MODULES) is None


def test_modules_mixed_import_reported(tmp_path):
    path = _file(tmp_path, 'a.py', 'from jira_ import jira_api, jira_branches\n')

    row = code_import_prefix_modules_file(path, MODULES)

    assert row['changes'] == 0
    assert any('mixed import' in u for u in row['unrewritten'])
    assert row['text'] == 'from jira_ import jira_api, jira_branches\n'


def test_modules_aliased_import_rewrites_token_only(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        import jira_.jira_api as jira_api
        x = jira_api.jira_api_env()
    '''))

    row = code_import_prefix_modules_file(path, MODULES)

    assert row['text'] == ('import clacoto.jira_.jira_api as jira_api\n'
                           'x = jira_api.jira_api_env()\n')


def test_modules_bare_import_reported(tmp_path):
    path = _file(tmp_path, 'a.py', 'import jira_.jira_api\n')

    row = code_import_prefix_modules_file(path, MODULES)

    assert row['changes'] == 0
    assert any('bare import' in u for u in row['unrewritten'])


def test_modules_dotted_string_and_project_string(tmp_path):
    path = _file(tmp_path, 'a.py', textwrap.dedent('''\
        TARGET = 'jira_.jira_api.jira_api_env'
        OWN = 'jira_.jira_branches'
        DOC = 'slack_.slack_alerts'
    '''))

    row = code_import_prefix_modules_file(path, MODULES)

    assert "TARGET = 'clacoto.jira_.jira_api.jira_api_env'" in row['text']
    assert "OWN = 'jira_.jira_branches'" in row['text']
    assert row['changes'] == 2


def _file(tmp_path, rel, text):
    path = tmp_path / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding='utf-8')
    return path
