"""`project_logs_test`: разбор curl, поиск по файлу, делегирование opensearch, загрузка объявления.

Сети нет: `opensearch_hits` подменяется, cookie — из `.env` вымышленного магазина в
tmp-корне, файлы логов — с выдуманными строками.
"""
import json
from datetime import datetime, timedelta

import pytest

import opensearch_.opensearch_ as os_module
from project_.project_logs import (LogSource, _main, project_logs_curl_cookie,
                                   project_logs_search, project_logs_sources)
from project_.project_env import EnvRegistry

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


# ------------------------------------------------------------------- файл

@pytest.fixture
def logfile(tmp_path):
    now = datetime.now()
    old = (now - timedelta(days=2)).strftime('%Y-%m-%d %H:%M:%S')
    recent = (now - timedelta(minutes=5)).strftime('%Y-%m-%d %H:%M:%S')
    now_s = now.strftime('%Y-%m-%d %H:%M:%S')
    path = tmp_path / 'app-stage.log'
    path.write_text(
        f'{old} orders ERROR старый\n'
        f'{recent} orders ERROR свежий\n'
        f'{now_s} payments WARN paid\n'
        'строка без времени ERROR\n', encoding='utf-8')
    return tmp_path, path


def test_file_search_query_window_and_tail(logfile):
    tmp, path = logfile
    src = LogSource(kind='file', env='stage', path=str(tmp / 'app-{env}.log'))
    hits = project_logs_search('error', 'stage', since='1h', limit=2, sources=[src])
    assert [h['_source']['line'] for h in hits][-1].endswith('без времени ERROR')
    assert all('старый' not in h['_source']['line'] for h in hits)
    assert hits[0]['index'] == str(path)


def test_file_search_service_filter(logfile):
    tmp, _ = logfile
    src = LogSource(kind='file', env='stage', path=str(tmp / 'app-{env}.log'),
                    service_filter='{name}')
    hits = project_logs_search('all', 'stage', service='payments', since='', sources=[src])
    assert len(hits) == 1 and 'paid' in hits[0]['_source']['line']


def test_file_search_missing_file(tmp_path):
    src = LogSource(env='dev', path=str(tmp_path / 'nope-{env}.log'))
    with pytest.raises(ValueError, match='файла логов нет'):
        project_logs_search('x', 'dev', sources=[src])


def test_pick_and_missing_env(tmp_path):
    (tmp_path / 'app-stage.log').write_text('', encoding='utf-8')
    src = LogSource(env='stage', path=str(tmp_path / 'app-{env}.log'))
    assert project_logs_search('all', 'stage', since='', sources=[src]) == []
    with pytest.raises(ValueError, match='источника логов среды'):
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
    assert call['env'] is None                     # конфиг по умолчанию бэкенда
    assert call['index'] == 'shop-prod-*'          # {env} у прода — без префикса


# ------------------------------------------------------ объявление и CLI

@pytest.fixture
def project(tmp_path):
    pkg = tmp_path / 'src' / 'project_ai_'
    pkg.mkdir(parents=True)
    (tmp_path / 'app-stage.log').write_text('2030-01-01 00:00:00 orders ERROR boom\n',
                                            encoding='utf-8')
    (pkg / 'project_ai_logs.py').write_text(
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
    assert _main(['ничего-нет', '--env', 'stage', '--root', str(project)]) == 1


def test_cli_json_mode(project, capsys):
    assert _main(['boom', '--env', 'stage', '--root', str(project), '--json']) == 0
    row = json.loads(capsys.readouterr().out.strip())
    assert row['_source']['line'].endswith('boom')
