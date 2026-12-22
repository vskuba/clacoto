# AI framework — one contract for engines, one dispatcher for their requests

> `AbstractAiFramework` says how to prepare an agent, run it and handle its result; the dispatcher
> takes queued requests and gives each agent's free slot an LLM not busy in its neighbours.

Search: abstract ai framework contract, agent request dispatcher, queue agent runs into llm slots, parallel runs per agent

## 1. Purpose

Concrete frameworks implement `engine_prepare`, `engine_run`, `engine_result_handle` and
`framework_run`. `ai_framework_model.py` defines the request itself — the `AiFrameworkModel`
dataclass a queued call turns into — and `ai_framework_manager.py` states the manager a project
implements to build such requests from its own metadata: `framework_model_create` assembles the
request, `prompt_system_create` the system prompt for it. `ai_framework_dispatch_run` is the
eternal loop launched in the application lifespan: it reads `AiFrameworkModel` requests from the
`ai_framework_model` queue, picks the engine by class name and starts it in a slot. It also saves
the model message history through `message_history_save`.

## 2. How to run

```python
from clacoto_tools.ai_.framework.ai_framework_dispatch import ai_framework_dispatch_run

task = asyncio.create_task(ai_framework_dispatch_run([my_framework]))
```

There is no CLI. The dispatcher never returns; start it as a background task.

## 3. How it works

- **Request.** `AiFrameworkModel` carries `framework_class`, `name`, prompts, user and session
  ids, tools, MCP servers, `entities_llm`, `entity_llm_current`, `llm_parallel_per_agent_max`,
  `llm_workflow_queue_ttl`, `gbnf_grammar` and `thinking_enable`.
- **Slots.** Each agent has at most `llm_parallel_per_agent_max` active runs. A busy agent's
  request goes back to the queue and waits; when a slot frees, the dispatcher picks an LLM from
  `entities_llm` that no active slot uses. A deep copy of the request goes to work, so parallel
  slots share no mutable state.
- **Deadline.** After `llm_workflow_queue_ttl` (default 60 s) the request is dropped silently:
  the chat has already timed out and a late answer would reach the interlocutor. `on_complete`
  is still called, with an exception when its signature accepts one, so the waiting task does
  not hang.
- **Errors.** `AgentRateLimitError` marks 429 or 413, `LlmProviderError` an incorrect provider
  answer. `message_history_save` writes the model calls to the session log unless
  `session_disabled` is set.

## 4. Known problems

1. **Control never returns** from `ai_framework_dispatch_run`; do not await it on the request
   path.
2. **A dropped request gets no user-visible error.** The TTL protects the chat timeout, not the
   queue; the caller must rely on `on_complete`.
3. **An unknown `framework_class`** raises `Cannot determine ai_framework` and is logged; the
   request is lost.
4. **A deep copy is deliberate**: without it parallel slots would share `entity_llm_current`.
5. **`companion_id` is not a run field.** Who talks to whom belongs to a conversations table;
   sending it to the session log once dropped every agent run after a successful answer.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          d4b9512d
ai_framework  400e8a51  unverified
ai_framework_dispatch f1831300  unverified
ai_framework_manager bb0980e1  unverified
ai_framework_model 806f07a8  unverified
-->
