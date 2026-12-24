"""Tests of the PHP overengineering marks: rules on the parsing dictionaries and one end-to-end run through php."""
import os
import shutil
from pathlib import Path

import pytest

from clacoto.code_.code_overengineering import code_overengineering_files
from clacoto.code_.code_overengineering_php import (_fixed_param, _passthrough, _php_files,
                                                    _single_impl, code_overengineering_php)

# vendor with nikic/php-parser — from CODE_OVERENGINEERING_PHP_VENDOR; without it the php run is skipped
VENDOR = Path(os.environ.get('CODE_OVERENGINEERING_PHP_VENDOR', ''))


def test_passthrough_skips_doors_factories_routes_and_protocol():
    """A wrapper is a finding; a door to a private, `new X`, a route, and an Iterator method — are not."""
    found = _passthrough(_cls(
        _method('getWallet', ['id'], forward={'target': '$this->apiManager->walletCreate', 'args': ['id']}),
        _method('pay', ['p'], forward={'target': '$this->doPay', 'args': ['p']}),
        _method('doPay', ['p'], private=True),
        _method('createSettingsManager', ['s'], forward={'target': 'new SettingsManager', 'args': ['s']}),
        _method('process', ['r'], forward={'target': '$this->processRedirect', 'args': ['r']}, routed=True),
        _method('current', [], forward={'target': '$this->getInnerIterator()->current', 'args': []}),
    ))
    assert [one['name'] for one in found] == ['Api::getWallet']


def test_fixed_param_private_only_literal_and_null_skipped():
    """A private option without a user and "always one literal"; `null` and public ones are not judged."""
    found = _fixed_param(_cls(
        _method('run', [], calls=[_call('gen', []), _call('gen', []),
                                  _call('send', [None, "'eu'"]), _call('send', [None, "'eu'"]),
                                  _call('opt', []), _call('pub', [])]),
        _method('gen', [('length', '12')], private=True),
        _method('send', [('x', None), ('region', "'us'")], private=True),
        _method('opt', [('cfg', 'null')], private=True),
        _method('pub', [('n', '1')]),
    ))
    assert [one['name'] for one in found] == ['Api::gen($length)', 'Api::send($region)']


def test_single_impl_counts_file_class_pairs_and_transitive(tmp_path):
    """Same-named implementations in different files are different; an interface over an abstract with children is not a finding."""
    (tmp_path / 'a').mkdir()
    (tmp_path / 'b').mkdir()
    (tmp_path / 'a' / 'ApiManager.php').write_text('<?php class ApiManager extends AbstractApiManager {}')
    (tmp_path / 'b' / 'ApiManager.php').write_text('<?php class ApiManager extends AbstractApiManager {}')
    (tmp_path / 'Lonely.php').write_text('<?php class Only implements LonelyInterface {}')
    (tmp_path / 'Base.php').write_text('<?php abstract class AbstractApiManager implements ManagerInterface {}')

    def judge(name, kind):
        return _single_impl({'name': name, 'kind': kind, 'line': 1, 'methods': []}, tmp_path, {})

    assert judge('AbstractApiManager', 'abstract') == []
    assert judge('ManagerInterface', 'interface') == []
    assert [one['name'] for one in judge('LonelyInterface', 'interface')] == ['LonelyInterface']


@pytest.mark.skipif(not shutil.which('php') or not os.environ.get('CODE_OVERENGINEERING_PHP_VENDOR')
                    or not (VENDOR / 'nikic').is_dir(),
                    reason='php and vendor with nikic/php-parser are needed (CODE_OVERENGINEERING_PHP_VENDOR)')
def test_end_to_end_through_php(tmp_path, monkeypatch):
    """The real parsing: a wrapper over someone else's method is found, PHP 8 syntax does not interfere."""
    monkeypatch.setenv('CODE_OVERENGINEERING_PHP_VENDOR', str(VENDOR))
    src = tmp_path / 'Manager.php'
    src.write_text('<?php\nfinal class Manager {\n'
                   '    public function __construct(private readonly Api $api) {}\n'
                   '    public function wallet(string $id): array { return $this->api->walletCreate($id); }\n'
                   '}\n')

    found, skipped = code_overengineering_php([src], tmp_path)
    assert skipped == ''
    assert [(one['kind'], one['name']) for one in found] == [('passthrough', 'Manager::wallet')]


def test_a_project_under_a_folder_named_like_a_service_one_is_read(tmp_path):
    """The name of a parent folder (`/var/www`, `build`) never hides the project's own files."""
    root = tmp_path / 'var' / 'build' / 'site'
    (root / 'vendor').mkdir(parents=True)
    (root / 'Api.php').write_text('<?php class Api extends AbstractApi {}')
    (root / 'vendor' / 'Other.php').write_text('<?php class Other extends AbstractApi {}')
    assert [one.name for one in _php_files(root)] == ['Api.php']
    (root / 'tool.py').write_text('x = 1\n')
    assert [one.name for one in code_overengineering_files([root])] == ['tool.py']


def _cls(*methods):
    return {'name': 'Api', 'kind': 'class', 'line': 1, 'methods': list(methods)}


def _method(name, params, private=False, forward=None, routed=False, calls=None):
    return {'name': name, 'line': 1, 'private': private, 'abstract': False, 'routed': routed,
            'params': [{'name': p, 'default': None, 'variadic': False} if isinstance(p, str)
                       else {'name': p[0], 'default': p[1], 'variadic': False} for p in params],
            'forward': forward, 'calls': calls or []}


def _call(name, values):
    return {'name': name, 'opaque': False, 'named': {},
            'pos': [{'given': True, 'value': v} for v in values]}
