"""
Model name in the request body: `raw_model` and its places of use.

vLLM accepts only the name it raised the model under, and answers the registry tail
(`qwen-large`) with 404; llama.cpp accepted any. The test checks the name
selection rule (`LLM_<SIZE>_MODEL` > `LLM_MODEL` > name as is) and that
raw body assemblers (`translate_review._ask`, `ai_vision`) take the name from
the strategy, not substituting the registry one or an ad-hoc own.

Also here the compatibility rule for old deployments: a machine-shaped prefix
(`xx9/…`) in the model name and machine-shaped env variables resolve to this
same strategy — a config written years ago keeps answering unedited.

No server here: HTTP is stubbed, images are synthetic. A live pass —
a separate check on the stand.

Also here the request body assembled by `model_get`: the GBNF grammar
must go to both stacks at once (`grammar` for llama.cpp,
`structured_outputs` for vLLM), and the thinking ceiling
`thinking_token_budget` — lie in the request always, with and without grammar.
And the address key — first own per size (`LLM_<SIZE>_API_KEY`, as for
the vLLM farm), without an override — the common `LLM_API_KEY`.
"""
import io
import os

import pytest
from PIL import Image

import httpx

from clacoto_tools.ai_.ai_local import AI_LOCAL_SHAPE
from clacoto_tools.config_.config_local import config_local_default
import clacoto_tools.ai_.ai_local as ai_local


def test_raw_model_other_provider_passthrough():
    """Foreign services put the registry name into the request unchanged."""
    provider = ai_provider_registry_get('openrouter/deepseek/deepseek-v4-flash-0731')
    assert provider.raw_model('deepseek/deepseek-v4-flash-0731') == 'deepseek/deepseek-v4-flash-0731'


def test_raw_model_local_served_name(monkeypatch):
    """`LLM_MODEL` beats the registry tail: vLLM knows no other."""
    _clean_env(monkeypatch)
    monkeypatch.setenv('LLM_MODEL', 'qwen3.8-flash-next')
    provider = ai_provider_registry_get('local/qwen-large')
    assert provider.raw_model('qwen-large') == 'qwen3.8-flash-next'


def test_raw_model_local_per_size_wins(monkeypatch):
    """The per-size override beats the common `LLM_MODEL`."""
    _clean_env(monkeypatch)
    monkeypatch.setenv('LLM_MODEL', 'qwen3.8-flash-next')
    monkeypatch.setenv('LLM_LARGE_MODEL', 'served-large')
    provider = ai_provider_registry_get('local/qwen-large')
    assert provider.raw_model('qwen-large') == 'served-large'


def test_raw_model_local_fallback(monkeypatch):
    """Not a single variable — the registry name, as it was under llama.cpp."""
    _clean_env(monkeypatch)
    provider = ai_provider_registry_get('local/qwen-large')
    assert provider.raw_model('qwen-large') == 'qwen-large'


def test_legacy_machine_prefix_is_local(monkeypatch):
    """An old deployment name — same strategy: its variables are in the environment."""
    _clean_env(monkeypatch)
    monkeypatch.setenv('XX9_LARGE_API_URL', 'http://xx9.test/v1')
    provider = ai_provider_registry_get('xx9/qwen-large')
    assert provider is not None and provider.name == 'local'
    assert provider.raw_endpoint('qwen-large')[0] == 'http://xx9.test/v1'


def test_legacy_machine_env_fallback(monkeypatch):
    """New model name, old variables: while `LLM_*` are silent, machine-shaped ones answer."""
    _clean_env(monkeypatch)
    monkeypatch.setenv('XX9_MODEL', 'served-legacy')
    monkeypatch.setenv('XX9_LARGE_API_URL', 'http://xx9.test/v1')
    provider = ai_provider_registry_get('local/qwen-large')
    assert provider.raw_model('qwen-large') == 'served-legacy'
    assert provider.raw_endpoint('qwen-large') == ('http://xx9.test/v1', '')


