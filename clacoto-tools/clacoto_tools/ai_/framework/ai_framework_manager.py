"""The manager contract: who builds an agent-request and its system prompt for a domain.

Search: framework manager contract, who builds an agent request, abstract framework manager factories
Documentation: ai_framework

`AbstractAiFrameworkManager` is the pair of factories a project implements for its own
domain: `framework_model_create` assembles an `AiFrameworkModel` request out of
metadata, `prompt_system_create` returns the system prompt for it. The dispatcher in
`ai_framework_dispatch` consumes exactly what these two produce.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass

from clacoto_tools.ai_.framework.ai_framework_model import AiFrameworkModel


@dataclass
class AbstractAiFrameworkManager(ABC):
    @abstractmethod
    async def framework_model_create(self, metadata: dict) -> AiFrameworkModel:
        pass

    @abstractmethod
    async def prompt_system_create(self, metadata: dict) -> str:
        pass
