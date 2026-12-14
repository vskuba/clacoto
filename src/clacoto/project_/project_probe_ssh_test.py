"""`project_probe_ssh_test`: `ssh_x` is substituted — the script, the packing of the code and the error tail are what is checked.

No ssh/docker on a foreign machine is needed here: what matters are the decisions of the module —
the code travels as the value of `CLACOTO_CODE` (it is absent from the script), a body with `await`
wraps by the same rule as `project_probe`, the container name is escaped in the script, code
starting with `$` is not parsed as an environment reference, and a foreign return code raises
`RuntimeError` with a stderr tail.
"""
import pytest

import clacoto.project_.project_probe_ssh as mod


def _ssh(monkeypatch, rc=0, out='ok\n', err=''):
    """`ssh_x` is a double that records the calls; the return value is the list (target, script, args)."""
    seen = []

    def ssh_x(target, script, *, container='', args=None, **kw):
        seen.append((target, script, args))
        return {'code': rc, 'output': out, 'error': err}

    monkeypatch.setattr(mod, 'ssh_x', ssh_x)
    return seen


# ————— packing and delivering the code —————

def test_plain_code_delivered_as_value_not_in_script(tmp_path, monkeypatch):
    seen = _ssh(monkeypatch)
    answer = mod.project_probe_ssh('print(1)', 'host')
    target, script, args = seen[0]
    assert answer == 'ok\n' and target == 'host'
    assert args == {'CLACOTO_CODE': 'print(1)'}
    joined = '\n'.join(script)
    assert 'print(1)' not in joined                           # the code travels only as a value
    assert 'printf %s "$CLACOTO_CODE" > "$TMP"' in joined
    assert 'rm -f "$TMP"' in joined and 'exit $rc' in joined  # the temporary file is removed


def test_await_body_is_wrapped_in_coroutine(tmp_path, monkeypatch):
    seen = _ssh(monkeypatch)
    mod.project_probe_ssh('x = await f()', 'host')
    code = seen[0][2]['CLACOTO_CODE']
    assert 'async def _main():\n    x = await f()' in code
    assert 'asyncio.run(_main())' in code


def test_code_dollar_on_start_is_not_an_environment_reference():
    assert mod._dollar('$HOME/x') == '\n$HOME/x'              # python does not care about a leading newline
    assert mod._dollar('print(1)') == 'print(1)'


def test_wrap_leaves_plain_code_alone():
    assert mod._wrap('print(1)') == 'print(1)'
    assert mod._wrap('') == ''


# ————— the script that looks the container up —————

def test_container_name_is_quoted_in_the_script(tmp_path, monkeypatch):
    seen = _ssh(monkeypatch)
    mod.project_probe_ssh('print(1)', 'host', container='evil;rm -rf /')
    joined = '\n'.join(seen[0][1])
    assert "'evil;rm -rf /'" in joined                        # shlex, not an insertion into the shell
    assert 'grep -m1 --' in joined                            # and by a substring among the raised ones


def test_lookup_falls_from_exact_name_to_substring(tmp_path, monkeypatch):
    seen = _ssh(monkeypatch)
    mod.project_probe_ssh('print(1)', 'host', container='uvicorn')
    joined = '\n'.join(seen[0][1])
    assert 'docker inspect -f "{{.Name}}" uvicorn' in joined  # the exact name first
    assert 'docker ps --format "{{.Names}}"' in joined        # absent — a substring then
    assert 'exit 3' in joined                                 # neither here nor there — a word to stderr


# ————— a foreign return code —————

def test_nonzero_remote_code_raises_with_stderr_tail(tmp_path, monkeypatch):
    _ssh(monkeypatch, rc=3, err='the container is not raised')
    with pytest.raises(RuntimeError, match='prod answered 3'):
        mod.project_probe_ssh('print(1)', 'host')


def test_stderr_tail_is_capped_at_500_chars(tmp_path, monkeypatch):
    _ssh(monkeypatch, rc=1, err='E' * 2000)
    with pytest.raises(RuntimeError) as err:
        mod.project_probe_ssh('print(1)', 'host')
    assert 'E' * 500 in str(err.value) and 'E' * 501 not in str(err.value)


def test_error_falls_back_to_output_when_stderr_empty(tmp_path, monkeypatch):
    _ssh(monkeypatch, rc=7, out='something on stdout', err='')
    with pytest.raises(RuntimeError, match='something on stdout'):
        mod.project_probe_ssh('print(1)', 'host')
