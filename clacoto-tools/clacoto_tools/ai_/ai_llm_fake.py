"""Substitute LLM service: answers what the test ordered in advance.

Search: fake llm service answering preset replies, llm substitute for tests, mock model without live requests
Documentation: ai_llm

⚠ Lies **next to `ai_think`, not in `ai/provider/`**: a provider is a strategy
for assembling a model for our code, while here is the reverse side — the service our
code addresses. In `provider/` they look for what to talk to the model with, not the model itself.

Launch:

    python -m ai.ai_llm_fake --port 8099

The address is put into `LLM_FAKE_API_URL`, and the model `fake/...` comes here instead of the live one.

## ⚠⚠ Answers are set by the test, not the service

The first version tried to **guess** the answer from the prompt: parsed the request "return
JSON with such keys", substituted blanks by names and types. This is a dead end, and it
showed at once: the facts sub-run expected `0`, the chat branch — text, the judge — its own
envelope, and every new workflow step required editing the service. A substitute that
guesses always lags behind what it is asked.

Now the scenario comes **from the test** — per answer for each step that calls
the model (`llm_to_json`, `return_response_llm`). Other steps do not address here
at all: tools, transitions and substitution work for real, and there is nothing to substitute
them with — they are the subject of the check themselves.

    POST /fixtures  {"rules": [{"when": "prompt fragment", "answer": {...}}],
                     "default": {...}}

On each request the service takes the **first rule** whose sign occurred in the
prompt, and gives its answer. None matched — `default`.

## ⚠⚠ `once` — a rule for one time

    {"when": "\"invite_ok\"", "answer": {"invite_ok": "no"}, "once": true}

Having fired, such a rule is removed, and the same question a second time goes to the rule
below. This sets the scenario "first differently, then as usual": the judge rejects
the draft once, and on the repeat lets it through.

⚠ Without `once` such a scenario cannot be expressed: the sign is a prompt fragment, and two
passes of one step have **the same** prompt. A step whose refusal leads the flow back,
with an eternal "no", runs the circle to the engine's step limit — the run breaks, and
one attempt stays checked instead of the fork.

⚠ The sign is a fragment of the **prompt**, not the step name: the step name is absent from the request entirely,
the engine does not send it. But the step prompt is unique, and a fragment of it is enough
to name the step.

## ⚠ Call log

`GET /calls` gives how many times and with which prompts it was called. By it the test
checks that the step asked the model at all — and sees the real prompt if
the rule did not match.

## ⚠⚠ Each run has its own scenario — by a header

The scenario is stored **not one per service**, but by the key from the header
`X-Fake-Session`. The test puts rules with a key, the engine comes for the answer with the
same key, and the service joins them:

    POST /fixtures          X-Fake-Session: 9f1c…   ← rules of this run
    POST /chat/completions   X-Fake-Session: 9f1c…   ← answer by the same

The key is `session_uuid` — the very one the test puts into `/chat/ask`, and the engine
carries to the model itself, including sub-runs. No need to start an own one: it is already
unique and already goes through.

⚠⚠ **This is what it is for.** While the scenario was one, two pytest runs at once overwrote
each other's rules: the second went green on the first's answers or red unclearly. With
a key they can be run as many as you like — even by hundreds, even in `xdist`.

⚠ No header — the common cell works (empty key). That is how aliveness checks
and manual `curl` go: breaking them for the sake of separation is pointless.

## ⚠ No dependencies

Standard `http.server`: the service is raised next to the tests and in CI, and pulling
a framework for it would mean fixing its installation where everything already works.
"""
import argparse
import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# What we answer when the test set neither rules nor a default.
#
# ⚠ An empty string, not invented text: no scenario — means the test asserts nothing
# about these answers, and slipping it plausible words is pointless.
FAKE_TEXT = ''

# How many last calls we remember — per run. ⚠ Not "all": the service lives
# between runs, and an unlimited list would grow all week.
FAKE_CALLS_MAX = 200

# The header by which the run names itself. ⚠ A name with its own prefix: in the request
# OpenAI client headers live nearby, and `X-Session` among them would not say whose it is.
FAKE_SESSION_HEADER = 'X-Fake-Session'

