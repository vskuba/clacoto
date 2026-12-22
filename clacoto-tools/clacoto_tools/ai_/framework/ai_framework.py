"""The AI framework base: prepare an agent over a provider's model, run it, handle its result.

Search: ai framework base, abstract ai framework engine run, agent rate limit error,
Documentation: ai_framework
framework result text message history

`AbstractAiFramework` is the contract a concrete framework implements (engine_prepare,
engine_run, engine_result_handle, framework_run); the provider's model is resolved through
the registry. The heavy `pydantic_ai` stack stays out of module import — Agent and Model
live in annotations and answer as attributes only when read.
"""
from __future__ import annotations

import uuid

import httpx
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from clacoto_tools.function_.function_lazy_importer import function_lazy_importer

# pydantic_ai (~85 MB RSS with openai/anthropic behind it) at call time, not at import:
# Agent and Model live in annotations only (strings, via __future__); the public names
# still answer through the module __getattr__ for whoever reads them as attributes.
__getattr__, _lazy = function_lazy_importer(globals(), {
    'Agent': ('pydantic_ai', 'Agent'),
    'Model': ('pydantic_ai.models', 'Model'),
})

from clacoto_tools.ai_.framework.ai_framework_model import AiFrameworkModel
from clacoto_tools.ai_.provider.ai_provider_registry import ai_provider_registry_model_get
from clacoto_tools.config_.config_ import config_get
from clacoto_tools.logging_.logging_ import log_request_body, logger_info, log_response_body


@dataclass
class AiFrameworkResult:
    text: str


class AgentRateLimitError(Exception):
    """Called when the AI provider returns 429 (Rate Limit) or 413 (Context Window Exceeded)"""

    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


class LlmProviderError(Exception):
    """Called when the AI provider returns an incorrect answer
    (non-JSON instead of JSON, UnexpectedModelBehavior, etc.)"""

    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


