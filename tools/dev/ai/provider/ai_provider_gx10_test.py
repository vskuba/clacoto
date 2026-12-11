"""
Имя модели в теле запроса: `raw_model` и его места применения.

vLLM принимает только имя, под которым поднял модель, и на реестровый хвост
(`qwen-large`) отвечает 404; llama.cpp принимал любое. Тест проверяет правило
выбора имени (`GX10_<РАЗМЕР>_MODEL` > `GX10_MODEL` > имя как есть) и то, что
сырые сборщики тела (`translate_review._ask`, `ai_vision`) берут имя у
стратегии, а не подставляют реестровое или своё ad-hoc.

Сервера здесь нет: HTTP подменён, картинки — синтетические. Живой проход —
отдельной проверкой на стенде.

Заодно здесь тело запроса, которое собирает `model_get`: GBNF-грамматика
должна ехать обоим стекам сразу (`grammar` для llama.cpp,
`structured_outputs` для vLLM), а потолок размышлений
`thinking_token_budget` — лежать в запросе всегда, с грамматикой и без.
И ключ к адресу — сперва свой по размеру (`GX10_<РАЗМЕР>_API_KEY`, как у
фермы с vLLM), без переопределения — общий `GX10_API_KEY`.
"""
import io

import pytest
from PIL import Image

import httpx

from ai.framework.ai_framework_model import AiFrameworkModel
import ai.provider.ai_provider_gx10 as gx10
from ai.provider.ai_provider_gx10 import AI_PROVIDER_GX10_THINKING_BUDGET
from ai.vision import ai_vision
from ai.provider.ai_provider_registry import ai_provider_registry_get
import translate_.translate_review as tr


def test_raw_model_other_provider_passthrough():
    """Чужие сервисы кладут в запрос реестровое имя без изменений."""
    provider = ai_provider_registry_get('openrouter/deepseek/deepseek-v4-flash-0731')
    assert provider.raw_model('deepseek/deepseek-v4-flash-0731') == 'deepseek/deepseek-v4-flash-0731'


def test_raw_model_gx10_served_name(monkeypatch):
    """`GX10_MODEL` важнее реестрового хвоста: vLLM другого не знает."""
    monkeypatch.delenv('GX10_LARGE_MODEL', raising=False)
    monkeypatch.setenv('GX10_MODEL', 'qwen3.8-flash-next')
    provider = ai_provider_registry_get('gx10/qwen-large')
    assert provider.raw_model('qwen-large') == 'qwen3.8-flash-next'


def test_raw_model_gx10_per_size_wins(monkeypatch):
    """Переопределение по размеру бьёт общий `GX10_MODEL`."""
    monkeypatch.setenv('GX10_MODEL', 'qwen3.8-flash-next')
    monkeypatch.setenv('GX10_LARGE_MODEL', 'served-large')
    provider = ai_provider_registry_get('gx10/qwen-large')
    assert provider.raw_model('qwen-large') == 'served-large'


def test_raw_model_gx10_fallback(monkeypatch):
    """Ни одной переменной нет — имя из реестра, как было при llama.cpp."""
    monkeypatch.delenv('GX10_MODEL', raising=False)
    monkeypatch.delenv('GX10_LARGE_MODEL', raising=False)
    provider = ai_provider_registry_get('gx10/qwen-large')
    assert provider.raw_model('qwen-large') == 'qwen-large'


class _Resp:
    status_code = 200

    @staticmethod
    def json():
        return {'choices': [{'message': {'content': 'ok'}}]}

    @staticmethod
    def raise_for_status():
        pass


def test_ask_uses_raw_model_and_no_retry(monkeypatch):
    """`_ask`: имя из стратегии в теле, одного запроса хватает — `/models` не зовём."""
    monkeypatch.delenv('GX10_LARGE_MODEL', raising=False)
    monkeypatch.setenv('GX10_MODEL', 'served-x')
    monkeypatch.setenv('GX10_LARGE_API_URL', 'http://gx10.test/v1')
    monkeypatch.setenv('GX10_API_KEY', 'k')
    posts = []

    def fake_post(url, json=None, **_kw):
        posts.append((url, json))
        return _Resp()

    def fake_get(*_a, **_kw):
        raise AssertionError('retry на /models больше не нужен')

    monkeypatch.setattr(tr.httpx, 'post', fake_post)
    monkeypatch.setattr(tr.httpx, 'get', fake_get)

    assert tr._ask('gx10/qwen-large', 'вопрос', 5) == 'ok'
    assert len(posts) == 1
    assert posts[0][1]['model'] == 'served-x'


