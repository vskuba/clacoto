"""`page_contract` tests: comparing router and JS key literals — offline, on tmp files.

No network, no project: the router and the page are files the test itself writes into
`tmp_path`; the key regexes, `file:line` positions and CLI exit codes are what gets checked.
"""
import subprocess
import os
import sys
from pathlib import Path

from clacoto_tools.page_.page_contract import page_contract

REPO = Path(__file__).resolve().parents[2]


# ————— key comparison —————


def test_matching_keys_are_neither_nor_but_counted(tmp_path):
    """A key is returned and read — it lands in no divergence but is counted in `both`."""
    router = _write(tmp_path, 'router.py',
                    "async def h(r):\n    return {'rows': rows, 'total': total}\n")
    js = _write(tmp_path, 'page.js',
                "const got = await api();\ntable(got['rows'], got['total']);\n")
    r = page_contract(router, js)
    assert r['both'] == 2 and r['only_server'] == {} and r['only_js'] == {}


def test_dead_server_key_listed_with_location(tmp_path):
    """A key is returned and read by nobody — a dead contract with a `file:line` position."""
    router = _write(tmp_path, 'router.py',
                    "async def h(r):\n    result = {'rows': rows}\n"
                    "    result['draft'] = d\n    return result\n")
    js = _write(tmp_path, 'page.js', "const got = await api();\ntable(got['rows']);\n")
    r = page_contract(router, js)
    assert r['only_server'] == {'draft': ['router.py:3']}
    assert r['only_js'] == {} and r['both'] == 1


def test_js_key_never_emitted_listed_with_location(tmp_path):
    """The JS reads a key absent from the response — that is an `undefined` in the markup."""
    router = _write(tmp_path, 'router.py', "return {'rows': rows}\n")
    js = _write(tmp_path, 'page.js', "draw(got['rows'], got['items']);\n")
    r = page_contract(router, js)
    assert r['only_js'] == {'items': ['page.js:1']}
    assert r['only_server'] == {} and r['both'] == 1


def test_assignment_style_counts_as_emitted(tmp_path):
    """`result['rows'] = ...` puts a key into the response just like a dict literal."""
    router = _write(tmp_path, 'router.py', "result = {}\nresult['rows'] = rows\n")
    js = _write(tmp_path, 'page.js', "table(got['rows']);\n")
    assert page_contract(router, js)['both'] == 1


def test_router_internal_read_is_not_a_response_key(tmp_path):
    """A `row['from_db']` read inside the router is not a response key: it won't become a dead field."""
    router = _write(tmp_path, 'router.py', "name = row['from_db']\nreturn {}\n")
    js = _write(tmp_path, 'page.js', "const got = await api();\n")
    r = page_contract(router, js)
    assert r['only_server'] == {} and r['only_js'] == {} and r['both'] == 0


def test_double_quotes_and_cyrillic_keys_match(tmp_path):
    """Any quote style, Cyrillic keys — the literals are recognized on both sides."""
    router = _write(tmp_path, 'router.py', 'return {"ключ": 1, \'ok\': 0}\n')
    js = _write(tmp_path, 'page.js', 'if (got["ключ"] && got[\'ok\']) draw();\n')
    r = page_contract(router, js)
    assert r['both'] == 2 and r['only_server'] == {} and r['only_js'] == {}


def test_several_files_merge_and_keep_their_names(tmp_path):
    """A list of files: keys are merged, the position names each key's file."""
    first = _write(tmp_path, 'a_router.py', "return {'alpha': 1}\n")
    second = _write(tmp_path, 'b_router.py', "return {'beta': 2}\n")
    js = _write(tmp_path, 'page.js', "use(got['alpha']);\n")
    r = page_contract([first, second], js)
    assert r['only_server'] == {'beta': ['b_router.py:1']}
    assert r['both'] == 1


# ————— CLI —————


def test_cli_exit_code_counts_the_gap(tmp_path):
    """CLI: a clean contract — 0; one divergence — exit code 1, the count in the output."""
    good_js = _write(tmp_path, 'good.js', "use(got['rows']);\n")
    router = _write(tmp_path, 'router.py', "return {'rows': rows}\n")
    env = {**os.environ, 'PYTHONPATH': str(REPO)}    # layer: PYTHONPATH, the rest — inherited
    ok = subprocess.run([sys.executable, '-m', 'clacoto_tools.page_.page_contract',
                         '--router', str(router), '--js', str(good_js)],
                        cwd=REPO, env=env, capture_output=True, text=True, timeout=30)
    assert ok.returncode == 0 and 'keys matched: 1' in ok.stdout

    dead_router = _write(tmp_path, 'dead.py', "return {'ghost': 1}\n")
    quiet_js = _write(tmp_path, 'quiet.js', "const got = await api();\n")
    bad = subprocess.run([sys.executable, '-m', 'clacoto_tools.page_.page_contract',
                          '--router', str(dead_router), '--js', str(quiet_js)],
                         cwd=REPO, env=env, capture_output=True, text=True, timeout=30)
    assert bad.returncode == 1 and 'diverged: 1' in bad.stdout


def test_cli_both_prints_matched_keys(tmp_path):
    """CLI --both prints the keys present on both sides, not only the gap."""
    router = _write(tmp_path, 'router.py', "return {'rows': rows}\n")
    js = _write(tmp_path, 'page.js', "use(got['rows']);\n")
    env = {**os.environ, 'PYTHONPATH': str(REPO)}
    got = subprocess.run([sys.executable, '-m', 'clacoto_tools.page_.page_contract',
                          '--router', str(router), '--js', str(js), '--both'],
                         cwd=REPO, env=env, capture_output=True, text=True, timeout=30)
    assert got.returncode == 0
    assert "'rows'" in got.stdout and 'matched:' in got.stdout


def _write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding='utf-8')
    return path
