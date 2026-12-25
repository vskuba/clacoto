"""Tests for `code_tree_facts`: file walk, language and fact shape — offline, on temporary files.

Parsing goes through tree-sitter (`pytest.importorskip`), but no live code is read: examples are
small snippets in `tmp_path`. The fact contract is checked (id, the `public` flag, `used`,
read safety, `caught`), not the walk internals.
"""
import pytest

pytest.importorskip('tree_sitter_language_pack')

from clacoto_tools.code_.code_tree import (_code_tree_files, code_tree_facts,  # noqa: E402
                                                       code_tree_lang, code_tree_parse)

PHP = '''<?php
namespace App\\Pay;
class ApiManager extends BaseClient {
    private const PAY_URL = '/api/v1/pay.do';
    public function send($data) {
        $this->em->flush();
        $ok = $this->checkSign($data);
        $v = $data['cres'] ?? null;
        $w = $data["key_{$_}"];
        $c = $cache[$key];
        $data['dest'] = 1;
        if ($data['id'] === 'a') { $this->fire(); }
        try { $this->danger(); throw new ApiError('x'); } catch (ApiError $e) { $this->fail(); }
        return ['a' => 1, 'b' => 2];
    }
    private function _quiet() {}
}
'''

PY = '''
URL = 'https://api.example.com/base'

class Handler:
    MAX = 'cls.max'

    def _hidden(self):
        raise ValueError('no')

def outer(x):
    def helper(y):
        return y
    return helper(x)
'''

JS = '''
const pay = async (body) => {
  const res = await fetch('/api/pay', {method: 'POST'});
  if (!body.ok) { throw new Error('bad'); }
  return res;
};
class Api extends Base {
  static ENDPOINT = 'https://x/y';
  prefix = 'lower';
}
'''


# ————— language and walk —————

def test_lang_is_taken_by_extension_case_insensitive():
    assert code_tree_lang('a.PHP') == 'php' and code_tree_lang('a.py') == 'python'
    assert code_tree_lang('x.ts') == 'typescript' and code_tree_lang('y.jsx') == 'javascript'
    assert code_tree_lang('notes.txt') == ''


def test_walk_skips_deps_tests_and_unknown_files(tmp_path):
    (tmp_path / 'a.php').write_text('<?php class V { public function m() { $db->flush(); } }')
    (tmp_path / 'skip_test.py').write_text('def a(): pass')
    (tmp_path / 'FooTest.php').write_text('<?php class Foo {}')
    (tmp_path / 'notes.txt').write_text('hi')
    (tmp_path / 'vendor').mkdir()
    (tmp_path / 'vendor' / 'v.php').write_text('<?php class V {}')
    (tmp_path / 'tests').mkdir()
    (tmp_path / 'tests' / 't.py').write_text('def t(): pass')
    (tmp_path / 'sub').mkdir()
    (tmp_path / 'sub' / 'ok.py').write_text('def ok(): pass\n')
    picked = {str(p.relative_to(tmp_path)) for p, _ in _code_tree_files([str(tmp_path)])}
    assert picked == {'a.php', 'sub/ok.py'}
    # A direct file path does not hide behind directory skips: `vendor/v.php` is parsed.
    assert {p.name for p, _ in _code_tree_files([str(tmp_path / 'vendor' / 'v.php')])} == {'v.php'}


def test_parse_counts_files_and_languages(tmp_path):
    (tmp_path / 'a.php').write_text(PHP)
    (tmp_path / 'b.py').write_text('def f(): pass\n')
    (tmp_path / 'c.rb').write_text('def f; end')
    facts = code_tree_facts([str(tmp_path)])
    assert facts['files'] == 2 and facts['langs'] == ['php', 'python']


# ————— php facts —————

def test_php_ids_visibility_and_bases(tmp_path):
    (tmp_path / 'Api.php').write_text(PHP)
    facts = code_tree_facts([str(tmp_path)])
    send, quiet = _func(facts, 'send'), _func(facts, '_quiet')
    assert send['id'] == 'ApiManager::send' and send['cls'] == 'ApiManager' and send['ns'] == 'App\\Pay'
    assert send['public'] is True and quiet['public'] is False       # `_` in the name — not an entry
    assert send['line'] == 5 and send['end'] == 15
    assert facts['classes']['ApiManager'] == ['BaseClient']


def test_php_const_and_bases_collected_once(tmp_path):
    (tmp_path / 'Api.php').write_text(PHP)
    facts = code_tree_facts([str(tmp_path)])
    assert facts['consts'] == {'ApiManager::PAY_URL': '/api/v1/pay.do'}


def test_dropped_result_flag_says_whether_call_is_used(tmp_path):
    (tmp_path / 'Api.php').write_text(PHP)
    send = _func(code_tree_facts([str(tmp_path)]), 'send')
    flush = next(e for e in send['events'] if e.get('name') == 'flush')
    check = next(e for e in send['events'] if e.get('name') == 'checkSign')
    assert flush['used'] is False and check['used'] is True    # a call statement — result dropped


