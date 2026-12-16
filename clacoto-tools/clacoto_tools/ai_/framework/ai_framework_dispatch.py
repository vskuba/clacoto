"""The agent-request dispatcher: deals queued framework requests into free LLM slots.

Search: dispatcher loop for agent requests, parse the queue into agent slots, run the ai frameworks dispatcher

Requests (`AiFrameworkModel`) wait in the `ai_framework_model` queue; the loop picks the
engine by class name and gives each free slot an LLM not busy in neighbouring ones. An
agent has its own ceiling of simultaneous runs (`llm_parallel_per_agent_max`). Launched as
a task in the application lifespan — control never returns. Formerly `ai_.ai_thread`.
"""
import asyncio
import copy
import inspect
import queue
import time
import traceback

from clacoto.ai_.framework.ai_framework import AiFrameworkModel, AbstractAiFramework
from clacoto.logging_.logging_ import logger_info
from clacoto.queue_.queue_ import queue_get

# (agent_name) → list of (asyncio.Task, llm_id) — active slots per agent
AI_FRAMEWORK_DISPATCH_RUNNING: dict[str, list[tuple[asyncio.Task, int]]] = {}

# How many seconds a request may wait for a busy agent to free up, **when the project
# set no own deadline**.
#
# Aligned with the chat answer-wait timeout (60 s): waiting longer is pointless —
# the HTTP request already fell off by 504, and a late answer would expose the bot to the interlocutor.
#
# ⚠⚠ **This is a default, not a limit.** The deadline is taken from the request
# (`llm_workflow_queue_ttl`), and the project sets it by a setting: for a chat with a human
# waiting longer than a minute is truly pointless, while a run that itself spins a cycle of
# a dozen calls to one agent never waits a minute in the queue.
AI_FRAMEWORK_DISPATCH_QUEUE_TTL = 60.0