# How many runs we remember at once. ⚠⚠ A limit is mandatory: the key is `session_uuid`,
# new per call, and without eviction the service would accumulate tens of
# thousands of cells in a week. The oldest by last access is evicted.
FAKE_SESSIONS_MAX = 256


class FakeState:
    """Scenarios and call logs — a cell per run, under a lock.

    ⚠ A lock is mandatory: `ThreadingHTTPServer` serves requests in different
    threads, and the workflow engine sends them in a row, and from sub-runs too.

    ## ⚠⚠ A cell per run, not one per service

    The key is the value of the `X-Fake-Session` header, that is, the run's `session_uuid`.
    While the scenario was one, two pytest runs at once overwrote each other's rules; now
    they can be run as many as you like.

    ⚠ No key — the common cell works (empty string). That is how aliveness checks
    and manual `curl` go.
    """

    def __init__(self):
        self.lock = threading.Lock()
        # run key → {'rules', 'default', 'calls', 'at'}
        self.cells: dict = {}

    def fixtures_set(self, key: str, rules: list, default=None,
                     forget: bool = True) -> None:
        """Replace this run's scenario entirely.

        Args:
            key: whose scenario — the key from the header.
            rules: "prompt sign → answer" rules.
            default: what to answer when none matched.
            forget: whether to forget the previous calls.

        ⚠⚠ **Removing the scenario does not clean the log**, and this is no trifle: a rule
        that stopped matching is examined **after** the test — while the fixture removes
        the scenario on exit. Clean it the log too, and the diagnostics would disappear
        exactly at the moment they are come for.
        """
        with self.lock:
            cell = self._cell(key)
            cell['rules'] = list(rules or [])
            cell['default'] = default

            if forget:
                cell['calls'] = []

    def answer_for(self, key: str, prompt: str) -> str:
        """Answer by the first matched rule of this run; otherwise the default.

        ⚠⚠ A rule with `once` fires **one time** and is removed: the same question
        a second time goes to the rule below. This sets the scenario "first differently,
        then as usual".

        Without it such a scenario cannot be expressed at all. Rules are matched against
        a **prompt fragment**, and two passes of one step have the same prompt —
        so the answer is the same too. A step whose refusal leads the flow back (judge,
        validator, language check), with an eternal "no", runs the circle to the engine's
        step limit: the run breaks, and exactly one attempt was checked.
        """
        with self.lock:
            cell = self._cell(key)
            cell['calls'].append({'prompt': str(prompt)[:4000], 'at': time.time()})
            del cell['calls'][:-FAKE_CALLS_MAX]

            for index, rule in enumerate(cell['rules']):
                mark = str((rule or {}).get('when') or '')

                if mark and mark in prompt:
                    # ⚠ Remove **before** the answer: having returned, we are already
                    # out from under the lock, and there would be no one to remove.
                    if (rule or {}).get('once'):
                        del cell['rules'][index]

                    return _as_text((rule or {}).get('answer'))

            return (_as_text(cell['default']) if cell['default'] is not None
                    else FAKE_TEXT)

    def calls_get(self, key: str) -> list:
        with self.lock:
            return list(self._cell(key)['calls'])

    def _cell(self, key: str) -> dict:
        """The run's cell; absent — start one and evict the oldest.

        ⚠ Called **under the lock** — takes no own one.

        ⚠⚠ Eviction by last access, not by creation: a long run
        lives minutes and in that time manages to let a hundred foreign keys
        pass by. Count by creation, and its own cell would disappear
        in the middle, and the rules would stop matching without a single error.
        """
        key = str(key or '')
        cell = self.cells.get(key)

        if cell is None:
            # ⚠ The timestamp is set **at once**: the eviction below compares
            # cells by it, and one started without a mark would drop the comparison.
            cell = {'rules': [], 'default': None, 'calls': [], 'at': time.time()}
            self.cells[key] = cell

            # ⚠ The common cell is excluded from the selection, not interrupting it: were it
            # the oldest, eviction would stop on it — and the limit
            # would stop working entirely. It has no owner, no one to start it
            # anew.
            while len(self.cells) > FAKE_SESSIONS_MAX:
                older = [k for k in self.cells if k != '' and k != key]

                if not older:
                    break

                del self.cells[min(older, key=lambda k: self.cells[k]['at'])]

        cell['at'] = time.time()

        return cell


