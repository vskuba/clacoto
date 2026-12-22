"""Vision raw HTTP: the main address, and the spare when the first one is silent."""
import asyncio

import httpx

import clacoto_tools.ai_.vision.ai_vision as vision


def test_describe_falls_back_on_connection_error(monkeypatch):
    """A transport error on the main vision address moves the request to the spare."""
    attempts = []
    monkeypatch.setattr(vision, 'ai_vision_normalize', lambda image: image)
    monkeypatch.setattr(vision, 'config_get', lambda key, default='': {
        'AI_VISION_MODEL_NAME': 'local/qwen-large',
        'LLM_VISION_API_URL_FALLBACK': 'http://spare/v1',
    }.get(key, default))
    import clacoto_tools.ai_.provider.ai_provider_registry as registry
    monkeypatch.setattr(registry, 'ai_provider_registry_get', lambda name: _Provider())
    monkeypatch.setattr(vision.httpx, 'AsyncClient', lambda **kwargs: _Client(attempts))

    out = {}
    got = asyncio.run(vision.ai_vision_describe(b'pixels', 'what?', out=out))

    assert got == 'seen'
    assert attempts == ['http://main/v1/chat/completions', 'http://spare/v1/chat/completions']
    assert out['url'] == attempts[-1] and out['status'] == 200


class _Resp:
    """A minimal successful OpenAI-compatible answer."""

    status_code = 200

    def json(self):
        return {'choices': [{'message': {'content': 'seen'}}]}


class _Client:
    """A fake httpx client: the main address fails, the fallback answers."""

    def __init__(self, attempts):
        self.attempts = attempts

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, **kwargs):
        self.attempts.append(url)
        if 'main' in url:
            raise httpx.ConnectError('main is down')
        return _Resp()


class _Provider:
    """A provider with one fixed address and key."""

    def raw_endpoint(self, model_clean):
        return 'http://main/v1', 'key'

    def raw_model(self, model_clean):
        return 'served-model'

    def raw_body_no_thinking(self):
        return {}
