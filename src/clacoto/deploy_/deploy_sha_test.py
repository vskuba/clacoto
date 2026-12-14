"""Tests for `deploy_sha`: push to surge and sha256 verification — offline.

`npx surge` and `httpx` are stubbed: what is checked is the "did it land and is
it served" decision, not Surge itself. Files live only inside `tmp_path`; the
network is not touched.
"""
import hashlib
import subprocess
import types

import httpx

import clacoto.deploy_.deploy_sha as sha_mod
from clacoto.deploy_.deploy_sha import deploy_sha_push


# ————— hash comparison —————

def test_push_all_files_match_is_ok(tmp_path, monkeypatch):
    """Everything pushed is served byte for byte — `ok`, no errors, files listed by paths from the directory."""
    site = _site(tmp_path, {'index.html': b'abc', 'sub/app.js': b'xyz'})
    _stub(monkeypatch, served=lambda rel: (site / rel).read_bytes())

    res = deploy_sha_push(str(site), 'map.surge.sh')
    assert res['ok'] is True and res['error'] == ''
    assert {one['file'] for one in res['files']} == {'index.html', 'sub/app.js'}
    assert all(one['match'] and one['local'] == _sha((site / one['file']).read_bytes())
               for one in res['files'])


def test_push_flags_stale_file_by_name(tmp_path, monkeypatch):
    """"Pushed, but the old one is served" — the main thing the module is for: the mismatch is named by file."""
    site = _site(tmp_path, {'index.html': b'abc', 'app.js': b'xyz'})
    _stub(monkeypatch, served=lambda rel: (site / rel).read_bytes() if rel != 'index.html' else b'old bytes')

    res = deploy_sha_push(str(site), 'map.surge.sh')
    assert res['ok'] is False and 'mismatch: index.html' == res['error']
    by_name = {one['file']: one for one in res['files']}
    assert by_name['index.html']['match'] is False and by_name['app.js']['match'] is True


def test_push_records_http_status_on_missing_file(tmp_path, monkeypatch):
    """A 404 is served — the hash is empty, the code is recorded, the file counts as mismatched, not skipped."""
    site = _site(tmp_path, {'index.html': b'abc'})
    _stub(monkeypatch, status=404)

    res = deploy_sha_push(str(site), 'map.surge.sh')
    [entry] = res['files']
    assert entry['status'] == 404 and entry['served'] == '' and entry['match'] is False
    assert res['ok'] is False


def test_push_network_failure_is_status_zero(tmp_path, monkeypatch):
    """The network is down — status 0 and a mismatch, not an exception outward: the operator gets a list."""
    site = _site(tmp_path, {'index.html': b'abc'})
    _stub(monkeypatch, boom=httpx.ConnectError('no route'))

    res = deploy_sha_push(str(site), 'map.surge.sh')
    assert res['files'][0]['status'] == 0 and res['ok'] is False


def test_push_of_empty_dir_is_not_ok(tmp_path, monkeypatch):
    """An empty directory — nothing to verify: `ok` is false, a silent "success" is excluded."""
    _stub(monkeypatch, served=lambda rel: b'')
    res = deploy_sha_push(str(tmp_path / 'empty'), 'map.surge.sh')
    assert res['ok'] is False and res['files'] == []


# ————— running surge —————

def test_push_surge_failure_short_circuits_verification(tmp_path, monkeypatch):
    """Surge returned a nonzero code — no comparison: output by the tail, error in words."""
    site = _site(tmp_path, {'index.html': b'abc'})
    _stub(monkeypatch, surge_rc=1, surge_out='push failed' + '!' * 400)

    res = deploy_sha_push(str(site), 'map.surge.sh')
    assert res['ok'] is False and res['files'] == []
    assert res['error'] == 'surge returned 1' and res['pushed'].endswith('!!!!')


def test_push_surge_absent_is_named_error(tmp_path, monkeypatch):
    """No `npx` on the system — this too is an honest error naming the problem, not a crash."""
    site = _site(tmp_path, {'index.html': b'abc'})
    _stub(monkeypatch, surge_raises=FileNotFoundError('npx'))

    res = deploy_sha_push(str(site), 'map.surge.sh')
    assert res['ok'] is False and res['error'] == 'FileNotFoundError'


def test_push_uses_gzip_aware_request_to_host(tmp_path, monkeypatch):
    """Surge serves gzip: fetching must send `Accept-Encoding` and go to `https://host/path`."""
    seen = []
    site = _site(tmp_path, {'sub/app.js': b'xyz'})
    _stub(monkeypatch, served=lambda rel: (site / rel).read_bytes(), spy=seen)

    deploy_sha_push(str(site), 'map.surge.sh')
    [(url, headers)] = seen
    assert url == 'https://map.surge.sh/sub/app.js'
    assert headers['Accept-Encoding'] == 'gzip, deflate'


def test_push_npm_cache_lives_next_to_directory(tmp_path, monkeypatch):
    """The npm cache bypass — its own directory next to the pushed one, not touching the global one."""
    site = _site(tmp_path, {'index.html': b'abc'})
    envs = []
    _stub(monkeypatch, served=lambda rel: (site / rel).read_bytes(), env_spy=envs)

    deploy_sha_push(str(site), 'map.surge.sh')
    assert envs[0]['npm_config_cache'] == str(tmp_path / '.npmcache')
    assert (tmp_path / '.npmcache').is_dir()


# ————— fakes —————

def _site(tmp_path, files):
    """A deploy directory in `tmp_path`: {path_from_directory: bytes}."""
    site = tmp_path / 'site'
    for rel, data in files.items():
        full = site / rel
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_bytes(data)
    (tmp_path / 'empty').mkdir(exist_ok=True)
    return site


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _stub(monkeypatch, served=None, surge_rc=0, surge_out='pushed', surge_raises=None,
          status=200, boom=None, spy=None, env_spy=None):
    """Surge and HTTP together: the push command is fake, file serving comes from `served`/`status`."""
    def fake_run(args, **kw):
        if surge_raises:
            raise surge_raises
        if env_spy is not None:
            env_spy.append(kw.get('env', {}))
        return types.SimpleNamespace(returncode=surge_rc, stdout=surge_out, stderr='')

    def fake_get(url, **kw):
        if spy is not None:
            spy.append((url, kw.get('headers')))
        if boom:
            raise boom
        if served is None:
            return types.SimpleNamespace(status_code=status, content=b'')
        rel = url.partition('://')[2].partition('/')[2]      # https://host/path → path
        return types.SimpleNamespace(status_code=status, content=served(rel))

    monkeypatch.setattr(sha_mod, 'subprocess', types.SimpleNamespace(
        run=fake_run, TimeoutExpired=subprocess.TimeoutExpired))
    monkeypatch.setattr(sha_mod, 'httpx', types.SimpleNamespace(
        get=fake_get, HTTPError=httpx.HTTPError))