class _FakeAsyncClient:
    """Подмена `httpx.AsyncClient` для `ai_vision`: тот же контракт, без сети."""

    def __init__(self, **_kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def post(self, url, json=None, **_kw):
        _FakeAsyncClient.sent.append(json)
        return _Resp()


def test_vision_body_uses_raw_model(monkeypatch):
    """`ai_vision` кладёт в `body['model']` имя от стратегии, а не реестровый хвост."""
    monkeypatch.delenv('GX10_LARGE_MODEL', raising=False)
    monkeypatch.setenv('GX10_MODEL', 'served-x')
    monkeypatch.setenv('GX10_LARGE_API_URL', 'http://gx10.test/v1')
    monkeypatch.setenv('GX10_API_KEY', 'k')
    monkeypatch.setenv('AI_VISION_MODEL_NAME', 'gx10/qwen-large')

    _FakeAsyncClient.sent = []
    monkeypatch.setattr(ai_vision, 'httpx', type('_m', (), {'AsyncClient': _FakeAsyncClient}))

    img = io.BytesIO()
    Image.new('RGB', (8, 8)).save(img, 'PNG')
    assert ai_vision.ai_vision_describe_wait(img.getvalue()) == 'ok'
    assert len(_FakeAsyncClient.sent) == 1
    assert _FakeAsyncClient.sent[0]['model'] == 'served-x'


def test_model_get_grammar_sends_both_stacks(monkeypatch):
    """GBNF едет обоим стекам: `grammar` — llama.cpp, `structured_outputs` — vLLM."""
    extra = _gx10_extra_body(monkeypatch, gbnf='root ::= "pong"')
    assert extra['grammar'] == 'root ::= "pong"'
    assert extra['structured_outputs'] == {'grammar': 'root ::= "pong"'}
    # Куда идёт грамматика, там thinking гасится — независимо от просьбы шага.
    assert extra['chat_template_kwargs']['enable_thinking'] is False
    assert extra['thinking_token_budget'] == AI_PROVIDER_GX10_THINKING_BUDGET


def test_model_get_without_grammar_still_caps_thinking(monkeypatch):
    """Без грамматики запрос свободен, но потолок размышлений в нём как был."""
    extra = _gx10_extra_body(monkeypatch, gbnf='')
    assert 'grammar' not in extra and 'structured_outputs' not in extra
    assert extra['thinking_token_budget'] == AI_PROVIDER_GX10_THINKING_BUDGET


def test_raw_endpoint_gx10_per_size_key_wins(monkeypatch):
    """`GX10_<РАЗМЕР>_API_KEY` важнее общего: у qwen4 на vLLM свой ключ."""
    monkeypatch.setenv('GX10_API_KEY', 'common-k')
    monkeypatch.setenv('GX10_QWEN4_API_KEY', 'qwen4-k')
    monkeypatch.setenv('GX10_QWEN4_API_URL', 'http://qwen4.test/v1')
    url, key = ai_provider_registry_get('gx10/qwen4').raw_endpoint(
        'qwen4')
    assert (url, key) == ('http://qwen4.test/v1', 'qwen4-k')


def test_raw_endpoint_gx10_common_key_fallback(monkeypatch):
    """Переопределения по размеру нет — общий `GX10_API_KEY`, как было."""
    monkeypatch.setenv('GX10_API_KEY', 'common-k')
    monkeypatch.delenv('GX10_QWEN4_API_KEY', raising=False)
    _, key = ai_provider_registry_get('gx10/qwen4').raw_endpoint(
        'qwen4')
    assert key == 'common-k'


def test_model_get_gx10_per_size_key_wins(monkeypatch):
    """Сборка модели берёт ключ по тому же правилу: размер бьёт общий."""
    kwargs = _gx10_provider_kwargs(monkeypatch, per_size_key='qwen4-k')
    assert kwargs['api_key'] == 'qwen4-k'
    assert kwargs['base_url'] == 'http://qwen4.test/v1'


def test_model_get_gx10_common_key_fallback(monkeypatch):
    """Ни одного `GX10_<РАЗМЕР>_API_KEY` — в провайдер ложится общий ключ."""
    kwargs = _gx10_provider_kwargs(monkeypatch, per_size_key='')
    assert kwargs['api_key'] == 'common-k'


def _gx10_extra_body(monkeypatch, gbnf: str) -> dict:
    """Собрать модель стратегией gx10 без сети и вернуть её `extra_body`."""
    monkeypatch.setenv('GX10_LARGE_API_URL', 'http://gx10.test/v1')
    monkeypatch.setenv('GX10_API_KEY', 'k')
    monkeypatch.delenv('GX10_LARGE_MODEL', raising=False)
    monkeypatch.delenv('GX10_MODEL', raising=False)

    run = AiFrameworkModel(name='gx10/qwen-large', prompt_user='', prompt_system='',
                           user_id=0, request_uuid='', session_uuid='',
                           gbnf_grammar=gbnf)
    settings = ai_provider_registry_get('gx10/qwen-large').model_get('qwen-large', run).settings
    return settings['extra_body'] if isinstance(settings, dict) else settings.extra_body


def _gx10_provider_kwargs(monkeypatch, per_size_key: str) -> dict:
    """
    Собрать модель стратегией gx10 без сети, перехватив доводы `OpenAIProvider`.

    Провайдер в модели наружу не торчит, поэтому подменяется обёрткой над
    настоящим: доводы записываются, а собирается тот же объект.
    """
    monkeypatch.setenv('GX10_API_KEY', 'common-k')
    monkeypatch.setenv('GX10_QWEN4_API_URL', 'http://qwen4.test/v1')
    if per_size_key:
        monkeypatch.setenv('GX10_QWEN4_API_KEY', per_size_key)
    else:
        monkeypatch.delenv('GX10_QWEN4_API_KEY', raising=False)
    monkeypatch.delenv('GX10_MODEL', raising=False)
    monkeypatch.delenv('GX10_QWEN4_MODEL', raising=False)

    seen: dict = {}
    real = gx10.OpenAIProvider

    def capture(**kwargs):
        seen.update(kwargs)
        return real(**kwargs)

    monkeypatch.setattr(gx10, 'OpenAIProvider', capture)
    run = AiFrameworkModel(name='gx10/qwen4', prompt_user='',
                           prompt_system='', user_id=0, request_uuid='',
                           session_uuid='')
    ai_provider_registry_get('gx10/qwen4').model_get(
        'qwen4', run)
    return seen