class AbstractAiFramework(ABC):
    def __init__(self):
        self.uuid = str(uuid.uuid4()).split('-')[0]
        self.engine_storage: dict[str, Any] = {}
        self.message_history: dict[str, list[Any]] = {}

    @abstractmethod
    async def engine_prepare(self, framework_model: AiFrameworkModel) -> Agent:
        pass

    @abstractmethod
    async def engine_run(self, framework_model: AiFrameworkModel):
        pass

    @abstractmethod
    async def engine_result_handle(self, result, framework_model: AiFrameworkModel) -> AiFrameworkResult | None:
        model_name = framework_model.name
        if model_name not in self.message_history:
            self.message_history[model_name] = []
        self.message_history[model_name] = result.all_messages()
        pass

    @abstractmethod
    async def framework_run(self, framework_model: AiFrameworkModel):
        pass

    async def message_history_save(self, framework_model: AiFrameworkModel):
        """Put the model call history into the session log — by the consumer's hands.

        ⚠⚠ **`companion_id` is no longer passed here, and this is not an omission.** The
        `agent_session.companion_id` column was removed from the consumer on purpose: the log answers
        "what was asked of the model and what it answered", while "who talks to whom" is
        a question of a separate conversations table, where an exchange has its own row.

        The layer kept sending this argument, the project method no longer accepted it, and
        **every** agent run fell with `TypeError: … unexpected keyword argument
        'companion_id'` — and inside history saving, that is, already after
        a successful model answer: work done, money spent, answer lost.

        ⚠ Removed from the abstract declaration and from the model fields too: there it was dead —
        no one assigned it (the value always stayed zero) and no one read it.
        """
        if framework_model.session_disabled:
            return

        model_name = framework_model.name
        if model_name not in self.message_history:
            return

        logger_info('Message history: ' + str(self.message_history[model_name]))

        llm_id = framework_model.entity_agent.get('llm_id')

        for m in self.message_history[model_name]:
            tokens_count = None

            # 1. REQUESTS (User, System, Tool Return)
            if hasattr(m, 'kind') and m.kind == 'request':
                for p in getattr(m, 'parts', []):
                    part_kind = getattr(p, 'part_kind', 'text')
                    content = getattr(p, 'content', '')

                    if not content and hasattr(p, 'result'):
                        content = str(p.result)

                    if not content:
                        continue

                    # We save only user requests, the rest in the workflow
                    if part_kind != 'user-prompt':
                        continue

                    # Determine the role
                    # role = 'user'
                    # if part_kind == 'system-prompt':
                    #     role = 'system'
                    # elif part_kind == 'tool-return':
                    #     role = 'tool'
                    #     t_name = getattr(p, 'tool_name', 'unknown')
                    #     content = f"[{t_name}]: {content}"
                    # elif part_kind == 'user-prompt':

                    role = 'workflow'
                    part_kind = 'final-user-prompt'

                    # Use your function for adding
                    await self.session_message_add(
                        session_uuid=framework_model.session_uuid,
                        request_uuid=framework_model.request_uuid,
                        llm_id=llm_id,
                        user_id=framework_model.user_id,
                        role=role,
                        agent_id=framework_model.entity_agent.get('id'),
                        kind_type=part_kind,
                        content=str(content).strip()
                    )

            # 2. ANSWERS (Assistant, Thinking, Tool Calls)
            elif hasattr(m, 'kind') and m.kind == 'response':
                # The assistant always has the assistant role
                role = 'llm'
                is_final = getattr(m, 'finish_reason', None) == 'stop'

                if hasattr(m, 'usage') and m.usage:
                    input_t = getattr(m.usage, 'input_tokens', 0) or 0
                    output_t = getattr(m.usage, 'output_tokens', 0) or 0
                    tokens_count = input_t + output_t

                if hasattr(m, 'parts'):
                    for part in m.parts:
                        p_type = str(type(part))

                        # Thinking
                        if "ThinkingPart" in p_type:
                            await self.session_message_add(
                                session_uuid=framework_model.session_uuid,
                                request_uuid=framework_model.request_uuid,
                                llm_id=llm_id,
                                user_id=framework_model.user_id,
                                role=role,
                                agent_id=framework_model.entity_agent.get('id'),
                                kind_type='thinking',
                                content=part.content.strip(),
                                token=tokens_count
                            )

                        # Answer text (final or intermediate)
                        elif "TextPart" in p_type:
                            kind = 'response-final' if is_final and not framework_model.is_transition else 'response'
                            await self.session_message_add(
                                session_uuid=framework_model.session_uuid,
                                request_uuid=framework_model.request_uuid,
                                llm_id=llm_id,
                                user_id=framework_model.user_id,
                                role=role,
                                agent_id=framework_model.entity_agent.get('id'),
                                kind_type=kind,
                                content=part.content.strip(),
                                token=tokens_count
                            )

                        # Tool calls
                        elif "ToolCallPart" in p_type:
                            tool_content = getattr(part, 'content', '')
                            await self.session_message_add(
                                session_uuid=framework_model.session_uuid,
                                request_uuid=framework_model.request_uuid,
                                llm_id=llm_id,
                                user_id=framework_model.user_id,
                                role=role,
                                agent_id=framework_model.entity_agent.get('id'),
                                kind_type='tool-call',
                                content=tool_content,
                                token=tokens_count
                            )

        self.message_history = {}

    @staticmethod
    def llm_model_get(framework_model: AiFrameworkModel) -> Model:
        """
        The model for this run. How to assemble it is known by its service strategy
        (`ai/provider/`) — here only the common client and the log line.

        ## ⚠⚠ The substitute is chosen **by model name**, not a process mode

        The test node holds the single model `fake/echo`, and the registry finds
        its strategy by prefix, like any other service. No
        switch is needed for this: the substitute is a property of the **node**, that is,
        of the same data where the model is already chosen.

        ⚠⚠ For a short time a global `LLM_FAKE` stood here, leading any
        run to the substitute. It solved a task that no longer exists: while the suite ran
        the combat workflows of the prod node, there was no other way to substitute its model. With
        the tests moving to their own node (`tests_llm/conftest.py`, header) the argument
        disappeared — and with it the mode that had to be remembered on
        on the test machine and off on prod.
        """
        model_name = config_get('llm')
        if framework_model.entity_llm_current:
            model_name: str = framework_model.entity_llm_current.get('name', '')

        http_client = httpx.AsyncClient(
            http2=False,
            timeout=httpx.Timeout(60.0, connect=10.0),
            event_hooks={
                'request': [log_request_body],
                'response': [log_response_body]
            }
        )

        model = ai_provider_registry_model_get(model_name, framework_model, http_client)

        logger_info(f'🧠 LLM model: {model_name} ({type(model).__name__}), thinking: '
                    f'{"disabled" if framework_model.thinking_disabled else "as the model decides"}')

        return model

    @abstractmethod
    async def session_message_add(
            self,
            session_uuid,
            request_uuid,
            llm_id,
            user_id,
            role,
            agent_id,
            kind_type,
            content,
            token=None
    ):
        """Model call log line: prompt, answer, tool call.

        ⚠⚠ **There is no interlocutor here and there must not be.** The log answers the question
        "what we asked the model and what it answered"; "who talks to whom" is
        a question of a separate conversations table, where an exchange has its own row with the pair and
        time. While `companion_id` stood here, it was also the only place
        the correspondence landed — and it landed as a prompt cast, from which a conversation
        cannot be selected either by pair or by time.
        """
        pass
