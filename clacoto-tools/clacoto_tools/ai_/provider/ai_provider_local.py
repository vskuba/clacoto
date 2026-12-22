"""
`local` — a local OpenAI-compatible server: vLLM (the server used to be llama.cpp).

Search: local openai compatible provider vllm, provider for a local model server, talk to the in house llm
Documentation: ai_provider

The name says where the model lives, not on which machine: one card for all roles,
the address from the environment.

Three peculiarities, and none reduces to the common case.

**The server is strict about the model name.** vLLM knows only the name it raised
the model under — say, `qwen3.8-flash-next` (`LLM_MODEL` in the environment); to
the registry tail `qwen-large` it answers 404, which llama.cpp never showed
at all — it accepted any. Hence `raw_model`: the request body gets
`LLM_<SIZE>_MODEL`, else `LLM_MODEL`, else the registry name as is.
The address is still per size (`LLM_LARGE_API_URL`,
`LLM_VISION_API_URL`); the key too first own per size
(`LLM_<SIZE>_API_KEY`), and without an override — the common `LLM_API_KEY`:
the model farm moves to vLLM earlier than the rest, and its key differs from the
llama.cpp servers' key, while both must answer from prod simultaneously.

⚠ The env names carry the **`LLM_*` prefix**, not this file's name: a config written for
an older deployment may carry keys of a machine shape — a word of letters with digits,
`XX9_LARGE_API_URL`-like; `clacoto_tools.ai_.ai_local` recognizes that shape by pattern and
answers from such variables when the new names are absent. A prefix of the same shape
in a model name is resolved to this strategy by the registry.

**Thinking is switched not by a request field but by a chat template argument** —
`chat_template_kwargs.enable_thinking`. The Qwen template under vLLM understands it:
checked live — with `false` the answer is non-empty and `reasoning` empty, with `true`
the model thinks (on a small budget — `content: null` with non-empty `reasoning`).
This model has no profile in pydantic-ai, and the unified `thinking` key would not
reach it: the library would consider the model unable to think and remove
the setting.

Hence the value rule too: pass always, both sides. The template has its own
default, and "not passed" here means not "off" but "as the model decides".
So we look at `thinking` — the step's request with the ban accounted for — not at
the ban alone, as the neighbours do.

**The answer grammar (GBNF) goes to both stacks at once.** pydantic-ai has no
such field, the grammar goes into `extra_body`, and there are two fields for it there:
`grammar` — the llama.cpp field, `structured_outputs: {'grammar': …}` — the vLLM field.
The server does not reject an unfamiliar field, but does not apply it either — each lives its own,
and in a mixed park only the pair keeps the grammar alive on both stacks:
one `grammar` on vLLM meant the grammar sleeps (checked live: with a
grammar allowing one "pong", the model returned "Pong"). With a grammar
thinking is additionally extinguished: the reasoning block does not fit the grammar, and with
thinking the model returns empty `content` (measured on the node).

Next to the switch every request carries a thinking ceiling —
`thinking_token_budget` (constant `AI_PROVIDER_LOCAL_THINKING_BUDGET`). Under
llama.cpp the same ceiling was held by the server flag `--reasoning-budget 256`,
under vLLM it is a request field, own per request. The key goes always, to both
stacks: vLLM limits the inner monologue with it, llama.cpp passes the unfamiliar field
silently.

Practical reason: with thinking enabled this model spends the whole answer budget
on the inner monologue and returns empty `content`. For the same reason
`enable_thinking: false` is sewn into the wrapper script of the local server.
"""
from __future__ import annotations

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# pydantic_ai at call time, not at import (the ~85 MB chain must not land in every worker).
# The test's monkeypatch of `OpenAIProvider` is kept: ensure never replaces a cached name.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'ModelSettings': ('pydantic_ai', 'ModelSettings'),
    'Model': ('pydantic_ai.models', 'Model'),
    'OpenAIChatModel': ('pydantic_ai.models.openai', 'OpenAIChatModel'),
    'OpenAIProvider': ('pydantic_ai.providers.openai', 'OpenAIProvider'),
})

from clacoto_tools.ai_.ai_local import ai_local_env
from clacoto_tools.ai_.framework.ai_framework_model import AiFrameworkModel
from clacoto_tools.ai_.provider.ai_provider import AiProvider

# Thinking ceiling per request: under vLLM — the `thinking_token_budget` field,
# under llama.cpp the same value lived as the server flag `--reasoning-budget 256`.
# llama.cpp will not notice an unfamiliar field, so the key goes always, not only
# under vLLM: the mixed park survives the move without a behaviour difference.
AI_PROVIDER_LOCAL_THINKING_BUDGET = 256