def test_unfamiliar_wordless_prefix_refused(monkeypatch):
    """A prefix without the machine shape and without variables stays unfamiliar."""
    _clean_env(monkeypatch)
    assert ai_provider_registry_get('mystery/qwen-large') is None


def test_ask_uses_raw_model_and_no_retry(monkeypatch):
    """`_ask`: the strategy name in the body, one request is enough — `/models` not called."""
    _clean_env(monkeypatch)
    monkeypatch.setenv('LLM_MODEL', 'served-x')
    monkeypatch.setenv('LLM_LARGE_API_URL', 'http://local.test/v1')
    monkeypatch.setenv('LLM_API_KEY', 'k')
    posts = []

    def fake_post(url, json=None, **_kw):
        posts.append((url, json))
        return _Resp()

    def fake_get(*_a, **_kw):
        raise AssertionError('retry on /models is no longer needed')

    monkeypatch.setattr(tr.httpx, 'post', fake_post)
    monkeypatch.setattr(tr.httpx, 'get', fake_get)

    assert tr._ask('local/qwen-large', 'question', 5) == 'ok'
    assert len(posts) == 1
    assert posts[0][1]['model'] == 'served-x'


def test_vision_body_uses_raw_model(monkeypatch):
    """`ai_vision` puts the strategy name into `body['model']`, not the registry tail."""
    _clean_env(monkeypatch)
    monkeypatch.setenv('LLM_MODEL', 'served-x')
    monkeypatch.setenv('LLM_LARGE_API_URL', 'http://local.test/v1')
    monkeypatch.setenv('LLM_API_KEY', 'k')
    monkeypatch.setenv('AI_VISION_MODEL_NAME', 'local/qwen-large')

    _FakeAsyncClient.sent = []
    monkeypatch.setattr(ai_vision, 'httpx', type('_m', (), {'AsyncClient': _FakeAsyncClient}))

    img = io.BytesIO()
    Image.new('RGB', (8, 8)).save(img, 'PNG')
    assert ai_vision.ai_vision_describe_wait(img.getvalue()) == 'ok'
    assert len(_FakeAsyncClient.sent) == 1
    assert _FakeAsyncClient.sent[0]['model'] == 'served-x'


def test_model_get_grammar_sends_both_stacks(monkeypatch):
    """GBNF goes to both stacks: `grammar` — llama.cpp, `structured_outputs` — vLLM."""
    extra = _local_extra_body(monkeypatch, gbnf='root ::= "pong"')
    assert extra['grammar'] == 'root ::= "pong"'
    assert extra['structured_outputs'] == {'grammar': 'root ::= "pong"'}
    # Where the grammar goes, thinking is extinguished — regardless of the step's request.
    assert extra['chat_template_kwargs']['enable_thinking'] is False
    assert extra['thinking_token_budget'] == AI_PROVIDER_LOCAL_THINKING_BUDGET


def test_model_get_without_grammar_still_caps_thinking(monkeypatch):
    """Without grammar the request is free, but the thinking ceiling is still in it."""
    extra = _local_extra_body(monkeypatch, gbnf='')
    assert 'grammar' not in extra and 'structured_outputs' not in extra
    assert extra['thinking_token_budget'] == AI_PROVIDER_LOCAL_THINKING_BUDGET


def test_raw_endpoint_local_per_size_key_wins(monkeypatch):
    """`LLM_<SIZE>_API_KEY` beats the common one: the farm on vLLM has its own key."""
    _clean_env(monkeypatch)
    monkeypatch.setenv('LLM_API_KEY', 'common-k')
    monkeypatch.setenv('LLM_QWEN4_API_KEY', 'qwen4-k')
    monkeypatch.setenv('LLM_QWEN4_API_URL', 'http://qwen4.test/v1')
    url, key = ai_provider_registry_get('local/qwen4').raw_endpoint(
        'qwen4')
    assert (url, key) == ('http://qwen4.test/v1', 'qwen4-k')


