# Worker shift — one recurring job per installation that does not double

> One job for the whole installation, which does not double: a lock with a short
> term, a renewal from inside the job, a permanent watcher outside. There is nothing in the queue's
> message — a shift has one job, and it is known beforehand.

Search: one rq job per installation, recurring background job with a redis lock, keep a worker shift alive, revive a worker shift

<!-- pattern_lint: allow cyrillic — the quoted Russian word is language data -->

## 1. Purpose

Run one recurring job per installation without doubling it.

## 2. Commands

```python
from clacoto_tools.worker_.worker_shift import worker_shift_enqueue, worker_shift_keep
```

## 3. How it works

### 3.1 ⚠ Why the namespace is `worker_`, not `shift_`

At first it was also called `shift_` — by a word with which both projects call a shift. The name
turned out bad: a "смена" (the Russian word for "shift") is a **local metaphor**, and a namespace is read by one who
does not know the project. A `shift` without context is both a bit's shift, and a changeover, and
a schedule's change.

A `worker_` names a **subject domain**: a queue `rq`, a job, a lock, a watcher
over it. The neighbors are built the same way — `mysql_`, `redis_`, `http_`, `round_`:
a namespace is about a subject, not about a device.

⚠ The division with a `round_` is by essence: a worker holds a shift, a shift spins rounds.
The skeleton "once per N seconds, while a shift goes" — is there.

### 3.2 What a shift is and how it differs from a job

A pipeline's job — is work **over an object**: its number lies in a message, and
a worker takes as many jobs as there are in a queue. A shift — is different: it is one per
installation, and there is nothing in a message.

| | A job | A shift |
|---|---|---|
| in a message | an object's number | nothing |
| how many at once | as many as in a queue | exactly one |
| how long | until the end of the work | a fixed term (hours) |
| who sets the next one | the one who created the object | itself and a watcher |

A shift is raised under background work that has no "subject": to hold sockets,
to spin rounds, to poll an external system.

### 3.3 ⚠⚠ Why a shift is finite if the work is infinite

A restart once in several hours gives three things an infinite
job does not give:

* **an update of code** — without a manual restart of a container;
* **a reset of the accumulated** — connections, sessions, a process's memory;
* **a replacement point** — a dead worker is replaced by a live one itself.

The default term — six hours (`WORKER_SHIFT_HOLD_SEC`). Under an hour — and the restarts
begin to cost dearer than the work itself; over a day — and an edit of code does not reach
a live shift.

### 3.4 ⚠⚠ A lock lives minutes, not a whole shift

A `single-flight` key is set for **150 seconds** and is renewed from inside the job
each minute (`WORKER_SHIFT_LOCK_TTL`, `WORKER_SHIFT_BEAT`).

The temptation to set it right away for six hours is great — and it is wrong. A hard-killed
worker (a `SIGKILL`, a container's fall) would lock the work for all six hours:
a `finally` in such a case does not execute, and there is nobody to take the key off.

From this also comes a **sign of life**: a live shift renews a key, a dead one —
does not. To poll an `rq`, to parse its states and to guess whose key this is, is not needed.

### 3.5 ⚠⚠ A watcher is permanent, not one-off at a start

A shift sets the next one for itself — but **only if it lives to**
this line. A restart of a worker's container cuts it mid-word, and to set a new one
there is nobody left: itself is dead, and the one who set it at a start did its
deed and will not return.

The outcome — an installation without background work while a panel works in appearance. In an
`rq`'s journal there is only an `AbandonedJobError`.

A one-off watcher fixes **a half**: the case "both containers were restarted". The case
"one worker was restarted" — is the same and far more frequent — remains. To watch is obliged to be the one who outlives
a worker's fall (that is, a web-process), and
to watch all the time: a `worker_shift_keep` looks in twice a minute.

⚠ An hour of such idleness already happened in ExampleAi, and it was noticed by chance.

⚠ A look-in costs one Redis command, and a blind setting is safe: it is
locked by the same key, and with a live shift it is a no-op.

### 3.6 ⚠⚠ An entry point stays in the project, and it cannot be moved into the layer

An `rq` restores a job **by the module's full name**: a worker lives in
a separate container and receives a reference from a Redis, not code.

Put an entry point into the layer — and a worker would raise a `worker_.worker_shift.…` that does
not know which work to spin. Which is why exactly two things remain in a project:

1. an entry-point function (its name leaves into a Redis);
2. six arguments — a queue, a lock's key, a journal's word, a work, a shift's term, a watcher's
   step.

Everything else — is in the layer.

### 3.7 How the project's side looks

```python
from clacoto_tools.worker_.worker_shift import (worker_shift_enqueue, worker_shift_keep,
                                               worker_shift_keep_stop, worker_shift_run)

QUEUE, WHAT, KEY = 'myqueue', 'my_worker', 'my_worker:flight'
HOLD_SEC, KEEP_STEP = 6 * 3600, 30

_keep_task = None                      # ⚠ the reference is held by the project, see §4


def my_worker_enqueue():
    return worker_shift_enqueue(my_worker_job_run, queue=QUEUE, key=KEY,
                         what=WHAT, hold=HOLD_SEC)


def my_worker_job_run():               # ⚠ do not move into the layer, see §4
    return asyncio.run(worker_shift_run(_work, key=KEY, what=WHAT,
                                 again=my_worker_enqueue, hold=HOLD_SEC))


async def _work(hold_sec):
    result = await my_work(hold_sec)
    return f'shift finished: {result}'


async def my_worker_recover():         # from the application's start, once
    global _keep_task
    _keep_task = worker_shift_keep(my_worker_enqueue, WHAT, step=KEEP_STEP)


async def my_worker_keep_stop():       # on a server's stop
    worker_shift_keep_stop(_keep_task)
```

## 4. Known problems

- **⚠⚠ The caller is obliged to hold the watcher's reference.** A task without a reference may
  go into the garbage collector, and the watcher will disappear **silently** — that is exactly the
  failure it is called to fix, only now unnoticed. The layer does not
  hold it deliberately: a project's state lives in a project, like a `round_mem`.

- **⚠⚠ The next shift is set after a `finally`, not inside.** Inside it would be set
  also by a failed job: a shift falling in the first second
  would recreate itself without a pause — a tight ring of falls, in which a journal
  grows, and the work does not go. Outside, a failed one waits for a watcher, and that is the very
  pause.

- **⚠⚠ In tests one must substitute the layer, not the project.** A `redis_conn_get` and
  a `redis_queue_get` are read here, and a patch at the former dwelling does not
  act at all — a test greens, silently walking into a live Redis and setting a real
  shift into a queue. A watcher's step thereby remains a project's argument: it is read at
  the moment of a call, and a patch before a call works.

- **⚠ A lock's key is own for each installation.** One key for two would mean
  a shift of one project locking a shift of another.

- **⚠ A Redis failure does not drop the work.** A renewal silently writes into a journal and goes
  further: the work spins even without a key, and an extra shift will not be worse than its
  absence.

- **⚠ A job's ceiling is bigger than a shift's** (`WORKER_SHIFT_JOB_EXTRA_SEC`): the work must be torn
  by its own term, not by an `rq` from outside. An `rq`'s default (180 s) here does not
  serve by two orders.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          aba772e0
worker_shift  73e2f718
-->
