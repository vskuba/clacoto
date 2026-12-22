"""Substitute model: route tests without a single request to a live machine.

Search: fake model for route tests, llm substitute without live requests, stub the provider in tests
Documentation: ai_provider

## ⚠⚠ Why

Tests checking the workflow **route** do not need a live model: they need to know
which step the flow took and what reached the prompt — and that is decided by transitions and
substitution, not the answer text. The price of a live model here is high:

* **the model is one for tests and prod.** The same node that answers `pytest` answers
  live people on the production site; a suite run is answers taken from them;
* **the run takes minutes.** Fifteen branching tests — five minutes;
* **and it is non-deterministic.** A live run dropped the "reply to letter" branch check
  not by a breakdown but by a model decision: the parsing step decided no reply was needed and led
  the flow to "Silence". The next day the same would happen to the neighbouring test.

The substitute removes all three: the answer is set in advance, and red means "the route is broken",
not "the model decided differently today".

## ⚠⚠ Enabled BY MODEL NAME, not a process mode

The test node holds the single model `fake/echo`, and the registry finds this
strategy by prefix, like any other service. There is no switch and none is
needed: the substitute is a property of the **node**, that is, of the same data where the model
is already chosen.

⚠ For a short time a global `LLM_FAKE` lived here, leading any run to the substitute.
It solved a task that no longer exists: while the suite ran the combat workflows
of the prod node, there was no other way to substitute its model. The tests moved to their own node
(`tests_llm/conftest.py`, header) — and the mode that had to be remembered
on on the test machine and off on prod disappeared together with the argument.

## ⚠ This is an ordinary service, not an in-memory stub

The address and key are taken like any other provider's — from the environment
(`LLM_FAKE_API_URL`, `LLM_FAKE_API_KEY`), and the request goes over HTTP to a small
OpenAI-compatible server. So the substitute passes **the same path** as a live
model: the same client, the same headers, the same answer parsing. An in-memory stub
would bypass this path — and would not notice a breakdown exactly in it.

## ⚠ What it does **not** check

Text quality, judge work, meaningfulness of parsing decisions — everything the
model is needed for. That stays with the live run (`LLM_LIVE=1`), and it is still
the only way to make sure the agent really answers sensibly.
"""
from __future__ import annotations

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# pydantic_ai at call time, not at import (the ~85 MB chain must not land in every worker).
__getattr__, _lazy = function_lazy_importer(globals(), {
    'Model': ('pydantic_ai.models', 'Model'),
    'OpenAIChatModel': ('pydantic_ai.models.openai', 'OpenAIChatModel'),
    'OpenAIProvider': ('pydantic_ai.providers.openai', 'OpenAIProvider'),
})

from clacoto_tools.ai_.framework.ai_framework_model import AiFrameworkModel
from clacoto_tools.ai_.provider.ai_provider import AiProvider
from clacoto_tools.config_.config_ import config_get

# Address and key of the substitute service. ⚠ The names are not by the common rule
# (`FAKE_API_URL`) but with the `LLM_` prefix: variables of the most diverse services
# live nearby in the environment, and `FAKE_API_URL` does not say whose it is.
AI_PROVIDER_FAKE_URL_ENV = 'LLM_FAKE_API_URL'
AI_PROVIDER_FAKE_KEY_ENV = 'LLM_FAKE_API_KEY'

# The header by which the run names itself to the substitute service. ⚠ The same name as in
# `ai_llm_fake.FAKE_SESSION_HEADER`: if they diverge — the rules land in one cell while
# the answers come from another, and the test goes red on empty answers without a clear cause.
AI_PROVIDER_FAKE_SESSION_HEADER = 'X-Fake-Session'


class AiProviderFake(AiProvider):
    """Strategy of the substitute service: the same path, a different address."""

    name = 'fake'

    # ⚠ Considered local: pinging the substitute is pointless, and "is it alive" the test
    # learns otherwise — by the mode handle, and before the first call.
    local = True

    def model_get(self, model_name: str, framework_model: AiFrameworkModel) -> Model:
        # ⚠⚠ **The run names itself by a header.** The substitute service stores
        # the scenario by key, and without this line the rules would land in the common cell —
        # two pytest runs at once would overwrite each other's answers.
        #
        # The key is `session_uuid`: it is already unique, already comes from the test into
        # `/chat/ask` and already goes to the model itself, including sub-runs. No need to start
        # an own one — a second key for the same would mean keeping them in agreement.
        #
        # ⚠ The client is edited without fear: assembly creates a **new** one per run
        # (`ai_framework.llm_model_get`), and it belongs to this call. Were it
        # shared, the header would leak into a neighbouring run — the very spread
        # we are escaping here.
        session = str(getattr(framework_model, 'session_uuid', '') or '').strip()

        _lazy('OpenAIProvider', 'OpenAIChatModel')
        if session and self.http_client is not None:
            self.http_client.headers[AI_PROVIDER_FAKE_SESSION_HEADER] = session

        provider = OpenAIProvider(
            base_url=config_get(AI_PROVIDER_FAKE_URL_ENV),
            api_key=config_get(AI_PROVIDER_FAKE_KEY_ENV) or 'fake',
            http_client=self.http_client,
        )

        # ⚠ Through the common assembly, not an own call: the substitute must survive
        # the thinking ban just like a live service — otherwise the ban test
        # would check not what goes to prod.
        return self.model_assemble(OpenAIChatModel, model_name, provider,
                                   framework_model)

    def raw_endpoint(self, model_name: str) -> tuple[str, str]:
        """Address and key for a request bypassing pydantic-ai — the same as in assembly."""
        return (config_get(AI_PROVIDER_FAKE_URL_ENV),
                config_get(AI_PROVIDER_FAKE_KEY_ENV) or 'fake')
