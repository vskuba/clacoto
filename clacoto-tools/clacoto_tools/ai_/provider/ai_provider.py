"""
LLM provider: how to assemble an object for talking to a service from a model name.

Search: llm provider object from a model name, how to talk to a service from the model string, provider strategy for the llm
Documentation: ai_provider

Why strategies. The assembly used to be one function with an `if` chain by service name, and
every peculiarity settled there: a local model has its own thinking key,
Gemini a different model class, OpenRouter its own pydantic-ai provider, the local server an address
depending on model size. Branches of foreign services stood next to each other and read
as common logic — that is how the defect appeared where the thinking ban did not
reach models behind OpenRouter: they were assembled by the common provider, which slips in
a foreign model profile.

Now each service's peculiarity lives in its own file and does not mix with neighbours.
A new service — a new file, not one more branch in the common function.

The model name carries the service too: `openrouter/deepseek/deepseek-v4-flash-0731`. Before the first
slash — who serves it, after — what it is called there. The parsing is common, it is
here; everything else is decided by the concrete strategy.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

import httpx

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# pydantic_ai at call time, not at import: every pytest worker collects every test file,
# and the pydantic_ai chain (~85 MB RSS) must not land in all of them. ModelSettings is
# used at run time in thinking_settings; Model lives in annotations only.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'ModelSettings': ('pydantic_ai', 'ModelSettings'),
    'Model': ('pydantic_ai.models', 'Model'),
})

from clacoto_tools.ai_.framework.ai_framework_model import AiFrameworkModel
from clacoto_tools.config_.config_ import config_get


class AiProvider(ABC):
    """
    Strategy of one LLM service.

    A descendant must declare `name` — what stands before the slash in the model name — and
    assemble the model in `model_get`. Everything else (HTTP client, name parsing, thinking
    ban) is given ready.
    """

    # Service key in the model name and the prefix of its environment variables:
    # `openrouter` -> `OPENROUTER_API_KEY`, `OPENROUTER_API_URL`.
    name: str = ''

    # The model computes on our hardware, not the vendor's. The difference is not the address but the
    # resource: a local one has one card for all, and every extra request takes a tick
    # from real work. A network one does not complain about this — there our request is one of many.
    #
    # Hence the rule: locals are not pinged (`team_llm_ping`). An aliveness check would cost
    # exactly what it was started for — model time.
    local: bool = False

    def __init__(self, http_client: httpx.AsyncClient):
        self.http_client = http_client

    @abstractmethod
    def model_get(self, model_name: str, framework_model: AiFrameworkModel) -> Model:
        """
        Assemble the model.

        Args:
            model_name: name without the service prefix — what the model is called there.
            framework_model: the whole run; thinking settings are taken from it.
        """

    def model_assemble(self, model_cls, model_name: str, provider,
                       framework_model: AiFrameworkModel) -> Model:
        """
        Assemble the model and, if the run asks without thinking, reassemble with the ban.

        Three services (OpenAI-compatible, Gemini, OpenRouter) did this with one and
        the same piece of code, differing in exactly two things: which model class
        and which provider. The piece belongs here — spread over three files, it
        would give three different answers to one question; in the descendant's `model_get`
        only its difference remains.

        Args:
            model_cls: pydantic-ai model class (`OpenAIChatModel`, `GoogleModel`).
            model_name: name without the service prefix.
            provider: assembled pydantic-ai provider.
            framework_model: the whole run; the thinking ban is taken from it.

        ⚠ The model is assembled twice on purpose: what exactly silences thinking
        is visible only from the profile of the **assembled** model. The constructor does not
        go over the network, and this is cheap.
        """
        model = model_cls(model_name, provider=provider)
        if not framework_model.thinking_disabled:
            return model

        return model_cls(model_name, provider=provider,
                         settings=self.thinking_settings(model))

    def raw_endpoint(self, model_name: str) -> tuple[str, str]:
        """
        Service address and key for a request **bypassing pydantic-ai**: `(base_url, api_key)`.

        Needed where the model is not assembled but just knocked on — pool model ping
        (`team_llm_ping`). Assembling a model object for this is pointless: the question to
        the service is one, "do you answer", and the whole answer is an HTTP code.

        The default is a naming convention: `<SERVICE>_API_URL` and `<SERVICE>_API_KEY`.
        A service whose address is arranged differently overrides the method (so `local`:
        it has its own address per model size).

        An empty string in the address — the variable is absent from `.env`. This is **not** a verdict on the model:
        the role round goes through its own LiteLLM with its own environment, and our
        inability to find the address speaks only of our installation.
        """
        return (str(config_get(self.name.upper() + '_API_URL') or ''),
                str(config_get(self.name.upper() + '_API_KEY') or ''))

    def raw_model(self, model_name: str) -> str:
        """
        The model name to put into the request body.

        Most services accept the registry name — the tail after the prefix
        (`openrouter/deepseek/deepseek-v4-flash-0731` -> `deepseek/…`), — and
        the default returns `model_name` unchanged. A strict service
        overrides the method: vLLM, for example, knows only the name it
        raised the model under, and answers the registry one with 404 — that is how it became on the local server after
        the move from llama.cpp, which accepted any.

        It is called where the request body is assembled by hand, bypassing pydantic-ai
        (`ai_vision`, `translate_review`); a strategy assembling the model via
        `model_get` calls it there too (`local`) — so the name in the request does not depend
        on the assembly path.
        """
        return model_name

    def raw_body_no_thinking(self) -> dict:
        """
        Request body fields silencing thinking on a raw call.

        The same as `thinking_settings` does for pydantic-ai, but at JSON level:
        a raw call has no one to translate the setting, and a thinking model spends
        the whole answer budget on the inner monologue. Live this is what happened on ping:
        `qwen3.7-flash` with `max_tokens: 1` did not fit even in 45 seconds, returning
        `content: null` with non-empty `reasoning` — that is, the model worked
        fine, while the check declared it dead.

        The default is an empty dict: **do not know how this service does it — write
        nothing**. An invented field is worse than an absent one: the service answers 400, and a live
        model lands among the dead by the check's own fault. Know it — override
        (`local`, `openrouter`).
        """
        return {}

    @staticmethod
    def thinking_settings(model: Model) -> ModelSettings:
        """
        Settings silencing thinking of an already assembled model.

        The `thinking` key is unified: pydantic-ai itself translates it into `reasoning_effort`
        for OpenAI-compatible and into `thinking_budget=0` for Google, and to a model that
        cannot think it passes nothing. Parsing services by hand here is not
        needed and harmful — own parsing would go stale on the next model.

        The value depends on the model. `False` for those who always think (o-series,
        gpt-5, gpt-oss), pydantic-ai **silently discards**: there is nothing to switch off in them,
        and the ban would not reach the request at all. For them the closest to a ban is the
        lowest effort level.

        The profile is read only from the assembled model, so it has to be
        assembled twice: the constructor requests nothing over the network, this is cheap.

        The key is absent in pydantic-ai before 2.x — there we return empty settings: the ban
        is silently not applied, and this is better than refusal, one model setting must not
        drop the whole call. The profile shape differs across versions too — object versus
        dict, we read both.
        """
        _lazy('ModelSettings')
        if 'thinking' not in getattr(ModelSettings, '__annotations__', {}):
            return ModelSettings()

        profile = getattr(model, 'profile', None)
        always = (profile.get('thinking_always_enabled', False) if isinstance(profile, dict)
                  else getattr(profile, 'thinking_always_enabled', False))

        return ModelSettings(thinking='minimal' if always else False)
