# Human decisions — questions only a person can answer

> A store of questions an agent cannot settle alone, and the command that asks them.

Search: human decisions, human_decisions, ask the person a question, cct human_.human_decision, human decisions API

## 1. Purpose

A question is one line (`what`, up to 200), why a person is needed (`why`, up to 500),
the recommended answer (`recommendation`, up to 500), optional `details` (up to 2000),
an optional `project`, and the `source` — the token owner that asked. Its `status` is
`open` or `answered`; an answer is `yes`, `no` or free text, with `answered_t` stamped
on it. The same open `what` of the same project is not added twice: the existing id
comes back. The dashboard's Human decisions tab of Overview reads these questions and
answers through the same API.

## 2. Commands

```bash
cct human_.human_decision --add "Deploy to production?" --why "Only a person owns the release" \
  --recommendation "Wait for the green check first" --project demo
cct human_.human_decision --list [--open|--answered] [--json]
cct human_.human_decision --answer ID yes|no|"text"
```

The Python way calls the same functions:

```python
from clacoto.human_.human_decision import human_decision_add, human_decision_answer
human_decision_add('Deploy to production?', 'Only a person owns the release',
                   'Wait for the green check first', project='demo')
human_decision_answer('ID', 'yes')
```

## 3. How it works

`clacoto.human_.human_store` is the one reader and writer of
`~/.local/state/clacoto/human_decisions.json` (0600, folder 0700, side lock, atomic
write, bounded at 500 questions — oldest answered ones go first), the way the job store
keeps `jobs.json`. `human_store_add`, `human_store_list` and `human_store_answer` are
the store's doors; `human_store_collect` answers the stats model's `meta.human_decisions`:
every open question plus answered ones of the last 90 days.

The API sits beside the jobs' routes, Bearer as they have, right `human`:
`POST /api/human-decisions` adds a question (`why` and `recommendation` required and
not blank; 201 for a new one, 200 with the existing id for a duplicate),
`GET /api/human-decisions` lists newest first (`?status=open|answered` filters) and
`POST /api/human-decisions/{id}/answer` answers `yes`, `no` or free text (404 for an
unknown id, 409 when already answered). The token's name becomes `source`.

## 4. Known problems

A question with no `why` or no `recommendation` is refused and names the field; a blank
answer is refused the same way. Answering an already answered question keeps the first
answer and answers 409. Questions older than 90 days answered leave the stats model
but stay in the store until the bound drops them.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          2deadeb4
human_decision 645c2a06  unverified
human_store   2451ced3  unverified
-->
