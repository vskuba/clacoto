"""`worker_shift` tests: the shift lock, queuing, renewal, the keeper — offline.

Redis, the `rq` queue, the MySQL pool and the journal are fakes: the shift's live
logic is checked (who won the lock, what the job ceiling is computed from, what is
cleaned up on any exit, when the keeper stays silent and when it raises a shift),
without containers.
"""
import asyncio
from contextlib import suppress
from types import SimpleNamespace

import pytest

import clacoto_tools.worker_.worker_shift as mod


# ————— the lock: who won —————


def test_lock_takes_free_key_and_refuses_busy_one(monkeypatch):
    """The first SET NX takes the lock, the second — refusal; the same key lives."""
    env = _wire(monkeypatch)

    assert mod.worker_shift_lock('shift:key') is True
    assert mod.worker_shift_lock('shift:key') is False
    assert env.redis.store['shift:key'][0] == '1'
    # both calls are exactly NX: without it the second would simply overwrite a foreign lock
    assert [nx for _, nx, _ in env.redis.sets] == [True, True]


def test_lock_casts_ttl_to_whole_seconds(monkeypatch):
    """Redis understands only whole seconds — a fractional ttl must be truncated, not sent as a string."""
    env = _wire(monkeypatch)

    mod.worker_shift_lock('k', ttl=150.9)

    assert env.redis.sets[0] == ('k', True, 150)


def test_busy_follows_the_lock(monkeypatch):
    """`busy` reads the same key: taken before the shift, free after cleanup."""
    env = _wire(monkeypatch)

    assert mod.worker_shift_busy('k') is False
    mod.worker_shift_lock('k')
    assert mod.worker_shift_busy('k') is True

    mod.worker_shift_unlock('k')
    assert mod.worker_shift_busy('k') is False


def test_unlock_is_harmless_when_repeat(monkeypatch):
    """Repeated cleanup without a lock — harmless: `finally` can run into an already removed one."""
    env = _wire(monkeypatch)

    mod.worker_shift_unlock('k')
    mod.worker_shift_unlock('k')

    assert env.redis.deletes == ['k', 'k']
    assert mod.worker_shift_busy('k') is False


# ————— queuing —————


def test_enqueue_places_job_with_limits_from_hold(monkeypatch):
    """Job ceiling = shift + margin; the outcome lives result_ttl; the lock stays taken."""
    env = _wire(monkeypatch)
    queue = _Queue()
    names = []
    monkeypatch.setattr(mod, 'redis_queue_get',
                        lambda name: names.append(name) or queue)

    job_id = mod.worker_shift_enqueue(_job, queue='shifts', key='k', what='app',
                                      hold=3600, result_ttl=90.5)

    assert job_id == queue.job_id
    assert names == ['shifts']
    [placed] = queue.calls
    assert placed[0] is _job
    assert placed[1]['job_timeout'] == 3600 + mod.WORKER_SHIFT_JOB_EXTRA_SEC
    assert placed[1]['result_ttl'] == placed[1]['failure_ttl'] == 90
    assert mod.worker_shift_busy('k') is True  # the lock is held by the shift, not by enqueue
    assert any('shift queued' in m and 'd48a1f0e' in m for m in env.logs)


def test_enqueue_default_limits_follow_declared_constants(monkeypatch):
    """Defaults come from the module constants: shift + margin, not the `rq` ceiling (180 s)."""
    env = _wire(monkeypatch)
    queue = _Queue()
    monkeypatch.setattr(mod, 'redis_queue_get', lambda name: queue)

    mod.worker_shift_enqueue(_job, queue='q', key='k', what='t')

    [(_, kw)] = queue.calls
    assert kw['job_timeout'] == mod.WORKER_SHIFT_HOLD_SEC + mod.WORKER_SHIFT_JOB_EXTRA_SEC
    assert kw['result_ttl'] == kw['failure_ttl'] == mod.WORKER_SHIFT_RESULT_TTL


def test_enqueue_is_noop_when_shift_busy(monkeypatch):
    """A shift already running — a repeated call is a no-op, not a second shift: no job, no noise."""
    env = _wire(monkeypatch)
    queue = _Queue()
    monkeypatch.setattr(mod, 'redis_queue_get', lambda name: queue)
    mod.worker_shift_lock('k')

    assert mod.worker_shift_enqueue(_job, queue='q', key='k', what='t') is None
    assert queue.calls == []
    assert mod.worker_shift_busy('k') is True  # nobody touched the live lock


def test_enqueue_releases_lock_when_queue_rejects(monkeypatch):
    """The broker refused — the lock is removed and the error goes out: otherwise the work is locked with no job."""
    env = _wire(monkeypatch)
    queue = _Queue(error=ConnectionError('redis down'))
    monkeypatch.setattr(mod, 'redis_queue_get', lambda name: queue)

    with pytest.raises(ConnectionError, match='redis down'):
        mod.worker_shift_enqueue(_job, queue='q', key='k', what='t')

    assert mod.worker_shift_busy('k') is False


# ————— the whole shift —————