STATE = FakeState()


def _as_text(answer) -> str:
    """The answer in the form the engine will see it.

    ⚠ A dict and a list are given **as a JSON string**: the `llm_to_json` step asks the model
    for JSON as text and parses it itself. The test meanwhile writes an ordinary dict — so
    the scenario reads, not assembled from quotes.
    """
    if answer is None:
        return FAKE_TEXT

    if isinstance(answer, str):
        return answer

    return json.dumps(answer, ensure_ascii=False)


class _Handler(BaseHTTPRequestHandler):
    """Service endpoints: model answer, scenario upload, call log."""

    # ⚠ Silence in the console: the service is raised next to the tests, and a line per
    # request would overshadow their output.
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        path = self.path.rstrip('/')

        if path.endswith('/calls'):
            self._send({'calls': STATE.calls_get(self._key())})

            return

        # ⚠ `/models` is asked by aliveness checks — we answer so the substitute
        # looks like an ordinary service there too.
        if path.endswith('/models'):
            self._send({'object': 'list', 'data': [{'id': 'fake', 'object': 'model'}]})

            return

        self._send({'status': 'ok'})

    def do_DELETE(self):
        # ⚠ Keep the log: it is come for already after the test.
        STATE.fixtures_set(self._key(), [], None, forget=False)
        self._send({'status': 'ok'})

    def do_POST(self):
        payload = self._payload()

        if self.path.rstrip('/').endswith('/fixtures'):
            STATE.fixtures_set(self._key(), payload.get('rules') or [],
                               payload.get('default'))
            self._send({'status': 'ok', 'rules': len(payload.get('rules') or []),
                        # ⚠ Return the key: by it the test sees that the service
                        # **received** it. Lose the header on the way, and the rules
                        # would land in the common cell while the engine looked in its own — and
                        # that would be a quiet trouble, not a red.
                        'session': self._key()})

            return

        self._completion(payload)

    def _completion(self, payload: dict) -> None:
        """Model answer to a `/chat/completions` request."""
        messages = payload.get('messages') or []
        prompt = '\n'.join(str((one or {}).get('content') or '') for one in messages)
        content = STATE.answer_for(self._key(), prompt)

        self._send({
            'id': f'chatcmpl-{uuid.uuid4().hex[:24]}',
            'object': 'chat.completion',
            'created': int(time.time()),
            'model': str(payload.get('model') or 'fake'),
            'choices': [{
                'index': 0,
                'message': {'role': 'assistant', 'content': content},
                'finish_reason': 'stop',
            }],
            # ⚠ The usage is needed: the caller writes it into the log and the trace, and `None`
            # there would read as "the step did not go to the model".
            'usage': {'prompt_tokens': 1, 'completion_tokens': 1, 'total_tokens': 2},
        })

    def _key(self) -> str:
        """Whose run this is. Empty — the common cell.

        ⚠ HTTP headers do not distinguish case, and `self.headers` accounts for this: the client
        has the right to send `x-fake-session`, and it is found by the same access.
        """
        return str(self.headers.get(FAKE_SESSION_HEADER) or '').strip()

    def _payload(self) -> dict:
        size = int(self.headers.get('Content-Length') or 0)

        try:
            return json.loads(self.rfile.read(size) or b'{}')
        except ValueError:
            return {}

    def _send(self, body: dict) -> None:
        raw = json.dumps(body, ensure_ascii=False).encode('utf-8')

        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Substitute OpenAI-compatible service: answers by the test scenario.')
    parser.add_argument('--host', default='0.0.0.0')
    parser.add_argument('--port', type=int, default=8099)
    args = parser.parse_args()

    print(f'substitute LLM listening on {args.host}:{args.port}', flush=True)
    ThreadingHTTPServer((args.host, args.port), _Handler).serve_forever()
