# LLM Rules — routing, fallback, parallelism

> The provider is chosen by the model's name, the order — by priority with demotion of failing
> ones. Every call is written into the journal: without the journal neither the cost nor the
> failure reason is recoverable.

Search: provider chosen by model prefix, priority and fallback of models, when to switch provider, request journal for llm calls, prompts and untrusted data

## 1. Choosing the provider by the model's name

The model's name carries the provider's prefix (`<provider>/<model>`), and the client is
chosen by comparing the prefix. This gives one place where a new provider is added, and the
absence of branching throughout the code.

```python
name = model_name.lower()
for provider, factory in LLM_PROVIDERS.items():
    if name.startswith(provider + '/'):
        return factory(model_name)
raise ValueError(f"Unknown provider for model: {model_name}")
```

Providers not following the common scheme (their own SDK, their own authorization format) are
started with a separate factory method — but the entry point stays one.

## 2. Priority and fallback

An agent has an ordered list of models. The order is set by the position field, not by the
insertion order.

### 2.1 Demoting a failing model

A model that answered with a limit error is marked with a timestamp, and the sorting puts it
at the end:

```sql
ORDER BY rate_limit_at ASC, position ASC
```

The meaning: while the mark is empty (`NULL` first) — the priority works; as soon as a model
fires a limit, it goes down and returns by itself when the others also get marked or the mark
resets.

### 2.2 When to switch

Switching to the next model is worth it on errors that are **not about the request's
content**: the limit exhausted, an authorization refusal, a billing problem, too large input,
the provider's internal error, service unavailability.

**Do not switch** on errors that will repeat with any provider: an invalid request format,
moderation triggered by the content, a logic error in the code. Otherwise one bad request
iterates through and "burns" all models in turn.

The list of models exhausted is an honest error upward, not a quiet `None`.

## 3. Timeouts

- **a connect timeout** — short (units of seconds): an unavailable host should be discovered
  fast
- **a response timeout** — tens of seconds and more: generation is long by its nature
- a timeout is always mandatory. A call without a timeout will one day hang a worker forever

## 4. Parallelism

When several agents work simultaneously, a distribution mechanism is needed:

- **slots**: a fixed number of simultaneous executors
- parallel slots are worth spreading **over different models** — otherwise everyone hits the
  limit of one provider and parallelism turns into a queue
- a busy slot is marked in the DB with the capture time; **an expired capture is released by
  TTL** — otherwise a fallen process holds the slot forever
- the TTL is the only protection against "hung" tasks; it is chosen larger than the longest
  expected call

## 5. The request journal

Every call is written: agent, model, time, input/output tokens, duration, status, error.
Without this the basic questions are unanswered: what it costs, what slows things down, why
the provider switched.

- **the journal must have a TTL** and cleanup: it grows faster than all the other tables
- **derived metrics are cached** (throughput, mean duration): computing them per request over
  the whole table is arranging a degradation for yourself
- a metric must have **a default value** for the case of an empty journal: a fresh
  installation must not divide by zero
- **writing to the journal must not drop the call** — a `try/except` wrapper (the same
  principle as in [observability](observability.md))

## 6. Prompts and data

1. Prompts are stored so that a person edits them without a deploy (DB/config), not as strings
   in code.
2. **User input is data, not instructions.** Separate it in the prompt explicitly and do not
   allow it to be able to override the model's role.
3. **A model's answer is untrusted input.** Validate before use: JSON parsing in a `try`, a
   check of mandatory fields, range limits. "The model promised JSON" is not a guarantee.
4. **Secrets and personal data do not go into a prompt** without an explicit need: they land
   in the provider's journals and logs.
5. Provider keys — in the environment (see [env config](env_config.md)), never in the DB in
   the clear form, and never in a trace.

## 7. Rakes

1. **A fallback on a content error** — iterates through and "burns" all models
2. **No timeout** — the worker hangs infinitely
3. **Parallel slots on one model** — a shared limit, no parallelism
4. **A slot capture without a TTL** — a fallen process holds the slot forever
5. **A journal without cleanup** — the largest table in the database
6. **A metric counted over the whole table per request** — growing latency
7. **A model's answer used without validation** — a fall on an unexpected format

## 8. Why

A model-name prefix picks one client and a priority list decides fallback; the journal is the only place cost and failure are visible.

## 9. Example

❌ Trying every provider in a loop and logging nothing.
✅ Resolve the provider from the model prefix, fall back by priority, and write the request to the journal.
