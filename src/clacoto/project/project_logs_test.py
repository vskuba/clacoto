"""`project_logs_test`: parsing curl, the file search, the opensearch delegation, loading the declaration.

There is no network: `opensearch_hits` is substituted, the cookie comes from the `.env` of an
imaginary shop in the tmp root, the log files hold imaginary lines.
"""
import json
from datetime import datetime, timedelta

import pytest

import clacoto_tools.opensearch_.opensearch_ as os_module
from clacoto.project.project_logs import (LogSource, _main, project_logs_curl_cookie,
                                   project_logs_search, project_logs_sources)
from clacoto.project.project_env import EnvRegistry

ENV = EnvRegistry(envs=('dev', 'stage', 'prod'), key_prefix='SHOP',
                  hosts={'opensearch': '{env}os.shop.example'}, http_roles=('opensearch',))

CURL = """curl 'https://dashboards.shop.example/internal/search/strat-1' \\
  -H 'Cookie: session_cookie=abc123; saml_cookie=def456' \\
  -H 'Content-Type: application/json' \\
  -H $'X-Meta: one\\r\\ntwo' \\
  -b 'extra=7' \\
  --compressed
"""


# ------------------------------------------------------------- curl -> cookie

def test_curl_cookie_parses_quotes_and_continuations():
    got = project_logs_curl_cookie(CURL)
    assert got['url'] == 'https://dashboards.shop.example/internal/search/strat-1'
    assert got['cookies'] == {'session_cookie': 'abc123', 'saml_cookie': 'def456', 'extra': '7'}
    assert got['headers']['content-type'] == 'application/json'
    assert '\r\n' in got['headers']['x-meta']


def test_curl_cookie_jar_and_bare_url():
    got = project_logs_curl_cookie("curl https://os.shop.example/api -b jar.txt")
    assert got['cookies'] == {} and got['url'] == 'https://os.shop.example/api'


def test_curl_cookie_escaped_quotes():
    got = project_logs_curl_cookie("curl 'https://x' -H \"Cookie: token='q u'\"")
    assert got['cookies'] == {'token': "'q u'"}


# ------------------------------------------------------------------- a file

@pytest.fixture
def logfile(tmp_path):
    now = datetime.now()
    old = (now - timedelta(days=2)).strftime('%Y-%m-%d %H:%M:%S')
    recent = (now - timedelta(minutes=5)).strftime('%Y-%m-%d %H:%M:%S')
    now_s = now.strftime('%Y-%m-%d %H:%M:%S')
    path = tmp_path / 'app-stage.log'
    path.write_text(
        f'{old} orders ERROR stale\n'
        f'{recent} orders ERROR fresh\n'
        f'{now_s} payments WARN paid\n'
        'a line without a timestamp ERROR\n', encoding='utf-8')
    return tmp_path, path


def test_file_search_query_window_and_tail(logfile):
    tmp, path = logfile
    src = LogSource(kind='file', env='stage', path=str(tmp / 'app-{env}.log'))
    hits = project_logs_search('error', 'stage', since='1h', limit=2, sources=[src])
    assert [h['_source']['line'] for h in hits][-1].endswith('a timestamp ERROR')
    assert all('stale' not in h['_source']['line'] for h in hits)
    assert hits[0]['index'] == str(path)


def test_file_search_service_filter(logfile):
    tmp, _ = logfile
    src = LogSource(kind='file', env='stage', path=str(tmp / 'app-{env}.log'),
                    service_filter='{name}')
    hits = project_logs_search('all', 'stage', service='payments', since='', sources=[src])
    assert len(hits) == 1 and 'paid' in hits[0]['_source']['line']


def test_service_alias_resolves_through_registry(logfile):
    """A repository name reaches the log filter as the canonical service name."""
    tmp, _ = logfile
    pkg = tmp / 'src' / 'clacoto_'
    pkg.mkdir(parents=True)
    (pkg / 'clacoto_services.py').write_text(
        'from clacoto.project.project_services import ServiceRegistry\n'
        "SERVICES = ServiceRegistry(services={'orders': {'repo': 'shop-service-orders'}}, "
        "repo_prefix='shop-service-')\n", encoding='utf-8')
    src = LogSource(kind='file', env='stage', path=str(tmp / 'app-{env}.log'),
                    service_filter='{name}')
    hits = project_logs_search('ERROR', 'stage', service='shop-service-orders',
                               since='', sources=[src], root=str(tmp))
    assert [hit['_source']['line'] for hit in hits] == [
        line for line in (tmp / 'app-stage.log').read_text(encoding='utf-8').splitlines()
        if 'orders' in line and 'ERROR' in line]


