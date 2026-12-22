"""In-process events: subscribe coroutine handlers by name, emit without waiting.

Search: in-process pub sub by name, emit an event without waiting, subscribe a handler to an event type
Documentation: async_background

`event_subscribe` appends a handler to a module dict — there is no unsubscribe, and a
repeated call delivers the same event twice. `event_emit` starts each handler as its
own task, so a running event loop is required and a handler's exception reaches only
the log.
"""
import asyncio
import traceback
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from clacoto_tools.logging_.logging_ import logger_info

EventHandler = Callable[['Event'], Awaitable[None]]

_subscribers: dict[str, list[EventHandler]] = defaultdict(list)


@dataclass
class Event:
    type: str
    payload: dict[str, Any] = field(default_factory=dict)


def event_subscribe(event_type: str, handler: EventHandler):
    """Subscribe a coroutine handler to an event type.

    Search: subscribe a handler to an event type, register a coroutine on an event name, in-process pub sub subscribe

    Args:
        event_type: event name — an arbitrary string, there is no type registry.
        handler: coroutine function, takes an `Event`.

    ⚠ Subscriptions live in a module dict and last until the end of the process: there
    is no unsubscribe, and a repeated call adds the same handler a second time — and
    the event arrives there twice.
    """
    _subscribers[event_type].append(handler)


def event_emit(event_type: str, payload: dict[str, Any] | None = None):
    """Broadcast an event to subscribers without waiting for them to finish.

    Search: broadcast an event to subscribers, emit an event without waiting, fire an event by name

    Args:
        event_type: event name; without subscribers the call is a no-op.
        payload: payload, lands in `Event.payload`.

    ⚠ Handlers go through `asyncio.create_task`, so a **running event loop** is needed —
    a call from synchronous code outside a loop will fail. A handler exception does not
    come back here: it is only written to the journal.
    """
    event = Event(type=event_type, payload=payload or {})

    for handler in _subscribers.get(event_type, []):
        asyncio.create_task(_event_handler_run(handler, event))


async def _event_handler_run(handler: EventHandler, event: Event):
    try:
        await handler(event)
    except Exception as e:
        backtrace = traceback.format_exc()
        logger_info(
            f"❌ Error in event handler '{event.type}': {e}. Full traceback:\n{backtrace}"
        )
