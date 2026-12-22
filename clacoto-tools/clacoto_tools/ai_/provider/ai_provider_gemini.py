"""
Gemini — the only service not by the OpenAI protocol.

Search: gemini provider not by the openai protocol, talk to google gemini api, the odd one out of llm services
Documentation: ai_provider

It has its own model class (`GoogleModel`) and its own provider: the Google protocol, not
OpenAI, and an address substitution does not get around it.

Thinking meanwhile is silenced by the same unified key as the neighbours': pydantic-ai
itself translates it into `thinking_budget=0`. No need to parse this here — that is
what the common key is good for.
"""
from __future__ import annotations

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# pydantic_ai at call time, not at import (the ~85 MB chain must not land in every worker).
__getattr__, _lazy = function_lazy_importer(globals(), {
    'Model': ('pydantic_ai.models', 'Model'),
    'GoogleModel': ('pydantic_ai.models.google', 'GoogleModel'),
    'GoogleProvider': ('pydantic_ai.providers.google', 'GoogleProvider'),
})

from clacoto_tools.ai_.framework.ai_framework_model import AiFrameworkModel
from clacoto_tools.ai_.provider.ai_provider import AiProvider
from clacoto_tools.config_.config_ import config_get


class AiProviderGemini(AiProvider):
    name = 'gemini'

    def model_get(self, model_name: str, framework_model: AiFrameworkModel) -> Model:
        _lazy('GoogleProvider', 'GoogleModel')
        provider = GoogleProvider(
            base_url=config_get(self.name.upper() + '_API_URL'),
            api_key=config_get(self.name.upper() + '_API_KEY'),
            http_client=self.http_client,
        )
        return self.model_assemble(GoogleModel, model_name, provider,
                                   framework_model)
