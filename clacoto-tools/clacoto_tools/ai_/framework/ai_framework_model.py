"""The agent-run request: one object carrying a framework call from the queue to the result.

Search: agent run request fields, what a dispatcher hands to a framework, per-request agent limits
Documentation: ai_framework

`AiFrameworkModel` is the dataclass a queued request turns into: prompts, tools and
session fields, token counters, and the per-request knobs the dispatcher reads without
a database trip (`llm_parallel_per_agent_max`, `llm_workflow_queue_ttl`).
"""
from dataclasses import dataclass, field
from typing import Callable

from pydantic import BaseModel


@dataclass
class AiFrameworkModel:

    # params for framework using
    framework_class = str
    name: str
    prompt_user: str
    prompt_system: str
    user_id: int
    request_uuid: str
    session_uuid: str
    # ⚠⚠ `companion_id` was here and was removed: the interlocutor is not the model run's business.
    # The field was dead even before removal — no one assigned it (stayed zero) and
    # no one read it, while the layer on its basis sent an extra argument to the call log and
    # dropped every agent run with it. Who talks to whom is a question of a separate
    # conversations table, and it is not a run variable.
    tools: list[str] = field(default_factory=list)
    mcp_servers: list[str] = field(default_factory=list)
    on_complete: Callable | None = None
    on_tokens: Callable | None = None
    is_gui_mode: bool = True
    is_transition: bool = False
    session_disabled: bool = False
    memory_short_length: int = 10
    entity_agent: dict = field(default_factory=dict)
    entities_llm: list = field(default_factory=list)
    entity_llm_current: dict = field(default_factory=dict)
    response_model: str | BaseModel = str

    node_id: int | None = None
    llm_parallel_per_agent_max: int = 1
    # How many seconds a request may wait for a busy agent to free up.
    #
    # ⚠ Goes **in the request**, not read by the dispatcher: it spins every 0.1 s, and
    # a database trip on every turn would cost more than the queue itself. Filled by
    # the project at model assembly — the same trick as `llm_parallel_per_agent_max`.
    #
    # ⚠ The default is left as before (`AI_FRAMEWORK_QUEUE_TTL`): a project that
    # does not fill the field works as before.
    llm_workflow_queue_ttl: float = 60.0
    tokens_input: int | None = None
    tokens_output: int | None = None
    thinking_enable: bool = False

    # GBNF answer grammar of this call ('' — no restriction). The request is put by
    # the caller — for example, a workflow step with answer chips — assembling it via
    # `ai_gbnf_enum_grammar`. Applied only by the provider that understands
    # grammar (`local`); the rest ignore the field — the answer is free, as before.
    gbnf_grammar: str = ''

    # params for operation using
    metadata: dict = field(default_factory=dict)

    @property
    def thinking_disabled(self) -> bool:
        """
        Whether thinking is disabled for this model — the `llm.reasoning_disable` column.

        The ban is set where thinking breaks the answer: a local model with it
        spends the whole budget on the inner monologue and returns empty `content` (the
        same reason `enable_thinking: false` is sewn into the wrapper script of the local server).

        This is **not the same** as the step's `thinking_enable`. The step says whether
        thinking is needed for the work itself, and by default does not ask for it at all; the model says
        whether it may be given in principle. These two flags cannot be merged: then any
        step without an explicit request would silence thinking for all models at once, and that is
        no longer a model setting but a change of default behaviour.

        The DB value is converted ourselves: `TINYINT(1)` arrives as one, but the same
        row comes from seed and foreign clients, where zero could become the string `'0'`,
        and `bool('0')` is true, that is, a ban where none was set.
        """
        disabled = (self.entity_llm_current or {}).get('reasoning_disable')
        if isinstance(disabled, str):
            return disabled.strip().lower() in ('1', 'true', 'yes', 'on')

        return bool(disabled)

    @property
    def thinking(self) -> bool:
        """
        Whether to give the model thinking on this run: the step asks and the model is not banned.

        The model ban is stronger than the step request — the step knows nothing about a concrete
        model, it is one for all node models and survives their replacement.
        """
        return bool(self.thinking_enable) and not self.thinking_disabled