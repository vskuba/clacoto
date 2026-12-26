# Work inside one process — loop event, thread with callback, queues, events

> Four small modules cover the same question: how work runs in the process that started
> the app — where the event loop is kept, how to pause and wake it, how to start a
> coroutine beside it, and how parts of one program hand things to each other.

Search: work inside one process, pause and wake the event loop from outside, thread that calls the ui back, named queues between threads, fire an event by name

## 1. Purpose

`async_.py` keeps the application's event loop in a module variable so any thread can
hold it on an event, release the event or cancel a registered task. `thread_.py` starts a
coroutine in a daemon thread and brings the result back to the UI thread. `queue_.py`
hands objects between threads of the process through named `queue.Queue`s. `event_.py`
broadcasts named events to coroutine subscribers. None of them crosses a process
boundary — for a neighbour container the project uses a broker, not this layer.

## 2. How to run

```python
import asyncio

from clacoto_tools.async_.async_ import async_loop_init, async_waiting_start, async_waiting_clear
from clacoto_tools.thread_.thread_ import thread_with_callback
from clacoto_tools.queue_.queue_ import queue_init, queue_get
from clacoto_tools.event_.event_ import event_subscribe, event_emit

async_loop_init(asyncio.get_running_loop(), task, 'main')   # once, at startup
async_waiting_clear()                                       # from any other thread
queue_init(['incoming', 'outgoing'])
event_emit('file.ready', {'path': '/tmp/a.txt'})
```

## 3. How it works

### 3.1 The loop event — `async_.py`

`async_loop_init(loop, loop_task, tread_name)` stores the loop, creates the waiting
event and registers the task by name — one set of module variables per process.
`async_waiting_start` then holds on the event until `async_waiting_clear` sets it; the
clear goes through `call_soon_threadsafe`, so a foreign thread may call it, and a closed
loop takes it without an exception. `async_loop_task_cancel` cancels the registered
task the same threadsafe way.

### 3.2 The thread with a callback — `thread_.py`

`thread_with_callback(init_func, callback_func, context)` starts a daemon thread that
runs `asyncio.run(init_func())` — its own loop, so objects bound to the application
loop (a database pool, a Redis client) do not work inside `init_func`. The result, or
the exception **as an object**, reaches `callback_func` through `context.after` — the
window is the only road back to the UI thread.

### 3.3 Named queues — `queue_.py`

`queue_init(names)` creates a batch at startup and returns the registry; `queue_get`
creates a queue on first ask — init is not required; `queue_get_all` returns the live
dict itself, not a copy.

### 3.4 Named events — `event_.py`

`event_subscribe` appends a coroutine handler to a module dict by event name;
`event_emit` starts every handler as its own task with the shared `Event` payload and
returns without waiting.

## 4. Known problems

1. **Everything here is silent without init.** The event functions and
   `async_loop_task_cancel` do nothing at all until `async_loop_init` has run — no
   error; only `async_waiting_is_active` logs that the wait is not active.
2. **The event is one per process.** A second waiter is released by the same single
   clear as the first; `async_waiting_is_active` cannot tell "no pause" from "not
   initialized".
3. **Events never unsubscribe.** A repeated `event_subscribe` delivers the same event
   twice, and a handler's exception reaches only the log.
4. **`event_emit` needs a running loop**, since handlers start with `create_task`;
   from plain synchronous code outside a loop it raises.
5. **Daemon threads do not finish on exit.** The process will not wait for a thread
   started by `thread_with_callback`, and a result delivered nowhere is lost silently.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          5f873af1
async         6341da2b
event         ee647a5a
queue         09f00427
thread        872a7a79
-->