def test_key_reads_writes_interpolation_and_guards(tmp_path):
    (tmp_path / 'Api.php').write_text(PHP)
    keys = _events(_func(code_tree_facts([str(tmp_path)]), 'send'), 'key')
    by_key = {e['key']: e for e in keys}
    assert by_key['cres']['op'] == 'read' and by_key['cres']['safe'] is True     # `?? null` — a quiet read
    assert 'key_{…}' in by_key and by_key['key_{…}']['safe'] is False            # interpolation — a placeholder, not emptiness
    assert by_key['dest']['op'] == 'write'
    assert 'key' not in by_key                                                   # `$cache[$key]` is not a data key


def test_branch_conditions_and_catch_are_facts(tmp_path):
    (tmp_path / 'Api.php').write_text(PHP)
    send = _func(code_tree_facts([str(tmp_path)]), 'send')
    fire = next(e for e in send['events'] if e.get('name') == 'fire')
    assert any("$data['id'] === 'a'" in c for c in fire['conds'])
    danger, fail = next(e for e in send['events'] if e.get('name') == 'danger'), \
        next(e for e in send['events'] if e.get('name') == 'fail')
    assert danger['caught'] is True and fail['caught'] is False   # inside catch it is no longer under try
    assert _events(send, 'catch')[0]['type'] == 'ApiError'
    throws = _events(send, 'throw')
    assert throws[0]['name'] == 'ApiError' and throws[0]['caught'] is True


def test_return_table_is_measured(tmp_path):
    (tmp_path / 'Api.php').write_text(PHP)
    ret = _events(_func(code_tree_facts([str(tmp_path)]), 'send'), 'ret')[0]
    assert ret['items'] == 2


# ————— python facts —————

def test_python_module_and_nested_functions_have_qualified_ids(tmp_path):
    (tmp_path / 'mod.py').write_text(PY)
    facts = code_tree_facts([str(tmp_path)])
    outer, helper = _func(facts, 'outer'), _func(facts, 'helper')
    assert outer['id'] == 'mod:outer'
    assert helper['id'] == 'outer::helper' and helper['outer'] == 'mod:outer'
    assert _func(facts, '_hidden')['public'] is False
    assert facts['consts'] == {'URL': 'https://api.example.com/base', 'Handler.MAX': 'cls.max'}


def test_python_safe_get_is_key_read_http_get_is_not(tmp_path):
    (tmp_path / 'net.py').write_text(
        'def f(d):\n'
        "    v = d.get('token')\n"
        "    r = requests.get('https://api.example.com/x')\n"
        "    return v\n")
    f = _func(code_tree_facts([str(tmp_path)]), 'f')
    keys = _events(f, 'key')
    assert [(e['key'], e['safe'], e['base_var']) for e in keys] == [('token', True, 'd')]
    http = next(e for e in f['events'] if e['kind'] == 'call' and e.get('name') == 'get' and e['recv'] == 'requests')
    assert http['args'] == ["'https://api.example.com/x'"]  # the same client `.get` — a call, not a key


def test_python_raise_and_try_mark_caught(tmp_path):
    (tmp_path / 'r.py').write_text(
        'def f():\n'
        '    try:\n'
        "        raise ValueError('x')\n"
        '    except ValueError:\n'
        '        raise RuntimeError("y")\n')
    f = _func(code_tree_facts([str(tmp_path)]), 'f')
    throws = _events(f, 'throw')
    assert [t['name'] for t in throws] == ['ValueError', 'RuntimeError']
    assert throws[0]['caught'] is True      # a throw under try does not reach the entry
    assert throws[1]['caught'] is False     # in except it is no longer under try


# ————— javascript facts —————

def test_js_anonymous_arrow_takes_its_assignment_name(tmp_path):
    (tmp_path / 'pay.js').write_text(JS)
    pay = _func(code_tree_facts([str(tmp_path)]), 'pay')
    assert pay['id'] == 'pay:pay'
    fetch = next(e for e in pay['events'] if e.get('name') == 'fetch')
    assert fetch['args'] == ["'/api/pay'", "{method: 'POST'}"]    # the expression body is parsed


def test_js_throw_static_field_and_class_base(tmp_path):
    (tmp_path / 'pay.js').write_text(JS)
    facts = code_tree_facts([str(tmp_path)])
    pay = _func(facts, 'pay')
    throw = _events(pay, 'throw')[0]
    assert throw['name'] == 'Error' and any('body.ok' in c for c in throw['conds'])
    assert facts['consts'] == {'Api.ENDPOINT': 'https://x/y'}     # from class fields — only static
    assert facts['classes']['Api'] == ['Base']


# ————— the shared parse entry —————

def test_parse_tree_returns_the_tree_and_its_source(tmp_path):
    """code_tree_parse is the one parse entry: the tree and the bytes its node texts slice."""
    path = tmp_path / 'one.php'
    path.write_text('<?php\nclass One {}\n')

    tree, source = code_tree_parse(path, 'php')

    assert source == path.read_bytes()
    assert tree.root_node.type == 'program'
    assert not tree.root_node.has_error
    classes = [child for child in tree.root_node.children if child.type == 'class_declaration']
    assert len(classes) == 1


def _func(facts, name):
    return next(f for f in facts['funcs'] if f['name'] == name)


def _events(func, kind):
    return [e for e in func['events'] if e['kind'] == kind]
