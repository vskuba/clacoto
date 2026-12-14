"""
GX10 — a local model on vLLM (the server used to be llama.cpp).

Three peculiarities, and none reduces to the common case.

**The server is strict about the model name.** vLLM knows only the name it raised
the model under — `qwen3.8-flash-next` (`GX10_MODEL` in `~/.claude/gx10.env`); to
the registry tail `qwen-large` it answers 404, which llama.cpp never showed
at all — it accepted any. Hence `raw_model`: the request body gets
`GX10_<SIZE>_MODEL`, else `GX10_MODEL`, else the registry name as is.
The address is still per size (`GX10_LARGE_API_URL`,
`GX10_VISION_API_URL`); the key too first own per size
(`GX10_<SIZE>_API_KEY`), and without an override — the common `GX10_API_KEY`:
the farm moves to vLLM earlier than the rest, and its key differs from the
llama.cpp servers' key, while both must answer from prod simultaneously.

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
`thinking_token_budget` (constant `AI_PROVIDER_GX10_THINKING_BUDGET`). Under
llama.cpp the same ceiling was held by the server flag `--reasoning-budget 256`,
under vLLM it is a request field, own per request. The key goes always, to both
stacks: vLLM limits the inner monologue with it, llama.cpp passes the unfamiliar field
silently.

Practical reason: with thinking enabled this model spends the whole answer budget
on the inner monologue and returns empty `content`. For the same reason
`enable_thinking: false` is sewn into `~/.claude/bin/gx10`.
"""
from pydantic_ai import ModelSettings
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from clacoto.ai_.framework.ai_framework_model import AiFrameworkModel
from clacoto.ai_.provider.ai_provider import AiProvider
from clacoto.config_.config_ import config_get

# Thinking ceiling per request: under vLLM — the `thinking_token_budget` field,
# under llama.cpp the same value lived as the server flag `--reasoning-budget 256`.
# llama.cpp will not notice an unfamiliar field, so the key goes always, not only
# under vLLM: the mixed park survives the move without a behaviour difference.
AI_PROVIDER_GX10_THINKING_BUDGET = 256


class AiProviderGx10(AiProvider):
    """
    Strategy of the local model on GX10: vLLM, formerly — llama.cpp.

    Differences from the common case — in the file header: strictness to the model name,
    thinking by a chat template argument with the ceiling `AI_PROVIDER_GX10_THINKING_BUDGET`
    per request, and a grammar going to both stacks at once.
    """

    name = 'gx10'

    # The model spins on our machine (vLLM on GX10) — one card for all roles.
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
        (`GX10_<SIZE>_API_KEY`, as for `gx10/qwen4` on vLLM), without an override —
        the common `GX10_API_KEY`.
        """
        provider = OpenAIProvider(
            base_url=config_get(f'{self.name.upper()}_{self._size(model_name)}_API_URL'),
            api_key=config_get(f'{self.name.upper()}_{self._size(model_name)}_API_KEY')
                    or config_get(self.name.upper() + '_API_KEY'),
            http_client=self.http_client,
        )

        extra_body: dict = {
            'chat_template_kwargs': {'enable_thinking': framework_model.thinking},
            'thinking_token_budget': AI_PROVIDER_GX10_THINKING_BUDGET,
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
        The name the server knows: `GX10_<SIZE>_MODEL`, else `GX10_MODEL`.

        vLLM accepts only the name it raised the model under, and answers the registry
        one with 404; the per-size override gives the model sitting on
        its own port its own name, and `GX10_MODEL` — the common one per machine. Not a single
        variable present — the registry name remains, as it was under llama.cpp.
        """
        return str(config_get(f'{self.name.upper()}_{self._size(model_name)}_MODEL')
                   or config_get(self.name.upper() + '_MODEL')
                   or model_name)

    def raw_endpoint(self, model_name: str) -> tuple[str, str]:
        """
        The address is own per model size — the same rule as in assembly.

        The key — also first per size (`GX10_<SIZE>_API_KEY`), and only when
        there is no override — the common `GX10_API_KEY`: the machine used to be one and
        the key was one, but the farm moved to vLLM starts its own, and from prod
        both must answer together.
        """
        return (str(config_get(f'{self.name.upper()}_{self._size(model_name)}_API_URL') or ''),
                str(config_get(f'{self.name.upper()}_{self._size(model_name)}_API_KEY')
                    or config_get(self.name.upper() + '_API_KEY') or ''))

    def raw_body_no_thinking(self) -> dict:
        """
        Thinking is extinguished by a chat template argument, not a request field (so it was
        under llama.cpp too, and under vLLM the Qwen template understands it).

        The value is passed explicitly: the template has its own default, and "not passed" here
        means not "off" but "as the model decides". Checked live on vLLM —
        with `false` the answer is non-empty, with `true` on a small budget — empty `content`
        with non-empty `reasoning`.
        """
        return {'chat_template_kwargs': {'enable_thinking': False}}

    @staticmethod
    def _size(model_name: str) -> str:
        """Model size from the name tail: `qwen-medium` -> `MEDIUM`, also part of the address."""
        return model_name.split('-')[-1].upper()