def test_raw_endpoint_local_common_key_fallback(monkeypatch):
    """No per-size override — the common `LLM_API_KEY`, as it was."""
    _clean_env(monkeypatch)
    monkeypatch.setenv('LLM_API_KEY', 'common-k')
    _, key = ai_provider_registry_get('local/qwen4').raw_endpoint(
        'qwen4')
    assert key == 'common-k'


def test_model_get_local_per_size_key_wins(monkeypatch):
    """Model assembly takes the key by the same rule: size beats common."""
    kwargs = _local_provider_kwargs(monkeypatch, per_size_key='qwen4-k')
    assert kwargs['api_key'] == 'qwen4-k'
    assert kwargs['base_url'] == 'http://qwen4.test/v1'


def test_model_get_local_common_key_fallback(monkeypatch):
    """Not a single `LLM_<SIZE>_API_KEY` — the common key goes into the provider."""
    kwargs = _local_provider_kwargs(monkeypatch, per_size_key='')
    assert kwargs['api_key'] == 'common-k'


# ————— the machine file and the legacy config file —————

def test_legacy_machine_config_file_answers_without_env(tmp_path, monkeypatch):
    """An old deployment keeps its variables in `~/.claude/<machine>.env`, not exported — still answers."""
    _clean_env(monkeypatch)
    box = tmp_path / '.claude'
    box.mkdir()
    (box / 'xx9.env').write_text(
        'XX9_LARGE_API_URL=http://legacy.test/v1\nXX9_API_KEY=legacy-k\nXX9_MODEL=served-large\n',
        encoding='utf-8')
    assert ai_local.ai_local_env('LARGE_API_URL') == 'http://legacy.test/v1'
    assert ai_local.ai_local_env('API_KEY') == 'legacy-k'
    provider = ai_provider_registry_get('xx9/qwen-large')
    assert isinstance(provider, local.AiProviderLocal)
    assert provider.raw_model('qwen-large') == 'served-large'


def test_unrelated_env_file_next_to_legacy_is_not_read(tmp_path, monkeypatch):
    """Only machine-shaped stems are read: a dashboard `.env` beside them stays out."""
    _clean_env(monkeypatch)
    box = tmp_path / '.claude'
    box.mkdir()
    (box / 'dash.env').write_text('DASH_LARGE_API_URL=http://dash.test/v1\n', encoding='utf-8')
    assert ai_local.ai_local_env('LARGE_API_URL') == config_local_default('LLM_LARGE_API_URL')


def test_generic_default_in_the_machine_file_does_not_mask_legacy(tmp_path, monkeypatch):
    """A file written by setup only states the defaults; stating a default is not choosing
    it: the old machine's config keeps answering, while a real edit in the same file wins."""
    _clean_env(monkeypatch)
    from clacoto_tools.config_.config_local import config_local_ensure
    config_local_ensure(tmp_path)                     # a fresh project: every key at its default
    (tmp_path / '.claude').mkdir()
    (tmp_path / '.claude' / 'xx9.env').write_text(
        'XX9_LARGE_API_URL=http://legacy.test/v1\n', encoding='utf-8')
    assert ai_local.ai_local_env('LARGE_API_URL') == 'http://legacy.test/v1'
    machine = tmp_path / '.clacoto' / '.env'
    machine.write_text(machine.read_text(encoding='utf-8')
                       .replace('LLM_LARGE_API_URL=http://127.0.0.1:8000/v1',
                                'LLM_LARGE_API_URL=http://mine.test/v1'), encoding='utf-8')
    assert ai_local.ai_local_env('LARGE_API_URL') == 'http://mine.test/v1'