def test_run_returns_work_result_as_string_and_cleans_up(monkeypatch):
    """A successful shift: the result as a string for the `rq` journal, lock removed, pool closed, journal started."""
    env = _wire(monkeypatch)
    holds = []

    async def work(hold):
        holds.append(hold)
        env.events.append('work')
        return {'installed': True}

    async def scenario():
        return await mod.worker_shift_run(work, key='k', what='t', hold=3600)

    done = asyncio.run(scenario())

    assert done == str({'installed': True})
    assert holds == [3600]
    assert 'k' not in env.redis.store and env.redis.deletes == ['k']
    assert env.closes == [True]
    # order: infrastructure before the work, cleanup after
    assert [e for e in env.events if e in ('logging', 'work')] == ['logging', 'work']
    assert env.events[-1] == 'close'


def test_run_failed_shift_frees_key_but_leaves_next_to_keeper(monkeypatch):
    """⚠⚠ A crashed shift cleans up after itself but does NOT queue the next — otherwise a crash loop."""
    env = _wire(monkeypatch)
    again_calls = []

    async def work(hold):
        raise RuntimeError('work crashed')

    async def scenario():
        return await mod.worker_shift_run(work, key='k', what='t', again=lambda: again_calls.append(1))

    with pytest.raises(RuntimeError, match='work crashed'):
        asyncio.run(scenario())

    assert env.redis.deletes == ['k'] and 'k' not in env.redis.store
    assert env.closes == [True]
    assert again_calls == []


def test_run_success_schedules_next_shift_after_cleanup(monkeypatch):
    """⚠⚠ The next shift is queued AFTER all cleanup, not inside `finally`."""
    env = _wire(monkeypatch)
    snapshots = []

    async def work(hold):
        return 'ok'

    def again():
        snapshots.append((list(env.redis.deletes), list(env.closes)))

    async def scenario():
        return await mod.worker_shift_run(work, key='k', what='t', again=again)

    assert asyncio.run(scenario()) == 'ok'
    assert snapshots == [(['k'], [True])]  # by queuing time the lock is removed, the pool closed


def test_run_cancels_beater_when_shift_ends(monkeypatch):
    """The shift ended — the beater must be removed, not left extending a dead key."""
    env = _wire(monkeypatch)
    started, cancelled = [], []

    async def fake_beat(key, what, ttl=None, every=None):
        started.append(key)
        try:
            while True:
                await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    async def work(hold):
        await asyncio.sleep(0)  # a live shift always yields the loop: the beater manages to start
        return 'ok'

    monkeypatch.setattr(mod, 'worker_shift_beat', fake_beat)

    async def scenario():
        return await mod.worker_shift_run(work, key='k', what='t')

    asyncio.run(scenario())

    assert started == ['k']
    assert cancelled == [True]


# ————— lock renewal —————


def test_beat_extends_lock_until_cancelled(monkeypatch):
    """The beater extends the same key without NX and lives until cancelled."""
    env = _wire(monkeypatch)

    async def scenario():
        task = asyncio.ensure_future(mod.worker_shift_beat('k', 't', ttl=40, every=0.005))
        await asyncio.sleep(0.08)
        assert not task.done()
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    asyncio.run(scenario())

    # one missed beat must not unlock the work: there are deliberately several beats
    assert len(env.redis.sets) >= 3
    assert all((key, nx, ex) == ('k', False, 40) for key, nx, ex in env.redis.sets)


def test_beat_survives_redis_failure_and_notes_it(monkeypatch):
    """⚠ A Redis failure does not drop the shift: renewal quietly keeps trying, the shift runs without the key."""
    env = _wire(monkeypatch, fail_set=True)

    async def scenario():
        task = asyncio.ensure_future(mod.worker_shift_beat('k', 't', every=0.005))
        await asyncio.sleep(0.05)
        attempts = len(env.redis.sets)
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        return attempts

    attempts = asyncio.run(scenario())

    assert attempts >= 2  # the loop did not die after the first failure
    assert any('shift key not extended' in m for m in env.logs)


# ————— the keeper —————


def test_keep_raises_shift_immediately_and_stop_dismisses_it(monkeypatch):
    """At startup the shift is queued at once, not waiting for a step; a dismissed keeper is a cancelled task."""
    env = _wire(monkeypatch)
    calls = []

    def enqueue():
        calls.append(1)
        return 'job-1'

    async def scenario():
        task = mod.worker_shift_keep(enqueue, 't', step=10)  # a huge step — only the startup call
        assert len(calls) == 1
        assert not task.done()
        mod.worker_shift_keep_stop(task)
        with suppress(asyncio.CancelledError):
            await task
        return task

    task = asyncio.run(scenario())

    assert task.cancelled()
    assert any('shift started at startup' in m for m in env.logs)


def test_keep_stays_quiet_while_shift_alive(monkeypatch):
    """A live shift — silence: enqueue is called blind every step, the journal does not drown."""
    env = _wire(monkeypatch)
    calls = []

    def enqueue():  # like a live worker_shift_enqueue with the lock taken
        calls.append(1)
        return None

    async def scenario():
        task = mod.worker_shift_keep(enqueue, 't', step=0.005)
        await asyncio.sleep(0.05)
        mod.worker_shift_keep_stop(task)
        with suppress(asyncio.CancelledError):
            await task

    asyncio.run(scenario())

    assert len(calls) >= 2  # the keeper was checking, not asleep
    assert env.logs == []   # not a single line while the shift is alive


