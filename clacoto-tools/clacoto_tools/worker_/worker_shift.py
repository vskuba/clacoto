"""A worker shift: one job per installation, and it does not double.

Search: a worker shift that does not double, one rq job per installation, recurring background job with a redis lock, keep the shift running and revive it
Documentation: worker_shift

The namespace is `worker_`, i.e. the domain: the `rq` queue, the job, the lock
and the keeper over it. The rounds a shift spins **inside** itself are the
neighbouring `round_`: the skeleton "once every N seconds while the shift runs"
lives there.

This is not "work on an object" like a task pipeline: the queue message carries
nothing. One job raises the installation's background work — sockets, rounds,
anything — holds it for several hours and finishes by queuing its own successor.

Such a shift was started in two projects independently, and it matched down to
the number: shift length, job ceiling, lock term, its renewal pace, keeper step.
What differed was the queue name, the key name, the journal word and the work
itself — everything else was a copy.

## ⚠⚠ Why the shift is finite when the work is infinite

A restart every few hours gives three things an infinite job does not: code
updates without a manual restart, a reset of accumulated connections, and a
natural point where a dead worker is replaced by a live one.

## ⚠⚠ The lock lives minutes, not the whole shift

The key's term is short, and the shift extends it **from inside** the job. Were
we to set it for six hours at once — a hard-killed worker (`SIGKILL`, a container
crash) would lock the work for all six: `finally` does not run in that case, and
there is no one to remove the key.

Hence also the liveness marker: a live shift extends the key, a dead one does
not. No need to poll `rq` and guess whose key it is.

## ⚠⚠ The keeper is permanent, not a one-shot at startup

The shift queues its successor itself — but only if it lives to reach that line.
A worker container restart cuts it mid-word, and there is no one left to queue a
new one: the shift itself is dead, and whoever queued it at startup has done
their deed and will not return. The installation is left without background
work while the panel looks alive.

A one-shot keeper only fixes the case "both containers restarted". The case "one
worker restarted" — the same one and far more frequent — remains. The keeper
must be someone who survives the worker's crash, and it must keep watch all the
time.

An hour of such downtime already happened in ExampleAi, and it was noticed by
accident.

## ⚠⚠ The entry point stays in the project and cannot be moved here

`rq` restores a job **by the full module name** from Redis: the worker lives in a
separate container and receives a reference, not code. Put the entry point here —
and the worker would raise `worker_.worker_shift.…`, which does not know what
work to spin.

So exactly two things stay in the project: the entry-point function (its name
goes to Redis) and six arguments — queue, key, journal word, work, shift length,
keeper step. Everything else is here.
"""

import asyncio

from clacoto_tools.logging_.logging_ import logger_info, logging_init
from clacoto_tools.mysql_.mysql_ import mysql_pool_close
from clacoto_tools.redis_.redis_ import redis_conn_get
from clacoto_tools.redis_.redis_queue import redis_queue_get

# Shift length. Less than an hour — and restarts start costing more than the work
# itself; more than a day — and a code edit does not reach a live shift.
WORKER_SHIFT_HOLD_SEC = 6 * 3600

# How much the job ceiling exceeds the shift. The work must be torn by its own
# term, not by `rq` from outside; the `rq` default (180 s) is two orders of
# magnitude unfit here.
WORKER_SHIFT_JOB_EXTRA_SEC = 600

WORKER_SHIFT_RESULT_TTL = 3600

# Lock term and its renewal pace — see the ⚠⚠ in the header. We renew noticeably
# more often than it expires: one missed beat must not unlock the work.
WORKER_SHIFT_LOCK_TTL = 150
WORKER_SHIFT_BEAT = 60

# How often the keeper checks whether the shift is alive. A check costs one Redis
# command, and queuing blind is safe — it is locked by the same key. Half a
# minute — comfortably more often than the lock term.
WORKER_SHIFT_KEEP_STEP = 30


def worker_shift_lock(key: str, ttl: float = WORKER_SHIFT_LOCK_TTL) -> bool:
    """Take the shift lock. `False` — it is already running or waiting in the queue.

    Search: take the shift lock, is another copy of this job already running, redis lock against a double worker shift

    Args:
        key: the lock key in Redis, its own per installation.
        ttl: the key term in seconds.

    ⚠ The term is short on purpose: while the shift runs, it extends the key itself
    (`worker_shift_beat`). A dead worker stops extending, and the place frees up in
    minutes, not in a shift.
    """
    return bool(redis_conn_get().set(key, '1', nx=True, ex=int(ttl)))


def worker_shift_unlock(key: str) -> None:
    """Release the lock. A repeated call is harmless.

    Search: release the shift lock, let go of the worker job lock, free the shift for the next run
    """
    redis_conn_get().delete(key)


def worker_shift_busy(key: str) -> bool:
    """Whether a shift is running right now — this is how you see if a new one is needed.

    Search: is the shift running right now, does the job already run or wait, check if a new shift is needed
    """
    return bool(redis_conn_get().exists(key))