def test_machine_file_overrides_legacy_file_and_real_env_overrides_it(tmp_path, monkeypatch):
    """The layer order: legacy file < project machine file `.clacoto/.env` < the real environment."""
    _clean_env(monkeypatch)
    (tmp_path / '.claude').mkdir()
    (tmp_path / '.claude' / 'xx9.env').write_text(
        'XX9_LARGE_API_URL=http://legacy.test/v1\n', encoding='utf-8')
    cfg = tmp_path / '.clacoto'
    cfg.mkdir(parents=True)
    (cfg / '.env').write_text('LLM_LARGE_API_URL=http://machine.test/v1\n', encoding='utf-8')
    assert ai_local.ai_local_env('LARGE_API_URL') == 'http://machine.test/v1'
    monkeypatch.setenv('LLM_LARGE_API_URL', 'http://real.test/v1')
    assert ai_local.ai_local_env('LARGE_API_URL') == 'http://real.test/v1'


def test_new_llm_name_beats_legacy_machine_env(monkeypatch):
    """The new `LLM_*` name wins; the machine-shaped fallback answers only while it is silent."""
    _clean_env(monkeypatch)
    monkeypatch.setenv('GX10_LARGE_API_URL', 'http://legacy.test/v1')
    assert ai_local.ai_local_env('LARGE_API_URL') == 'http://legacy.test/v1'
    monkeypatch.setenv('LLM_LARGE_API_URL', 'http://new.test/v1')
    assert ai_local.ai_local_env('LARGE_API_URL') == 'http://new.test/v1'


def test_legacy_gx10_config_file_answers_without_env(tmp_path, monkeypatch):
    """The legacy `~/.claude/gx10.env` still answers when no `LLM_*` is set anywhere."""
    _clean_env(monkeypatch)
    box = tmp_path / '.claude'
    box.mkdir()
    (box / 'gx10.env').write_text(
        'GX10_LARGE_API_URL=http://gx10.test/v1\nGX10_API_KEY=legacy-k\nGX10_MODEL=served-gx10\n',
        encoding='utf-8')
    assert ai_local.ai_local_env('LARGE_API_URL') == 'http://gx10.test/v1'
    provider = ai_provider_registry_get('gx10/qwen-large')
    assert isinstance(provider, local.AiProviderLocal)
    assert provider.raw_model('qwen-large') == 'served-gx10'
    assert provider.raw_endpoint('qwen-large') == ('http://gx10.test/v1', 'legacy-k')


def test_env_prefix_local_service_word_maps_to_llm(monkeypatch):
    """A full `local/…` name reads the `LLM_*` variables, not the retired `LOCAL_*`."""
    _clean_env(monkeypatch)
    monkeypatch.setenv('LLM_MODEL', 'served-x')
    provider = ai_provider_registry_get('local/qwen-large')
    assert provider.raw_model('local/qwen-large') == 'served-x'


def test_llm_local_bin_env_wins(monkeypatch, tmp_path):
    """`LLM_LOCAL_BIN` names the wrapper binary; `~` expands against the home."""
    _clean_env(monkeypatch)
    monkeypatch.setenv('LLM_LOCAL_BIN', '~/bin/wrap')
    assert ai_local.ai_local_bin() == str(tmp_path / 'bin' / 'wrap')


def test_llm_local_bin_from_machine_file(tmp_path, monkeypatch):
    """Without the env variable the project machine file `.clacoto/.env` answers for the binary."""
    _clean_env(monkeypatch)
    cfg = tmp_path / '.clacoto'
    cfg.mkdir(parents=True)
    (cfg / '.env').write_text('LLM_LOCAL_BIN=/opt/wrap\n', encoding='utf-8')
    assert ai_local.ai_local_bin() == '/opt/wrap'


def test_old_bin_name_no_longer_read(monkeypatch):
    """`AI_LOCAL_BIN` lived only in unpushed commits — renamed outright, no fallback."""
    _clean_env(monkeypatch)
    monkeypatch.setenv('AI_LOCAL_BIN', '/opt/old-wrap')
    assert ai_local.ai_local_bin() == ''