def test_keep_restores_shift_when_previous_died(monkeypatch):
    """The keeper's essence: the shift vanished — within a couple of steps it is raised anew and named."""
    env = _wire(monkeypatch)
    mod.worker_shift_lock('k')  # at startup the shift is alive

    def enqueue():
        if mod.worker_shift_busy('k'):
            return None
        mod.worker_shift_lock('k')
        return 'job-2'

    async def scenario():
        task = mod.worker_shift_keep(enqueue, 't', step=0.005)
        await asyncio.sleep(0.03)
        env.redis.delete('k')   # the worker died — the key expired, the keeper does not see it directly
        await asyncio.sleep(0.05)
        mod.worker_shift_keep_stop(task)
        with suppress(asyncio.CancelledError):
            await task

    asyncio.run(scenario())

    assert mod.worker_shift_busy('k') is True
    assert any('shift restarted' in m for m in env.logs)


def test_keep_survives_enqueue_crash_and_keeps_trying(monkeypatch):
    """⚠ An exception in a background task would sink without a trace — the keeper must swallow it and live."""
    env = _wire(monkeypatch)
    state = {'n': 0}

    def enqueue():
        state['n'] += 1
        if state['n'] == 1:
            raise ConnectionError('redis down')
        return None

    async def scenario():
        task = mod.worker_shift_keep(enqueue, 't', step=0.005)
        await asyncio.sleep(0.05)
        assert not task.done()
        mod.worker_shift_keep_stop(task)
        with suppress(asyncio.CancelledError):
            await task

    asyncio.run(scenario())

    assert state['n'] >= 2  # after the crash the keeper kept checking
    assert any('could not queue the shift' in m for m in env.logs)


def test_keep_stop_tolerates_none_and_finished_task(monkeypatch):
    """Nothing to dismiss or already dismissed — harmless: it will be called on server shutdown anyway."""
    mod.worker_shift_keep_stop(None)

    async def scenario():
        task = asyncio.ensure_future(asyncio.sleep(0))
        await task
        mod.worker_shift_keep_stop(task)
        return task

    task = asyncio.run(scenario())

    assert task.done() and not task.cancelled()


# ————— constants: the declared relations —————


def test_constants_hold_documented_relations():
    """We renew noticeably more often than the lock expires; the keeper — more often than the lock term."""
    assert mod.WORKER_SHIFT_BEAT * 2 < mod.WORKER_SHIFT_LOCK_TTL
    assert mod.WORKER_SHIFT_KEEP_STEP < mod.WORKER_SHIFT_LOCK_TTL
    assert mod.WORKER_SHIFT_JOB_EXTRA_SEC > 0
    assert mod.WORKER_SHIFT_HOLD_SEC > mod.WORKER_SHIFT_LOCK_TTL


# ————— fakes —————


class _Redis:
    """Redis fake: SET/DELETE/EXISTS for the lock — a dict in the process.

    `fail_set=True` — every SET attempt raises, like an unreachable server.
    """

    def __init__(self, fail_set=False):
        self.store = {}      # key → (value, ex)
        self.sets = []       # history of (key, nx, ex)
        self.deletes = []
        self.fail_set = fail_set

    def set(self, key, value, nx=False, ex=None):
        self.sets.append((key, nx, ex))
        if self.fail_set:
            raise ConnectionError('redis unreachable')
        if nx and key in self.store:
            return None      # a live redis returns None on a refused SET NX
        self.store[key] = (value, ex)
        return True

    def delete(self, key):
        self.deletes.append(key)
        self.store.pop(key, None)

    def exists(self, key):
        return 1 if key in self.store else 0


class _Queue:
    """`rq` queue fake: enqueue remembers the arguments and can raise, like a live broker."""

    def __init__(self, error=None, job_id='d48a1f0e-77c2'):
        self.error, self.job_id, self.calls = error, job_id, []

    def enqueue(self, job, **kw):
        self.calls.append((job, kw))
        if self.error is not None:
            raise self.error
        return SimpleNamespace(id=self.job_id)


def _wire(monkeypatch, *, fail_set=False):
    """Replace everything external around the module; return an environment with journals and events."""
    redis = _Redis(fail_set=fail_set)
    env = SimpleNamespace(redis=redis, logs=[], events=[], closes=[])

    async def close_pool():
        env.closes.append(True)
        env.events.append('close')
        await asyncio.sleep(0)  # yield to the loop: during this the cancellation reaches the beater

    monkeypatch.setattr(mod, 'redis_conn_get', lambda: redis)
    monkeypatch.setattr(mod, 'logger_info', lambda msg, **kw: env.logs.append(msg))
    monkeypatch.setattr(mod, 'logging_init', lambda: env.events.append('logging'))
    monkeypatch.setattr(mod, 'mysql_pool_close', close_pool)
    return env


def _job():  # the shift's entry point — it is only placed here, never called
    pass