class AiProviderLocal(AiProvider):
    """
    Strategy of the local model: vLLM, formerly — llama.cpp.

    Differences from the common case — in the file header: strictness to the model name,
    thinking by a chat template argument with the ceiling `AI_PROVIDER_LOCAL_THINKING_BUDGET`
    per request, and a grammar going to both stacks at once.
    """

    name = 'local'

    # The model spins on our machine — one card for all roles.
    local = True

    def model_get(self, model_name: str, framework_model: AiFrameworkModel) -> Model:
        """
        Assemble the model: thinking and the thinking ceiling — into every request,
        the grammar — to both addressees at once.

        `thinking_token_budget` is carried always: under vLLM it is a request field,
        under llama.cpp the same ceiling was held by a server flag, and an unfamiliar
        field it passes silently. With a grammar thinking is extinguished: the reasoning block
        does not fit the grammar, and with thinking the model returns empty
        `content` (measured on the node). The address key — first own per size
        (`LLM_<SIZE>_API_KEY`, as for the farm's model on vLLM), without an override —
        the common `LLM_API_KEY`.
        """
        _lazy('OpenAIProvider', 'OpenAIChatModel', 'ModelSettings')
        prefix, size = self._env_prefix(model_name), self._size(model_name)
        provider = OpenAIProvider(
            base_url=ai_local_env(f'{size}_API_URL', prefix),
            api_key=ai_local_env(f'{size}_API_KEY', prefix) or ai_local_env('API_KEY', prefix),
            http_client=self.http_client,
        )

        extra_body: dict = {
            'chat_template_kwargs': {'enable_thinking': framework_model.thinking},
            'thinking_token_budget': AI_PROVIDER_LOCAL_THINKING_BUDGET,
        }

        if framework_model.gbnf_grammar:
            # Grammar and thinking do not live in one answer: the thinking block does not
            # fit the grammar, and with thinking enabled the model returns
            # empty `content` (measured on the node). Where the grammar goes, thinking
            # is extinguished — regardless of the step's request.
            extra_body['chat_template_kwargs']['enable_thinking'] = False
            # One text — into two fields: `grammar` is understood by llama.cpp,
            # `structured_outputs` — by vLLM. Each passes a foreign field silently,
            # so the grammar works on both stacks of the mixed park.
            extra_body['grammar'] = framework_model.gbnf_grammar
            extra_body['structured_outputs'] = {'grammar': framework_model.gbnf_grammar}

        return OpenAIChatModel(
            self.raw_model(model_name),
            provider=provider,
            settings=ModelSettings(extra_body=extra_body),
        )

    def raw_model(self, model_name: str) -> str:
        """
        The name the server knows: `LLM_<SIZE>_MODEL`, else `LLM_MODEL`.

        vLLM accepts only the name it raised the model under, and answers the registry
        one with 404; the per-size override gives the model sitting on
        its own port its own name, and `LLM_MODEL` — the common one per machine. Not a single
        variable present — the registry name remains, as it was under llama.cpp.
        """
        prefix = self._env_prefix(model_name)
        return (ai_local_env(f'{self._size(model_name)}_MODEL', prefix)
                or ai_local_env('MODEL', prefix)
                or model_name)

    def raw_endpoint(self, model_name: str) -> tuple[str, str]:
        """
        The address is own per model size — the same rule as in assembly.

        The key — also first per size (`LLM_<SIZE>_API_KEY`), and only when
        there is no override — the common `LLM_API_KEY`: the machine used to be one and
        the key was one, but the farm moved to vLLM starts its own, and from prod
        both must answer together.
        """
        prefix, size = self._env_prefix(model_name), self._size(model_name)
        return (ai_local_env(f'{size}_API_URL', prefix),
                ai_local_env(f'{size}_API_KEY', prefix) or ai_local_env('API_KEY', prefix))

    @staticmethod
    def _env_prefix(model_name: str) -> str:
        """Env prefix — the model's own service word: an old config's `xx9/…` reads its `XX9_*`.

        The `local` service word maps to the `LLM_*` env prefix; a bare tail reads `LLM_*` too.
        """
        head = model_name.split('/')[0].upper() if '/' in model_name else ''
        return 'LLM' if head in ('', 'LOCAL') else head

    @staticmethod
    def _size(model_name: str) -> str:
        """Model size from the name tail: `qwen-medium` -> `MEDIUM`, also part of the address."""
        return model_name.split('-')[-1].upper()
