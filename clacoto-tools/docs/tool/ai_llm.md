# LLM helpers — a test substitute, a reranker client and short agent memory

> Three unrelated helpers around a model call: a fake service whose answers a test orders in
> advance, a client of a separate reranking service, and a sqlite table of an agent's latest replies.

Search: fake llm service for tests, rerank candidates with a cross encoder, short memory of an agent, preset model answers per test run

## 1. Purpose

`ai_llm_fake` is a local OpenAI-compatible service that answers what the test ordered, so a
workflow can be checked without live requests. `ai_llm_rerank` ranks candidate texts through a
separate llama.cpp reranker. `ai_memory_short` stores and reads the latest replies of one agent
for one user.

## 2. How to run

```bash
python3 -m clacoto_tools.ai_.ai_llm_fake --host 0.0.0.0 --port 8099
curl -s -X POST http://127.0.0.1:8099/fixtures -H 'X-Fake-Session: run-1' \
    -d '{"rules":[{"when":"invite_ok","answer":{"invite_ok":"no"},"once":true}],"default":{}}'
curl -s http://127.0.0.1:8099/calls
```

```python
from clacoto_tools.ai_.ai_llm_rerank import ai_llm_rerank, ai_llm_rerank_async
from clacoto_tools.ai_.ai_memory_short import (
    ai_memory_short_message_add, ai_memory_short_messages)

pairs = ai_llm_rerank('query', ['first', 'second'], top_n=1)
ai_memory_short_message_add(user_id, 'assistant', agent, 'reply text')
history = ai_memory_short_messages(user_id, agent, limit=50)
```

## 3. How it works

- **Fake service.** The address goes into `LLM_FAKE_API_URL`; a model name `fake/...` goes to
  it. `POST /fixtures` sets `rules` and `default` for one run; the first rule whose `when`
  fragment occurs in the prompt wins, and a `once` rule is removed after firing. `GET /calls`
  shows how often and with which prompts it was called. The scenario is keyed by the
  `X-Fake-Session` header (the run's `session_uuid`), so parallel runs do not overwrite each
  other; without the header there is one shared cell. Standard `http.server`, no dependencies.
- **Reranker.** `LLM_RERANK_API_URL` points up to `/v1` (the code appends `/rerank`),
  `LLM_RERANK_API_KEY` is optional, `LLM_RERANK_TIMEOUT` defaults to 3 s. The client never
  throws: disabled, down or failed calls return `None`, and the caller keeps the original order.
  A transport failure writes a down marker under `~/.cache/ai_llm_rerank/` for 300 s.
- **Short memory.** A process-wide sqlite connection opens at import under
  `data_dir`/`sqlite3_dir`; writing and reading create the `messages` table themselves. `add`
  appends one reply, `messages` returns only `content`, oldest to newest, limited to the last
  `limit` rows. The legacy `sqllite3_llm_short_memory_*` aliases still answer.

## 4. Known problems

1. **The fake service guesses nothing.** Answers come from the test's fixtures, not from the
   prompt's shape; a new step needs a new rule or a default.
2. **`once` exists because two passes of one step have the same prompt.** Without it a refusal
   that loops would run to the engine's step limit.
3. **The sign is a prompt fragment, not the step name**; the engine does not send the step name.
4. **The reranker lives only in the LAN.** Its down marker skips calls for 300 s; an empty
   `LLM_RERANK_API_URL` disables it silently.
5. **Short memory does not evict old rows.** The table grows; only the read applies `limit`.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          010f303b
ai_llm_fake   5be3cdaf  unverified
ai_llm_rerank ce398bde  unverified
ai_memory_short 778914cf  unverified
-->