async def ai_framework_dispatch_run(ai_frameworks: list[AbstractAiFramework]):
    """Eternal dispatcher loop: parses the queue of requests to agents and deals them into slots.

    Search: dispatcher loop for agent requests, parse the queue into agent slots, run the ai frameworks dispatcher

    Requests (`AiFrameworkModel`) are taken from the `ai_framework_model` queue, the engine
    is picked by class name. An agent has its own limit of simultaneous runs
    (`llm_parallel_per_agent_max`): while there are no slots, the request returns to the queue,
    and a free slot gets an LLM not busy in neighbouring ones.

    Args:
        ai_frameworks: the project's scenario engines — the needed one is sought among them.

    ⚠ Control never returns: launched as a task in the application lifespan.

    ⚠ Having waited longer than its deadline (the request's `llm_workflow_queue_ttl`, by default
    `AI_FRAMEWORK_DISPATCH_QUEUE_TTL` — 60 s), the request is **dropped silently**, without an answer
    to the interlocutor: the chat has already fallen off by its own timeout by then, and
    a late answer would expose the bot. `on_complete` is still called necessarily —
    otherwise the waiting task would hang forever.

    ⚠ A deep copy of the request goes to work: parallel slots must have no
    shared mutable state.
    """
    while True:
        try:
            framework_model = None

            try:
                framework_model: AiFrameworkModel = queue_get('ai_framework_model').get_nowait()
            except queue.Empty:
                pass

            if not framework_model:
                await asyncio.sleep(0.1)
                continue

            ai_framework: AbstractAiFramework = next(
                (x for x in ai_frameworks if x.__class__.__name__ == framework_model.framework_class))

            if not ai_framework:
                raise ValueError(f'Cannot determine ai_framework')

            if isinstance(framework_model, AiFrameworkModel):
                name = framework_model.name
                parallel_max = getattr(framework_model, 'llm_parallel_per_agent_max', 1)

                # Remove finished slots (the callback might not have managed to clean up)
                running = [(t, lid) for t, lid in AI_FRAMEWORK_DISPATCH_RUNNING.get(name, []) if not t.done()]
                if running:
                    AI_FRAMEWORK_DISPATCH_RUNNING[name] = running
                elif name in AI_FRAMEWORK_DISPATCH_RUNNING:
                    del AI_FRAMEWORK_DISPATCH_RUNNING[name]
                    running = []

                if len(running) >= parallel_max:
                    # All slots busy: return to the queue and wait
                    # Never show the error to the user (the interlocutor must not know
                    # they talk to a bot): either the model waits for a slot, or it is silently
                    # dropped by TTL with a safe completion of the waiting future
                    queued_at: float | None = getattr(framework_model, 'queued_at', None)

                    if queued_at is None:
                        framework_model.queued_at = time.monotonic()
                        logger_info(f"⏳ Agent '{name}' busy ({len(running)}/{parallel_max} slots) — the request waits in the queue")
                        queue_get('ai_framework_model').put(framework_model)
                        await asyncio.sleep(0.1)
                        continue

                    # ⚠ The deadline — from the request itself: a chat and a batch run have
                    # different ones, and a common constant would measure them with one measure.
                    ttl = float(getattr(framework_model, 'llm_workflow_queue_ttl', 0)
                                or AI_FRAMEWORK_DISPATCH_QUEUE_TTL)

                    if time.monotonic() - queued_at < ttl:
                        queue_get('ai_framework_model').put(framework_model)
                        await asyncio.sleep(0.1)
                        continue

                    # TTL expired: the waiter is already gone (the chat fell off by its own timeout),
                    # and a late answer is harmful. Drop silently, but necessarily complete
                    # the future via on_complete — otherwise the workflow task hangs forever
                    logger_info(
                        f"🗑 Agent '{name}' busy longer than {ttl:.0f} s — "
                        f"request dropped without an answer"
                    )
                    if framework_model.on_complete:
                        drop_error = TimeoutError(
                            f"Agent '{name}' busy: request dropped by the queue TTL."
                        )
                        sig = inspect.signature(framework_model.on_complete)
                        if 'exception' in sig.parameters:
                            await framework_model.on_complete('', exception=drop_error)
                        else:
                            await framework_model.on_complete('')
                    continue

                # A slot is free — pick an LLM not busy in the active slots
                active_llm_ids = {lid for _, lid in running}
                entities_llm = getattr(framework_model, 'entities_llm', [])
                next_llm = next(
                    (llm for llm in entities_llm if llm.get('id') not in active_llm_ids),
                    framework_model.entity_llm_current
                )

                logger_info(
                    f"🎭 Launching agent '{name}' "
                    f"(slot {len(running) + 1}/{parallel_max}, LLM {next_llm.get('name', '?')})"
                )

                # A copy of the model — each parallel slot works independently
                # (entity_llm_current and other mutable state must not be shared between slots)
                model_copy = copy.deepcopy(framework_model)
                model_copy.entity_llm_current = next_llm
                model_copy.queued_at = None

                async_task = asyncio.create_task(ai_framework.framework_run(model_copy))

                if name not in AI_FRAMEWORK_DISPATCH_RUNNING:
                    AI_FRAMEWORK_DISPATCH_RUNNING[name] = []
                AI_FRAMEWORK_DISPATCH_RUNNING[name].append((async_task, next_llm.get('id') or 0))

                async_task.add_done_callback(
                    lambda t, n=name: _ai_framework_dispatch_done_callback(t, n)
                )

        except Exception as e:
            backtrace = traceback.format_exc()
            logger_info(
                f"❌ Failure launching ai framework: {e}."
                f"Full call stack:\n{backtrace}"
            )


# Deprecated aliases of the `ai_.ai_thread` names — the module moved here and the names
# followed the file; the old ones keep answering (registry: clacoto/clacoto_alias.py).
ai_thread_framework_run = ai_framework_dispatch_run
AI_FRAMEWORK_QUEUE_TTL = AI_FRAMEWORK_DISPATCH_QUEUE_TTL
async_task_running = AI_FRAMEWORK_DISPATCH_RUNNING


def _ai_framework_dispatch_done_callback(task, name):
    try:
        task.result()
    except asyncio.CancelledError:
        logger_info(f"🛑 Async task '{name}' was cancelled")
    except Exception as e:
        logger_info(f"❌ Async task '{name}' finished with an error: {e}\n{traceback.format_exc()}")

    if name in AI_FRAMEWORK_DISPATCH_RUNNING:
        AI_FRAMEWORK_DISPATCH_RUNNING[name] = [(t, lid) for t, lid in AI_FRAMEWORK_DISPATCH_RUNNING[name] if t is not task]
        if not AI_FRAMEWORK_DISPATCH_RUNNING[name]:
            del AI_FRAMEWORK_DISPATCH_RUNNING[name]

    logger_info(f"✅ Async task '{name}' completed")
