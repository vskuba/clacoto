"""Тесты `logging_secret`: вырезание секретов из текста журнала — чистые регэкспы, офлайн.

Проверяются все приметы секрета из шапки модуля: ключ JSON из списка, пароль в
строке подключения и значение секретного заголовка (со словом-схемой и без). Плюс
договоренности: метка `•••`, вырезается значение, а не строка, не-строка
возвращается как есть.
"""
import json
import sys
from pathlib import Path

# pytest подсовывает в sys.path каталог этого файла, и `import logging_` спотыкается
# о соседний `logging_.py`; разворачиваем пути так же, как делают сами модули слоя.
_here = str(Path(__file__).resolve().parent)
sys.path[:] = [item for item in sys.path if item not in ('', '.', _here)]
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import clacoto_path  # noqa: F401,E402  — сам раскладывает hooks/, scripts/ и tools/* по пути

import pytest

from logging_.logging_secret import (
    LOGGING_SECRET_MARK,
    LOGGING_SECRET_KEYS,
    logging_secret_clean,
)


def test_mark_is_three_dots_not_stars():
    """Метка — три точки: звёздочки встречаются в самих значениях и читались бы как данные."""
    assert LOGGING_SECRET_MARK == '•••'
    assert '*' not in LOGGING_SECRET_MARK


def test_json_pairs_masked_for_every_secret_key():
    """Каждый ключ из списка маскируется; структура и имя поля остаются видны."""
    for key in LOGGING_SECRET_KEYS:
        text = f'{{"{key}": "s3cret"}}'
        assert logging_secret_clean(text) == f'{{"{key}": "•••"}}', key


def test_secret_key_matched_as_substring_case_insensitive():
    """Сравнение вхождением и без учёта регистра: `companion_password` и `access_token` подходят."""
    assert logging_secret_clean('{"companion_PASSWORD": "x"}') == '{"companion_PASSWORD": "•••"}'
    assert logging_secret_clean('{"access_token": "abc"}') == '{"access_token": "•••"}'


def test_non_secret_fields_untouched():
    """Поля вне списка — как лежали: журнал сохраняет структуру и контекст."""
    text = '{"user": "vasya", "id": 42, "host": "example.com"}'
    assert logging_secret_clean(text) == text


def test_plain_key_value_is_not_a_secret_sign():
    """Приметы три (JSON-пара, строка подключения, заголовок); `password=123` — не имя
    заголовка и не JSON-пара, не чертится."""
    assert logging_secret_clean('password=123') == 'password=123'


def test_json_value_with_special_chars_masked_whole():
    """Двоеточия, слеши и пробелы внутри значения — всё равно одно секретное значение."""
    assert logging_secret_clean('{"token": "ab:cd/ef gh"}') == '{"token": "•••"}'


def test_url_password_masked_user_and_host_kept():
    """`scheme://user:pass@host` — вырезан только пароль, хост и пользователь видны."""
    assert logging_secret_clean('socks5://user:pass@host:1080') == 'socks5://user:•••@host:1080'


def test_url_inside_json_value_masked_by_url_rule():
    """Строка подключения значением JSON-поля: ключ не секретный, а пароль в адресе вырезается."""
    assert logging_secret_clean('{"db": "mysql://u:p#1@h:3306/db"}') == '{"db": "mysql://u:•••@h:3306/db"}'


def test_url_without_password_untouched():
    """Где пароля нет, чертить нечего: адрес остаётся читаемым целиком."""
    assert logging_secret_clean('https://example.com/a/b') == 'https://example.com/a/b'
    assert logging_secret_clean('{"url": "http://host/path"}') == '{"url": "http://host/path"}'


def test_escaped_json_inside_json_masked():
    """JSON строкой внутри другого JSON: экранированные кавычки ключа и значения не сбивают правило."""
    text = json.dumps({'inner': '{"api_key": "abc"}'})
    assert logging_secret_clean(text) == text.replace('abc', '•••')


def test_several_secrets_in_one_text_all_masked():
    """Несколько секретов разными правилами в одной строке — вычищены все."""
    text = '{"token": "t1"} и socks5://u:p@h, ещё {"api_key":"k2"}'
    assert logging_secret_clean(text) == '{"token": "•••"} и socks5://u:•••@h, ещё {"api_key":"•••"}'


def test_non_string_returned_as_is():
    """Звать на числе, `None` или bytes законно: значение возвращается нетронутым."""
    for value in (None, 42, {'a': 1}, b'x{"token":"z"}'):
        assert logging_secret_clean(value) is value


def test_empty_string_returned_empty():
    assert logging_secret_clean('') == ''


def test_json_value_with_escaped_quote_masked_whole():
    """Значение `a\\"b` (внутри JSON-строки) обязано исчезнуть целиком, а не только головка `a`."""
    cleaned = logging_secret_clean('{"password": "a\\"b"}')
    assert cleaned == '{"password": "•••"}'


def test_header_value_masked_scheme_kept():
    """Значение заголовка режется со словом-схемой: `Authorization: Bearer abc` → `Authorization: Bearer •••`."""
    assert logging_secret_clean('Authorization: Bearer abc123') == 'Authorization: Bearer •••'
    assert logging_secret_clean('{"Authorization": "Bearer abc123"}') == '{"Authorization": "Bearer •••"}'


def test_header_names_masked_case_insensitive():
    """Все имена заголовков правила, в любом регистре, и в JSON-паре, и в строке."""
    for name in ('proxy-authorization', 'authorization', 'proxy', 'set-cookie',
                 'cookie', 'x-api-key', 'api-key', 'x-auth-token'):
        assert logging_secret_clean(f'{name}: secret-value') == f'{name}: •••', name
        assert logging_secret_clean(f'{{"{name}": "secret-value"}}') == f'{{"{name}": "•••"}}', name
    assert logging_secret_clean('AUTHORIZATION: Bearer abc') == 'AUTHORIZATION: Bearer •••'


def test_header_url_value_masked_whole():
    """URL с паролем в значении заголовка Proxy — всё значение один секрет, схема не нужна."""
    assert logging_secret_clean('Proxy: http://user:pass@host:8080') == 'Proxy: •••'


def test_header_in_escaped_json_masked():
    """Заголовок внутри JSON-строки (экранированные кавычки) режется со своей схемой."""
    text = json.dumps({'headers': '{"Authorization": "Bearer xyz789"}'})
    assert logging_secret_clean(text) == text.replace('xyz789', '•••')


def test_header_array_value_masked_json_stays_valid():
    """Symfony пишет заголовки массивом: первый элемент режется, JSON остаётся валидным."""
    import json
    out = logging_secret_clean('{"authorization":["Bearer abc123"],"cookie": ["a=b"],"x":1}')
    assert 'abc123' not in out and 'a=b' not in out
    assert json.loads(out)['authorization'] == ['Bearer •••']
    esc = logging_secret_clean(json.dumps({'msg': json.dumps({'authorization': ['Bearer zz']})}))
    assert 'zz' not in esc and json.loads(json.loads(esc)['msg'])['authorization'] == ['Bearer •••']
