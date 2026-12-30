"""Step 7 tests: ship status and release check resolve a plugin package root.
Search: place audit tests, ship status package root, release check package root.
Documentation: deploy_place
"""

import json

from clacoto.deploy_ import deploy_ship as ds
from clacoto.deploy_.deploy_place_test_helpers import _multi_plugin_repo


def test_ship_status_names_the_plugin_package_and_its_main_checkout(tmp_path, monkeypatch):
    """A package subfolder is reported as alpha with alpha as its main checkout."""
    repo = _multi_plugin_repo(tmp_path)
    alpha = repo / 'alpha'
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'claude'))

    status = ds.deploy_ship_status(alpha)

    assert status['ok'], status['error']
    assert status['repo'] == 'alpha'
    assert status['main'] == str(alpha)
    assert status['default'] == 'master'
    assert status['installed']['plugin'] is True
    assert status['installed']['key'] == 'alpha@plugins-market'


def test_release_check_receives_the_plugin_package_main_checkout(tmp_path, monkeypatch, capsys):
    """`--check` on a plugin path passes its package root to the release pipeline."""
    repo = _multi_plugin_repo(tmp_path)
    alpha = repo / 'alpha'
    seen = {}

    def check(main, refs, data_dir, home, worktree_root):
        seen.update(main=str(main), refs=refs, home=home, worktree_root=worktree_root)
        return {'ok': True, 'repo': main.name, 'default': 'master', 'head': 'a' * 40,
                'steps': [], 'error': '', 'consent': '', 'tree': ''}

    import clacoto.pipeline_.pipeline_release as pr
    monkeypatch.setattr(pr, 'pipeline_release_check', check)
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'claude'))
    code = ds._main([str(alpha), 'feature', '--check'])

    assert code == 0
    assert seen['main'] == str(alpha)
    assert seen['refs'] == ['feature']
    assert 'alpha' in capsys.readouterr().out
