"""The process's event-loop registry: remember the loop, hold on an event, cancel a task from a foreign thread.

Search: remember the running event loop, hold the loop on an event gate, cancel an asyncio task from outside the loop
Documentation: async_background

One set of module variables per process: `async_loop_init` stores the loop at startup,
`async_waiting_start` holds on the waiting event, `async_waiting_clear` releases it from any
thread, `async_loop_task_cancel` cancels a registered task by name. Without the init
call every other function here is a silent no-op.
"""
import asyncio
from clacoto_tools.logging_.logging_ import logger_info

async_loop: asyncio.AbstractEventLoop | None = None
waiting_event: asyncio.Event | None = None
async_loop_tasks: dict = {}


def async_loop_init(loop: asyncio.AbstractEventLoop, loop_task, tread_name):
    """Remember the application's event loop and its task — so they can be reached from a foreign thread.

    Search: remember the running event loop, reach the asyncio loop from another thread, register the loop task for later cancel, startup wiring of the event loop

    Called once at startup: without it the rest of the module's functions are silent.

    Args:
        loop: the application's running event loop.
        loop_task: the task that `async_loop_task_cancel` later cancels.
        tread_name: the name under which the task is put into the registry.

    ⚠ The loop, the waiting event, and the task registry live in module variables — one
    set per process. A repeated call overwrites the old loop, and the old waiting
    event stays hanging unset.
    """
    global async_loop, waiting_event, async_loop_tasks
    async_loop = loop
    waiting_event = asyncio.Event()
    async_loop_tasks[tread_name] = loop_task


async def async_waiting_start():
    """Stop — wait until someone calls `async_waiting_clear`.

    Search: pause the asyncio wait until someone clears, hold the loop on an event, wait for a signal from another thread

    ⚠ Without `async_loop_init` it returns at once and silently: there is simply
    no waiting event. The event is one per process — a second waiter is released by the same single
    `clear` as the first.
    """
    if waiting_event:
        logger_info('Asynchronous waiting: on')
        waiting_event.clear()
        await waiting_event.wait()


def async_waiting_clear():
    """Lift the pause set by `async_waiting_start` — callable from a foreign thread.

    Search: release the paused wait from another thread, clear the async waiting event, wake the loop that is waiting

    The flag is set through `call_soon_threadsafe`, so the call is safe from where
    the application's event loop does not run.

    ⚠ Without `async_loop_init` — an empty operation with no sign at all. The same
    fate for a closed loop: the signalling thread must not fall because the loop
    has outlived its time.
    """
    if async_loop and waiting_event:
        logger_info('Asynchronous waiting: flag reset')
        try:
            async_loop.call_soon_threadsafe(waiting_event.set)
        except RuntimeError:
            # The loop is closed — there is no one to deliver the flag to, a quiet empty operation.
            pass


def async_waiting_is_active() -> bool:
    """Is the pause set now — `True` until the waiting is released.

    Search: is the async wait set now, check the waiting flag, is the loop paused on the event

    Returns:
        bool: `False` both when there is no pause and when the module is not initialized —
        these two cases are indistinguishable from here.
    """
    if waiting_event:
        logger_info('Asynchronous waiting: active')
        return not waiting_event.is_set()
    logger_info('Asynchronous waiting: not active')
    return False


def async_loop_task_cancel(tread_name):
    """Cancel the task registered in `async_loop_init` — from any thread.

    Search: cancel the asyncio task by name from another thread, stop the registered loop task, kill the task running in the event loop

    Args:
        tread_name: the name under which the task was put.

    ⚠ An unknown name — a quiet empty operation. The cancellation does not arrive instantly:
    `call_soon_threadsafe` only puts it into the loop's queue. A closed loop —
    the same quiet empty operation: there is nothing left to cancel and no one to cancel it.
    """
    global async_loop, async_loop_tasks
    loop_task = async_loop_tasks.get(tread_name, None)
    if loop_task:
        try:
            async_loop.call_soon_threadsafe(loop_task.cancel)
        except RuntimeError:
            # The loop is closed — the cancellation will not arrive anywhere, but there is no need to fall outside.
            pass