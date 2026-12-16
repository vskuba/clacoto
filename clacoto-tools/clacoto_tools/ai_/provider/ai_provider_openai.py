"""
Services speaking the OpenAI protocol: OpenAI itself and compatibles.

Search: openai protocol provider and compatibles, chat completions client, talk to any openai like service

One class for all, because they differ only in address and key — both
lie in the environment under the service name (`GROQ_API_URL`, `GROQ_API_KEY`).
The behaviour is identical down to the answer format, which is what compatibility
is made for.

A service that grows its own peculiarity moves from here to its own file —
so it already happened with OpenRouter (`ai_provider_openrouter.py`) and the local model
(`ai_provider_local.py`).
"""
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from clacoto.ai_.framework.ai_framework_model import AiFrameworkModel
from clacoto.ai_.provider.ai_provider import AiProvider
from clacoto.config_.config_ import config_get


class AiProviderOpenai(AiProvider):
    """Service by the OpenAI protocol. Address and key — from the environment by service name."""

    name = 'openai'

    def model_get(self, model_name: str, framework_model: AiFrameworkModel) -> Model:
        provider = OpenAIProvider(
            base_url=config_get(self.name.upper() + '_API_URL'),
            api_key=config_get(self.name.upper() + '_API_KEY'),
            http_client=self.http_client,
        )
        return self.model_assemble(OpenAIChatModel, model_name, provider,
                                   framework_model)


class AiProviderClaude(AiProviderOpenai):
    name = 'claude'


class AiProviderOllama(AiProviderOpenai):
    name = 'ollama'

    # Ollama is raised on own hardware — the same restriction as the local servers.
    local = True


class AiProviderGroq(AiProviderOpenai):
    name = 'groq'


class AiProviderMistral(AiProviderOpenai):
    name = 'mistral'


class AiProviderHuggingface(AiProviderOpenai):
    name = 'huggingface'


class AiProviderCerebras(AiProviderOpenai):
    name = 'cerebras'