def _clean_env(monkeypatch):
    """
    A local server with no history: wipe `LLM_*` and every machine-shaped variable.

    The host running the suite may keep its own old deployment config — the tests
    below answer from the variables they set themselves, not from the host's.
    """
    for key in list(os.environ):
        if key.upper().startswith('LLM_') or AI_LOCAL_SHAPE.match(key):
            monkeypatch.delenv(key, raising=False)


def _local_extra_body(monkeypatch, gbnf: str) -> dict:
    """Assemble the model by the local strategy without network and return its `extra_body`."""
    _clean_env(monkeypatch)
    monkeypatch.setenv('LLM_LARGE_API_URL', 'http://local.test/v1')
    monkeypatch.setenv('LLM_API_KEY', 'k')

    run = AiFrameworkModel(name='local/qwen-large', prompt_user='', prompt_system='',
                           user_id=0, request_uuid='', session_uuid='',
                           gbnf_grammar=gbnf)
    settings = ai_provider_registry_get('local/qwen-large').model_get('qwen-large', run).settings
    return settings['extra_body'] if isinstance(settings, dict) else settings.extra_body


def _local_provider_kwargs(monkeypatch, per_size_key: str) -> dict:
    """
    Assemble the model by the local strategy without network, intercepting `OpenAIProvider` arguments.

    The provider does not stick out of the model, so it is substituted with a wrapper over
    the real one: arguments are recorded, and the same object is assembled.
    """
    _clean_env(monkeypatch)
    monkeypatch.setenv('LLM_API_KEY', 'common-k')
    monkeypatch.setenv('LLM_QWEN4_API_URL', 'http://qwen4.test/v1')
    if per_size_key:
        monkeypatch.setenv('LLM_QWEN4_API_KEY', per_size_key)

    seen: dict = {}
    real = local.OpenAIProvider

    def capture(**kwargs):
        seen.update(kwargs)
        return real(**kwargs)

    monkeypatch.setattr(local, 'OpenAIProvider', capture)
    run = AiFrameworkModel(name='local/qwen4', prompt_user='',
                           prompt_system='', user_id=0, request_uuid='',
                           session_uuid='')
    ai_provider_registry_get('local/qwen4').model_get(
        'qwen4', run)
    return seen


@pytest.fixture(autouse=True, scope='module')
def _local_modules():
    """The pydantic_ai chain (openai, anthropic — ~60 MB) at run time, not at collection:
    every xdist worker collects every file, so a collection-time import lands in all
    workers at once. With `--dist loadfile` only the worker that owns this file pays.
    """
    global AiFrameworkModel, local, AI_PROVIDER_LOCAL_THINKING_BUDGET
    global ai_vision, ai_provider_registry_get, tr
    from clacoto_tools.ai_.framework.ai_framework_model import AiFrameworkModel
    import clacoto_tools.ai_.provider.ai_provider_local as local
    from clacoto_tools.ai_.provider.ai_provider_local import AI_PROVIDER_LOCAL_THINKING_BUDGET
    from clacoto_tools.ai_.vision import ai_vision
    from clacoto_tools.ai_.provider.ai_provider_registry import ai_provider_registry_get
    import clacoto_tools.translate_.translate_review as tr
    yield


@pytest.fixture(autouse=True)
def _machine_home(tmp_path, monkeypatch):
    """HOME and the project root point at an empty tmp dir: neither the host's legacy config
    nor any real project's `.clacoto/.env` may leak into these answers."""
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('CLACOTO_PROJECT_ROOT', str(tmp_path))
    monkeypatch.delenv('CLACOTO_LOCAL_ENV', raising=False)


class _Resp:
    status_code = 200

    @staticmethod
    def json():
        return {'choices': [{'message': {'content': 'ok'}}]}

    @staticmethod
    def raise_for_status():
        pass


class _FakeAsyncClient:
    """`httpx.AsyncClient` stub for `ai_vision`: the same contract, without network."""

    def __init__(self, **_kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def post(self, url, json=None, **_kw):
        _FakeAsyncClient.sent.append(json)
        return _Resp()
