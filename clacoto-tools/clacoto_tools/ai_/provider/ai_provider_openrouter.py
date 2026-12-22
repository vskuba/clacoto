"""
OpenRouter — a router to foreign models.

Search: openrouter provider to foreign models, one endpoint to many llms, provider for the openrouter aggregator
Documentation: ai_provider

Its own file appeared not for order but because of a defect. Assembled by the common
`OpenAIProvider` with a substituted address, OpenRouter for pydantic-ai is "some
compatible server", and it takes a common model profile. In it `deepseek-v4-flash`
is marked non-thinking, and the library **silently throws away** the `thinking` setting for such models:
the thinking ban did not reach the request at all, the body went
empty although the flag stood in the database.

`OpenRouterProvider` knows the router's model catalog, and with it the same ban
turns into `reasoning_effort`. It takes its own address, so `OPENROUTER_API_URL`
is not needed here — the key is the same.

Its model name is two-level: `openrouter/deepseek/deepseek-v4-flash-0731`. Before the
first slash — the router itself, after — the name there, together with the model author.
"""
from __future__ import annotations

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# pydantic_ai at call time, not at import (the ~85 MB chain must not land in every worker).
__getattr__, _lazy = function_lazy_importer(globals(), {
    'Model': ('pydantic_ai.models', 'Model'),
    'OpenAIChatModel': ('pydantic_ai.models.openai', 'OpenAIChatModel'),
    'OpenRouterProvider': ('pydantic_ai.providers.openrouter', 'OpenRouterProvider'),
})

from clacoto_tools.ai_.framework.ai_framework_model import AiFrameworkModel
from clacoto_tools.ai_.provider.ai_provider import AiProvider
from clacoto_tools.config_.config_ import config_get


class AiProviderOpenrouter(AiProvider):
    name = 'openrouter'

    def model_get(self, model_name: str, framework_model: AiFrameworkModel) -> Model:
        _lazy('OpenRouterProvider', 'OpenAIChatModel')
        provider = OpenRouterProvider(
            api_key=config_get(self.name.upper() + '_API_KEY'),
            http_client=self.http_client,
        )
        return self.model_assemble(OpenAIChatModel, model_name, provider,
                                   framework_model)

    def raw_endpoint(self, model_name: str) -> tuple[str, str]:
        """
        Address by the common convention; an empty `OPENROUTER_API_URL` is no trouble.

        For model assembly the address is not needed at all (`OpenRouterProvider` knows it itself),
        but a raw request has nowhere to go: it goes by ordinary HTTP, and must name
        the address. The convention is the same as the neighbours' — the override here is only
        for this reservation.
        """
        return super().raw_endpoint(model_name)

    def raw_body_no_thinking(self) -> dict:
        """
        The router's thinking is extinguished by its own `reasoning` field.

        Not `reasoning_effort`: pydantic-ai already translates the unified key into it, while a raw
        request goes bypassing it. Checked live on `qwen/qwen3.7-flash`: without the field
        the answer came with `content: null` and full `reasoning`, with the field — "Pong" in
        820 ms.

        `{'max_tokens': 0}` instead of `enabled` is unfit — the router tears
        the connection without answering at all.
        """
        return {'reasoning': {'enabled': False}}
