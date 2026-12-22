# Redis queue — RQ queues by name without importing the stack at module load

> Create and fetch python-rq queues from a process that only needs a queue handle, with the heavy library loaded lazily.

Search: rq queue init get, redis task queue by name, python-rq queue cache, create worker queues at startup, rq queue handle without heavy import

## 1. What it is for

`redis_queue` wraps the `rq` `Queue` object. `redis_queue_init` creates the named queues once at
application start; `redis_queue_get` returns a queue by name and creates it on demand. Both use
the project Redis connection.

The `rq` import is deferred until a queue is actually built, so collecting tests or importing
the module does not load the RQ stack into every worker.

## 2. How to call

```python
from clacoto_tools.redis_.redis_queue import redis_queue_init, redis_queue_get

queues = redis_queue_init(['mail', 'reports'])
mail = redis_queue_get('mail')
```

`redis_queue_init(queues: list[str])` returns the process-local `name -> queue` cache.
`redis_queue_get(name: str)` returns one queue and caches it. A queue object is a wrapper; the
queue itself lives in Redis and is visible to workers in other containers.

The connection itself comes from `redis_`: `redis_conn_get()` keeps one client per process, with
the address from `REDIS_URL`. The client returns `bytes`; read a string with
`redis_text(value, default='')`, never with `str()`, which gives `b'…'` together with the quotes.

## 3. Worked example

Register the queues at startup and hand one to a task producer:

```python
from clacoto_tools.redis_.redis_queue import redis_queue_init, redis_queue_get

redis_queue_init(['mail', 'reports'])
reports = redis_queue_get('reports')
job = reports.enqueue('tasks.build_report', 42)
```

The worker only needs the same Redis connection and the queue name. It can call
`redis_queue_get('reports')` without the init call.

## 4. Known problems

- The cache is per process. A queue created in one process is not in another process's cache,
  but it exists in Redis; `redis_queue_get` creates the wrapper on demand.
- Importing the module does not connect to Redis. The first queue call needs a working
  `redis_conn_get` connection.
- The module creates queues, it does not run workers or register task functions.
- A long-form import (`clacoto_tools.redis_.redis_`) loads the connection module a second time;
  each module instance keeps its own client.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          4be102e3
redis         6f002587
redis_queue   6d90e9d6
-->
