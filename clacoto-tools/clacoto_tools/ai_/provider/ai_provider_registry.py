"""
Strategy selection by model name and model assembly by it.

Search: provider chosen by model name, strategy and model object from a model string, registry of llm providers
Documentation: ai_provider

The only point that knows all services at once. Everything that differs
between them lies in their files; here only the "name prefix — class" correspondence.

The registry is listed explicitly, not assembled by a module walk. The service list is part
of the contract: it shows what is supported at all, and an unfamiliar service name
must give a clear refusal, not a silent pass. One exception is stated, not hidden:
a prefix of the machine shape — letters with digits — whose variables live in the
machine config is a local server under its old deployment name, and goes to `local`.
"""
from __future__ import annotations

import httpx

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# pydantic_ai at call time, not at import: Model lives in annotations only (strings, via
# __future__); the public name still answers through the module __getattr__.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'Model': ('pydantic_ai.models', 'Model'),
})

from clacoto_tools.ai_.ai_local import AI_LOCAL_SHAPE, ai_local_config
from clacoto_tools.ai_.framework.ai_framework_model import AiFrameworkModel
from clacoto_tools.ai_.provider.ai_provider import AiProvider
from clacoto_tools.ai_.provider.ai_provider_fake import AiProviderFake
from clacoto_tools.ai_.provider.ai_provider_gemini import AiProviderGemini
from clacoto_tools.ai_.provider.ai_provider_local import AiProviderLocal
from clacoto_tools.ai_.provider.ai_provider_openai import (AiProviderCerebras, AiProviderClaude,
                                            AiProviderGroq, AiProviderHuggingface,
                                            AiProviderMistral, AiProviderOllama,
                                            AiProviderOpenai)
from clacoto_tools.ai_.provider.ai_provider_openrouter import AiProviderOpenrouter

# All strategies. Key — what stands before the first slash in the model name.
AI_PROVIDER_REGISTRY: dict[str, type[AiProvider]] = {
    provider.name: provider for provider in (
        AiProviderOpenrouter,
        AiProviderLocal,
        AiProviderGemini,
        AiProviderOpenai,
        AiProviderClaude,
        AiProviderOllama,
        AiProviderGroq,
        AiProviderMistral,
        AiProviderHuggingface,
        AiProviderCerebras,
        # ⚠⚠ The test substitute service. Chosen **by model name**, like any
        # other: the test node holds `fake/echo`, and the registry finds it by
        # prefix. No process mode is needed for this — the substitute is
        # a property of the node, that is, of the same data where the model is already chosen.
        AiProviderFake,
    )
}


def ai_provider_registry_get(model_name: str,
                             http_client: httpx.AsyncClient = None) -> AiProvider | None:
    """
    Service strategy by model name — without assembling the model itself.

    Search: which strategy serves this model name, pick the llm provider by model string, service strategy for the model

    Needed by those who talk to the service by raw HTTP and do not assemble a model: the pool ping
    (`team_llm_ping`) needs from the strategy only the address with key and the fields silencing
    thinking. Assembling a model object for this would mean requiring `thinking`,
    run settings and the rest, which the ping does not and cannot have.

    `None` — the service is unfamiliar. Here this is not a refusal, unlike model assembly:
    the raw request call has the right to decide what to do with an unknown name — the ping,
    for example, marks such a model "could not check", not "dead".

    `http_client` is optional: a raw call does not need it, it has its own.
    """
    provider_name, _, model_name_clean = str(model_name or '').partition('/')
    provider_class = _ai_provider_registry_class(provider_name)

    if not provider_class or not model_name_clean:
        return None

    return provider_class(http_client)


def ai_provider_registry_model_get(model_name: str, framework_model: AiFrameworkModel,
                                   http_client: httpx.AsyncClient) -> Model:
    """
    Assemble the model by its service strategy.

    Search: assemble the model object by name, build the llm client for the model string, get the ready model

    Args:
        model_name: full name with the service prefix — `openrouter/deepseek/…`.
        framework_model: the whole run; the strategy takes thinking settings from it.
        http_client: shared client with request logging.

    Raises:
        ValueError: a name without a known prefix. We refuse at once and by name: without
            this the call would go nowhere and fall later, already on the provider answer.

    ⚠ Nothing about the substitute needs to be known here: `fake/echo` is the same name with
    a service prefix as `openrouter/…`, and is parsed by the same rule.
    """
    provider_name, _, model_name_clean = str(model_name or '').partition('/')
    provider_class = _ai_provider_registry_class(provider_name)

    if not provider_class or not model_name_clean:
        raise ValueError(
            f"No suitable provider found for LLM model '{model_name}'. "
            f"Known: {', '.join(sorted(AI_PROVIDER_REGISTRY))}. Check the configuration.")

    return provider_class(http_client).model_get(model_name_clean, framework_model)


def _ai_provider_registry_class(provider_name: str) -> type[AiProvider] | None:
    """
    Strategy by the service word of the model name, machine-shaped old names included.

    A prefix outside the list is a refusal, with one exception: names of the machine shape
    (letters, then digits) with their variables in the machine config are local servers
    of older deployments — same OpenAI-compatible stack, so the `local` strategy,
    which reads env by the same shape. No such variables — the name stays unfamiliar.
    """
    provider_class = AI_PROVIDER_REGISTRY.get(provider_name.lower())
    if (provider_class is None and AI_LOCAL_SHAPE.match(provider_name)
            and any(key.startswith(provider_name.upper() + '_') for key in ai_local_config())):
        return AiProviderLocal
    return provider_class
