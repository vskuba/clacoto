"""Tests for the `release_rule_service_declarations` release rule: a good case and a breaking case.

Search: release_rule_service_declarations tests, release rule tests.
"""
import clacoto.deploy_.deploy_lint as dl
from clacoto.deploy_.deploy_lint import deploy_lint
from clacoto.release_rule_.release_rule_test_helpers import *

import pytest



def test_services_declare_cleanly_good(tmp_path):
    """Checks services declare cleanly good."""
    root = _make_repo(tmp_path)
    _append_service(
        root,
        "ServiceRecord(name='demo', description='Demo', command='demo-serve', "
        "port=9001, health='/health', replaces=('other.service',))")
    _assert_ok(deploy_lint(str(root)))

@pytest.mark.parametrize('case', [
    'duplicate_name', 'duplicate_port', 'replaces_declared', 'syntax', 'non_literal',
    'invalid_fields',
])
def test_services_declare_cleanly_breaks(tmp_path, case):
    """Checks services declare cleanly breaks."""
    root = _make_repo(tmp_path)
    if case == 'duplicate_name':
        _append_service(root,
                        "ServiceRecord(name='demo', description='Demo', command='one', port=9001)",
                        "ServiceRecord(name='demo', description='Demo', command='two', port=9002)")
    elif case == 'duplicate_port':
        _append_service(root,
                        "ServiceRecord(name='one', description='One', command='one', port=9001)",
                        "ServiceRecord(name='two', description='Two', command='two', port=9001)")
    elif case == 'replaces_declared':
        _append_service(root,
                        "ServiceRecord(name='one', description='One', command='one', port=9001)",
                        "ServiceRecord(name='two', description='Two', command='two', port=9002, "
                        "replaces=('one.service',))")
    elif case == 'syntax':
        _write(root / 'src' / 'demo' / 'service_' / 'service.py', 'def broken(:\n')
    elif case == 'non_literal':
        _write(root / 'src' / 'demo' / 'service_' / 'service.py',
               _service_text('ServiceRecord(name=NAME, description="Demo", command="one")'))
    else:
        _append_service(root, "ServiceRecord(name='demo', description='Demo', command='one', port='no')")
    _assert_stop(deploy_lint(str(root)), 'services_declare_cleanly')

def _assert_ok(res):
    """Deliberate duplicate: the same check in every rule test file."""
    assert res['ok'], res
    assert all(one['status'] == 'ok' for one in res['rules'])


def _assert_stop(res, name):
    """Deliberate duplicate: the same check in every rule test file."""
    row = _rule(res, name)
    assert row['status'] == 'stop', row
    assert row['findings'], row
