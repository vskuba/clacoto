"""Run a coroutine in a background thread and call the caller's thread back with the result.

Search: run a coroutine in another thread, deliver an async result to the ui thread, background task with callback
Documentation: async_background

`thread_with_callback` starts a daemon thread with its own event loop; the result — or
the exception object, not a raised exception — reaches `callback_func` through the
`after` method of the passed window object. Without that object the result is lost.
"""
import threading
import asyncio

from typing import Callable, Any


def thread_with_callback(init_func: Callable, callback_func: Callable, context: Any = None):
    """Run a coroutine in a separate thread and deliver the result to the UI thread.

    Search: run a coroutine in another thread, deliver an async result to the ui thread, background task with callback to tkinter

    Control returns immediately; the function does not wait for the result. The
    thread is daemonic: the process will not wait for it on exit.

    Args:
        init_func: coroutine function with no arguments — executed via `asyncio.run`.
        callback_func: receives the result; an exception arrives in it **as an object**,
            it is not raised.
        context: object with an `after` method (a Tk window) — used to return the
            callback to the UI thread. Without it the result is lost entirely.

    ⚠ `asyncio.run` creates its own event loop inside the thread, so objects bound
    to the application loop — a database pool, a Redis client — are unusable
    inside `init_func`.
    """
    def thread_target():
        result = None
        try:
            result = asyncio.run(init_func())
        except Exception as e:
            print(f"❌ Error in parser thread: {e}")
            result = e
        finally:
            if context and hasattr(context, 'after'):
                context.after(100, lambda: callback_func(result))

    threading.Thread(target=thread_target, daemon=True).start()