def worker_shift_enqueue(job, *, queue: str, key: str, what: str,
                  hold: float = WORKER_SHIFT_HOLD_SEC,
                  ttl: float = WORKER_SHIFT_LOCK_TTL,
                  result_ttl: float = WORKER_SHIFT_RESULT_TTL) -> str | None:
    """Queue a shift. `None` — a shift is already running.

    Search: queue the shift once without duplicating, enqueue an rq job guarded by a lock, reschedule a running job once

    Args:
        job: the entry-point function. ⚠ Must be importable by its full module
            name: a reference goes to Redis, not code (see the ⚠⚠ in the header).
        queue: the `rq` queue name.
        key: the lock key.
        what: whose shift — in a word, for the journal.
        hold: shift length; the job ceiling is computed from it.
        ttl: the lock term.
        result_ttl: how long `rq` keeps the outcome — successful and failed.

    Returns:
        The job id or `None` if a shift already exists.

    Raises:
        Exception: whatever the queue raised. The lock is **released** in that case:
            the key taken but no job — the work would stay locked until the term expired.

    ⚠ Safe to call from anywhere and as often as you like: the lock makes a repeated
    call a no-op, not a second shift for the same work.
    """
    if not worker_shift_lock(key, ttl):
        return None

    try:
        placed = redis_queue_get(queue).enqueue(
            job,
            job_timeout=int(hold + WORKER_SHIFT_JOB_EXTRA_SEC),
            result_ttl=int(result_ttl),
            failure_ttl=int(result_ttl),
        )
    except Exception:
        worker_shift_unlock(key)
        raise

    logger_info(f'{what}: shift queued [{placed.id[:8]}]')

    return placed.id


async def worker_shift_run(work, *, key: str, what: str, again=None,
                    hold: float = WORKER_SHIFT_HOLD_SEC,
                    ttl: float = WORKER_SHIFT_LOCK_TTL,
                    beat: float = WORKER_SHIFT_BEAT) -> str:
    """One whole shift: lock renewal, work, cleanup, the next shift.

    Search: one whole shift with lock renewal, the shift cycle of work and cleanup, run again after a hold

    Args:
        work: `await work(hold)` — the work itself; whatever it returns goes into
            the job outcome. As a string: a human reads it in the `rq` journal.
        key: the lock key.
        what: whose shift — in a word, for the journal.
        again: how to queue the next one; `None` — do not queue.
        hold: shift length, passed into `work`.
        ttl, beat: the lock term and renewal pace.

    Returns:
        What the work returned.

    ⚠ Own mini-infrastructure (`logging_init`, closing the MySQL pool): a separate
    `rq` process does not get the application startup, and a connection leak on
    every shift would hit the server limit within a day.

    ⚠⚠ The next shift is queued **after** `finally`, not inside it, and that is a
    decision. Inside, a crashed job would queue it too: a shift falling on its
    first second would recreate itself without a pause — a tight crash loop where
    the journal grows and the work does not run. Outside, a crashed shift waits
    for the keeper, i.e. half a minute, and that is exactly the pause.

    A successful shift queues the next one itself: otherwise a gap yawns between
    them until the keeper's nearest visit, and a gap is missed work.
    """
    logging_init()
    beating = asyncio.create_task(worker_shift_beat(key, what, ttl=ttl, every=beat))
    try:
        done = await work(hold)
    finally:
        beating.cancel()
        worker_shift_unlock(key)
        await mysql_pool_close()

    if again is not None:
        again()

    return str(done)


async def worker_shift_beat(key: str, what: str, ttl: float = WORKER_SHIFT_LOCK_TTL,
                     every: float = WORKER_SHIFT_BEAT) -> None:
    """Extend the lock while the shift is alive. Infinite — removed by cancelling the task.

    Search: extend the lock while the shift lives, renew the job lock heartbeat, keep the shift key from expiring

    ⚠ A Redis failure does not drop the work: it runs even without the key, and an
    extra shift will not be worse than its absence.
    """
    while True:
        try:
            redis_conn_get().set(key, '1', ex=int(ttl))
        except Exception as e:
            logger_info(f'{what}: shift key not extended: {e}')

        await asyncio.sleep(every)


def worker_shift_keep(enqueue, what: str,
                     step: float = WORKER_SHIFT_KEEP_STEP) -> asyncio.Future:
    """Start a keeper: brings the shift back when it is gone.

    Search: keeper that revives the lost shift, watchdog for a vanished job, bring the shift back when it is gone

    Args:
        enqueue: how to queue the shift — called blind, the lock will sort it out.
        what: whose shift — in a word, for the journal.
        step: how often to check.

    Returns:
        The keeper task. ⚠ **The caller must hold the reference**: a task without a
        reference can go to the garbage collector, and the keeper would vanish
        silently — i.e. exactly the failure it is meant to fix, only now invisible.

    ⚠ We queue the shift immediately, not waiting for the first visit: at startup
    it is usually absent, and there is no reason to wait half a minute.
    """
    _quietly(enqueue, what, 'shift started at startup')

    return asyncio.ensure_future(_keep(enqueue, what, step))


def worker_shift_keep_stop(task) -> None:
    """Dismiss the keeper. Call on server shutdown — it is infinite.

    Search: stop the keeper task, dismiss the shift watchdog on shutdown, stop reviving the shift
    """
    if task is not None and not task.done():
        task.cancel()


def _quietly(enqueue, what: str, why: str) -> None:
    """Queue the shift if it is absent. Does not raise and does not make noise.

    ⚠ Silence while the shift is alive is deliberate: the keeper checks twice a
    minute, and a line per visit would drown the journal — and with it the one
    line the keeper was started for.

    ⚠ A failure is no reason to fall either: the keeper is a background task, and
    an exception in it would sink into the `asyncio` log without a trace, killing
    the keeper for good at the same time.
    """
    try:
        if enqueue():
            logger_info(f'{what}: {why}')
    except Exception as e:
        logger_info(f'{what}: could not queue the shift: {e}')


async def _keep(enqueue, what: str, step: float) -> None:
    """The keeper's body: sleeps and brings the shift back when it is gone."""
    while True:
        await asyncio.sleep(step)
        _quietly(enqueue, what,
                              'shift restarted — the previous one did not return')
