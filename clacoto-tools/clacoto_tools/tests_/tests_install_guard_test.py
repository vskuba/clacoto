"""The install guard classifies install-shaped argv and names the test that ran it.

Search: install guard test, uv pip install classification, real_install marker.
"""
import os
import subprocess
import sys

from clacoto_tools.tests_ import tests_install_guard as guard


def test_classify_names_install_shapes():
    """`uv pip install`, `uv sync`, `pip install` and `python -m pip install` are installs."""
    assert guard.tests_install_guard_classify(['uv', ['uv', 'pip', 'install', 'x']])
    assert guard.tests_install_guard_classify(['uv', ['uv', 'sync']])
    assert guard.tests_install_guard_classify(['pip', ['pip', 'install', 'x']])
    assert guard.tests_install_guard_classify(
        ['python', ['python', '-m', 'pip', 'install', 'x']])


def test_classify_ignores_other_launches():
    """Other uv/pip launches and unrelated argv are not installs."""
    assert guard.tests_install_guard_classify(['uv', ['uv', 'run', 'pytest']]) == ''
    assert guard.tests_install_guard_classify(['uv', ['uv', 'pip', 'list']]) == ''
    assert guard.tests_install_guard_classify(['python', ['python', '-m', 'pytest']]) == ''
    assert guard.tests_install_guard_classify([]) == ''


def test_audit_records_the_current_test(tmp_path, monkeypatch):
    """A fake `uv` on PATH records one violation under the opened window, purged by name."""
    fake = tmp_path / 'uv'
    fake.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
    fake.chmod(0o755)
    monkeypatch.setenv('PATH', str(tmp_path) + os.pathsep + os.environ.get('PATH', ''))
    guard.tests_install_guard_install()
    guard.tests_install_guard_window_open('fake_test.py::test_installs')
    try:
        subprocess.run(['uv', 'pip', 'install', 'nothing'], check=True, capture_output=True)
    finally:
        guard.tests_install_guard_window_close()
    mine = guard.tests_install_guard_purge('fake_test.py::test_installs')
    assert len(mine) == 1 and 'uv pip install nothing' in mine[0]