def test_unknown_service_lists_the_known_ones(tmp_path):
    """A foreign name is refused with the canonical names, not sent to the backend raw."""
    pkg = tmp_path / 'src' / 'clacoto_'
    pkg.mkdir(parents=True)
    (pkg / 'clacoto_services.py').write_text(
        'from clacoto.project.project_services import ServiceRegistry\n'
        "SERVICES = ServiceRegistry(services={'orders': {'repo': 'shop-service-orders'}})\n",
        encoding='utf-8')
    (tmp_path / 'app-stage.log').write_text('', encoding='utf-8')
    src = LogSource(kind='file', env='stage', path=str(tmp_path / 'app-{env}.log'),
                    service_filter='{name}')
    with pytest.raises(ValueError, match=r"no service .ledger.*orders"):
        project_logs_search('all', 'stage', service='ledger', since='',
                            sources=[src], root=str(tmp_path))


def test_file_search_missing_file(tmp_path):
    src = LogSource(env='dev', path=str(tmp_path / 'nope-{env}.log'))
    with pytest.raises(ValueError, match='there is no log file'):
        project_logs_search('x', 'dev', sources=[src])


def test_pick_and_missing_env(tmp_path):
    (tmp_path / 'app-stage.log').write_text('', encoding='utf-8')
    src = LogSource(env='stage', path=str(tmp_path / 'app-{env}.log'))
    assert project_logs_search('all', 'stage', since='', sources=[src]) == []
    with pytest.raises(ValueError, match='there is no log source for the environment'):
        project_logs_search('x', 'prod', sources=[src])


def test_command_kind_is_extension_point():
    with pytest.raises(ValueError, match='command'):
        project_logs_search('x', 'stage', sources=[LogSource(kind='command', env='stage')])


# ------------------------------------------------------------ opensearch

@pytest.fixture
def os_capture(monkeypatch):
    calls = []

    def fake_hits(index, query='all', env=None, **kw):
        calls.append({'index': index, 'query': query, 'env': env, **kw})
        return [{'index': index, 'id': '1', 'ts': '', '_source': {'message': 'x'}}]

    monkeypatch.setattr(os_module, 'opensearch_hits', fake_hits)
    return calls


def test_os_delegates_index_url_cookie_and_query(os_capture, tmp_path):
    (tmp_path / '.env').write_text('SHOP_STAGE_COOKIE=cookie-value\n', encoding='utf-8')
    src = LogSource(kind='opensearch', env='stage', index_template='shop-{env}-logs-*',
                    url_template='https://{env}os.shop.example', auth_key='cookie',
                    service_filter='serviceName:"{name}"')
    hits = project_logs_search('boom AND timeout', 'stage', service='orders', since='2h',
                               limit=7, sources=[src], env_reg=ENV, root=str(tmp_path))
    call = os_capture[0]
    assert hits and call['index'] == 'shop-stage-logs-*'
    assert call['query'] == '(boom AND timeout) AND serviceName:"orders"'
    assert call['env']['url'] == 'https://stageos.shop.example'
    assert call['env']['cookies']['security_authentication'] == 'cookie-value'
    assert call['time_from'] == 'now-2h' and call['size'] == 7


def test_os_url_from_registry_and_default_config(os_capture):
    src = LogSource(kind='opensearch', env='prod', index_template='shop-{env}-*')
    project_logs_search('all', 'prod', sources=[src], env_reg=ENV, root='/')
    call = os_capture[0]
    assert call['env'] is None                     # the default config of the backend
    assert call['index'] == 'shop-prod-*'          # {env} for prod — no prefix


# ------------------------------------------------------ the declaration and CLI

@pytest.fixture
def project(tmp_path):
    pkg = tmp_path / 'src' / 'clacoto_'
    pkg.mkdir(parents=True)
    (tmp_path / 'app-stage.log').write_text('2030-01-01 00:00:00 orders ERROR boom\n',
                                            encoding='utf-8')
    (pkg / 'clacoto_logs.py').write_text(
        'from project_.project_logs import LogSource\n\n'
        "SHOP_STAGE_FILE = LogSource(kind='file', env='stage',\n"
        f"                        path='{tmp_path}/app-{{env}}.log')\n",
        encoding='utf-8')
    return tmp_path


def test_sources_load_in_declaration_order(project):
    got = project_logs_sources(root=str(project))
    assert len(got) == 1 and got[0].env == 'stage'


def test_sources_without_file_is_empty(tmp_path):
    assert project_logs_sources(root=str(tmp_path)) == []


def test_cli_finds_and_returns_zero(project, capsys):
    assert _main(['boom', '--env', 'stage', '--root', str(project)]) == 0
    assert 'boom' in capsys.readouterr().out


def test_cli_without_hits_is_one(project, capsys):
    assert _main(['nothing-there', '--env', 'stage', '--root', str(project)]) == 1


def test_cli_json_mode(project, capsys):
    assert _main(['boom', '--env', 'stage', '--root', str(project), '--json']) == 0
    row = json.loads(capsys.readouterr().out.strip())
    assert row['_source']['line'].endswith('boom')
