"""Тесты карты окружений Acme: адреса, базы и заголовки для периметра."""
from acme_.acme_env import (ACME_ENV_DATABASES, acme_env_database, acme_env_explain,
                                  acme_env_headers, acme_env_host, acme_env_map)


def test_acme_env_host_stage_and_prod_differ_by_prefix():
    """Среда разворачивается префиксом: stage — `stage-`, prod — без префикса вовсе."""
    assert acme_env_host('stage', 'api') == 'https://api.stage-example-gateway.com'
    assert acme_env_host('prod', 'api') == 'https://api.example-gateway.com'
    assert acme_env_host('dev', 'dashboard') == 'https://dev-example-gateway.com'
    assert acme_env_host('prod', 'dashboard') == 'https://example-gateway.com'


def test_acme_env_host_non_http_role_has_no_scheme():
    """База — не HTTP-роль: схемы к ней не приклеивают, иначе `mysql` не подключится."""
    assert acme_env_host('stage', 'db') == 'db.stage-example-gateway.com'
    assert acme_env_host('stage', 'db', scheme=False) == 'db.stage-example-gateway.com'


def test_acme_env_host_unknown_env_named():
    """Опечатка в среде называется сразу: запрос не уходит в выдуманный домен."""
    try:
        acme_env_host('qa', 'api')
    except ValueError as exc:
        assert 'qa' in str(exc)
    else:
        raise AssertionError('на среде `qa` ожидалась ошибка, а адрес отдали')


def test_acme_env_host_unknown_role_named():
    """И роли, которой нет в карте, — с перечислением тех, что бывают."""
    try:
        acme_env_host('stage', 'kafka')
    except ValueError as exc:
        assert 'kafka' in str(exc) and 'api' in str(exc)
    else:
        raise AssertionError('на роли `kafka` ожидалась ошибка, а адрес отдали')


def test_acme_env_database_names_are_dashed():
    """Имена баз — с дефисами, как они лежат на сервере; `aggregate` и `aggregate-psp` — одно."""
    assert acme_env_database('apm') == 'acme-apm'
    assert acme_env_database('aggregate') == acme_env_database('aggregate-psp')
    assert set(ACME_ENV_DATABASES.values()) >= {'acme-accounts', 'acme-withdrawal'}


def test_acme_env_explain_reads_cloudflare_1010():
    """Пустой 403 с `1010` объясняется как «не браузер», а не как отказ приложения."""
    text = acme_env_explain(403, 'error code: 1010', 'stage-example-gateway.com')
    assert 'Cloudflare' in text and '1010' in text and 'acme_env_headers' in text
    other = acme_env_explain(500, 'Internal error', 'api.stage-example-gateway.com')
    assert 'Cloudflare' not in other and 'HTTP 500' in other


def test_acme_env_headers_does_not_look_like_python():
    """Заголовки похожи на браузер: с User-Agent и Accepted типом, без `Python-urllib`."""
    head = acme_env_headers({'Authorization': 'Bearer x'})
    assert 'Python' not in head.get('User-Agent', '')
    assert 'application/json' in head.get('Accept', '')
    assert head['Authorization'] == 'Bearer x'


def test_acme_env_map_shows_whole_contour():
    """Карта среды собрана целиком: роли и базы одного контура, прод — без `stage`."""
    contour = acme_env_map('prod')
    assert contour['hosts']['api'] == 'https://api.example-gateway.com'
    assert 'acme-withdrawal' in contour['databases']
    assert not any('stage' in str(value) for value in contour['hosts'].values())
