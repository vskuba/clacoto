"""
Gemini — the only service not by the OpenAI protocol.

Search: gemini provider not by the openai protocol, talk to google gemini api, the odd one out of llm services

It has its own model class (`GoogleModel`) and its own provider: the Google protocol, not
OpenAI, and an address substitution does not get around it.

Thinking meanwhile is silenced by the same unified key as the neighbours': pydantic-ai
itself translates it into `thinking_budget=0`. No need to parse this here — that is
what the common key is good for.
"""
from pydantic_ai.models import Model
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.providers.google import GoogleProvider

from clacoto.ai_.framework.ai_framework_model import AiFrameworkModel
from clacoto.ai_.provider.ai_provider import AiProvider
from clacoto.config_.config_ import config_get


class AiProviderGemini(AiProvider):
    name = 'gemini'

    def model_get(self, model_name: str, framework_model: AiFrameworkModel) -> Model:
        provider = GoogleProvider(
            base_url=config_get(self.name.upper() + '_API_URL'),
            api_key=config_get(self.name.upper() + '_API_KEY'),
            http_client=self.http_client,
        )
        return self.model_assemble(GoogleModel, model_name, provider,
                                   framework_model)
