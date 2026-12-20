"""`ssh_fleet` tests: answer keyed by targets, a sleeping host is a record, not an exception. The network is untouched: `ssh_x` is replaced."""
from clacoto_tools.ssh_ import ssh_fleet as mod


# ————— answer shape —————

def test_answers_are_keyed_by_targets_with_params_shared(monkeypatch):
    """Each host answers under the passed target; the script and parameters reach everyone as is."""
    calls = {}

    def fake_ssh_x(target, script, **kw):
        calls[target] = (script, kw)
        return {'code': 0, 'output': target, 'error': ''}

    monkeypatch.setattr(mod, 'ssh_x', fake_ssh_x)
    script = ['echo one', 'echo two']

    got = mod.ssh_fleet_run(['example.net', 7], script, container='stack',
                            args={'TAG': 'v1'}, timeout=42)

    assert set(got) == {'example.net', '7'}          # a numeric target becomes a string
    assert got['example.net']['output'] == 'example.net' and got['7']['output'] == '7'
    for target in ('example.net', '7'):
        seen_script, seen_kw = calls[target]
        assert seen_script == script
        assert seen_kw == {'container': 'stack', 'args': {'TAG': 'v1'},
                           'timeout': 42}


def test_defaults_reach_ssh_x_unchanged(monkeypatch):
    """Without parameters: a string script and `container=''`/`args=None` go as is."""
    calls = []

    def fake_ssh_x(target, script, **kw):
        calls.append((script, kw))
        return {'code': 0, 'output': '', 'error': ''}

    monkeypatch.setattr(mod, 'ssh_x', fake_ssh_x)

    mod.ssh_fleet_run(['example.net'], 'hostnamectl')

    [(script, kw)] = calls
    assert script == 'hostnamectl'
    assert kw == {'container': '', 'args': None, 'timeout': mod.SSH_FLEET_TIMEOUT}


def test_duplicate_targets_collapse_to_one_answer(monkeypatch):
    """One target twice in the list — one key in the answer; find your host by the target string."""
    monkeypatch.setattr(mod, 'ssh_x', lambda target, script, **kw:
                        {'code': 0, 'output': target, 'error': ''})

    got = mod.ssh_fleet_run(['example.net', 'example.net'], 'uptime')

    assert list(got) == ['example.net']
    assert got['example.net']['code'] == 0


# ————— sleeping host —————

def test_dead_host_is_record_not_exception(monkeypatch):
    """A sleeping machine — a `code=-1` record alongside the live ones; the poll of the rest is not broken."""
    def fake_ssh_x(target, script, **kw):
        if target == 'gpu-4':
            raise TimeoutError('ferma sleeps')
        return {'code': 0, 'output': 'up', 'error': ''}

    monkeypatch.setattr(mod, 'ssh_x', fake_ssh_x)

    got = mod.ssh_fleet_run(['example.net', 'gpu-4'], 'uptime')

    assert got['example.net'] == {'code': 0, 'output': 'up', 'error': ''}
    assert got['gpu-4']['code'] == -1
    assert got['gpu-4']['output'] == ''
    assert 'TimeoutError' in got['gpu-4']['error'] and 'ferma sleeps' in got['gpu-4']['error']


def test_all_hosts_dead_still_returns_records(monkeypatch):
    """The whole fleet is gone — the answer is still a dict of records, not an exception."""
    def boom(*a, **kw):
        raise OSError('down')

    monkeypatch.setattr(mod, 'ssh_x', boom)

    got = mod.ssh_fleet_run(['a', 'b'], 'uptime')

    assert {k: v['code'] for k, v in got.items()} == {'a': -1, 'b': -1}


# ————— parallelism decisions —————

def test_empty_fleet_returns_empty_without_calls(monkeypatch):
    """An empty target list — an empty answer; the pool does not hang on zero threads."""
    calls = []
    monkeypatch.setattr(mod, 'ssh_x', lambda *a, **kw: calls.append(1))

    assert mod.ssh_fleet_run([], 'uptime') == {}
    assert calls == []


def test_worker_count_follows_fleet_size_and_cap(monkeypatch):
    """Threads — one per host, but no more than `SSH_FLEET_PARALLEL`."""
    seen = []
    real_pool = mod.ThreadPoolExecutor

    def spy_pool(max_workers=None, **kw):
        seen.append(max_workers)
        return real_pool(max_workers=max_workers, **kw)

    monkeypatch.setattr(mod, 'ThreadPoolExecutor', spy_pool)
    monkeypatch.setattr(mod, 'ssh_x', lambda *a, **kw:
                        {'code': 0, 'output': '', 'error': ''})

    mod.ssh_fleet_run(['h1', 'h2', 'h3'], 'uptime')
    mod.ssh_fleet_run([f'h{i}' for i in range(mod.SSH_FLEET_PARALLEL + 12)], 'uptime')

    assert seen == [3, mod.SSH_FLEET_PARALLEL]
