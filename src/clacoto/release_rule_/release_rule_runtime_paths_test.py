"""Tests for the `release_rule_runtime_paths` release rule: a good case and a breaking case.

Search: release_rule_runtime_paths tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *

import pytest



def test_runtime_paths_only_current_good(tmp_path):
    """Checks a project .venv, a current path and the required legacy launcher fallback are ok."""
    root = _make_repo(tmp_path)
    _write(root / 'deploy' / 'demo.service',
           'ExecStart=/srv/app/venvs/current/bin/python -m demo\n')
    _write(root / 'scripts' / 'run.sh',
           '#!/bin/sh\nproject=$PWD/.venv/bin/python\n'
           'plugin=$CLAUDE_PLUGIN_DATA/venv/bin/python\n'
           'live=$HOME/.claude/plugins/data/demo/venvs/current/bin/python\n')
    _write(root / 'settings_' / 'settings.py',
           "ConfigSetting(key='python', default='$HOME/project/.venv/bin/python')\n")
    _assert_ok(deploy_lint(str(root)))

@pytest.mark.parametrize('case', ['unit', 'script', 'setting', 'script_lib', 'legacy_unit',
                                  'current_old'])
def test_runtime_paths_only_current_breaks(tmp_path, case):
    """Checks runtime paths only current breaks."""
    root = _make_repo(tmp_path)
    if case == 'unit':
        _write(root / 'deploy' / 'demo.service',
               'ExecStart=$HOME/.claude/plugins/data/demo/venvs/old/bin/python -m demo\n')
    elif case == 'script':
        _write(root / 'scripts' / 'run.sh',
               '#!/bin/sh\npython=$HOME/.local/share/other/venv/bin/python\n')
    elif case == 'setting':
        _write(root / 'settings_' / 'settings.py',
               "ConfigSetting(key='python', default='$HOME/.local/share/other/venv/bin/python')\n")
    elif case == 'script_lib':
        _write(root / 'scripts' / 'run.sh',
               '#!/bin/sh\npython=$HOME/.local/share/other/venv/lib/python3.11/site-packages\n')
    elif case == 'legacy_unit':
        _write(root / 'deploy' / 'demo.service',
               'ExecStart=$CLAUDE_PLUGIN_DATA/venv/bin/python -m demo\n')
    else:
        _write(root / 'scripts' / 'run.sh',
               '#!/bin/sh\npython=$HOME/.claude/plugins/data/demo/venvs/current-old/bin/python\n')
    _assert_stop(deploy_lint(str(root)), 'runtime_paths_only_current')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
