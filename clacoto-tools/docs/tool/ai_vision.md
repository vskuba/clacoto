# Vision LLM — local models that read images

> In the local network there stand machines with a multimodal model: they are free and parse
> screenshots, photos and diagrams over an OpenAI-compatible API. An image is passed **only**
> as a `data:`-URI inside an `image_url`; a file path and a link do not work. Not having attached
> a picture, do not expect an answer "there is no picture" — the model will describe an invented one.

The textual local model and the rules of delegating to it are described in the global rules
(the `local` command). Here — what concerns vision only. About routing paid
providers — `docs/rule/llm.md`.

## 1. What kind of service it is

The server is a `llama.cpp` with an OpenAI-compatible layer: the `/v1/chat/completions` path, a body like
OpenAI's, an authorization `Authorization: Bearer <key>`. It lives on several machines in
the local network, on each — the same multimodal model.

| Property | Value | How to check |
|----------|----------|---------------|
| Modalities | an image and video; **no sound** | `GET /props` → `modalities` |
| Context | 131072 tokens | `GET /props` → `n_ctx` |
| The model's name in a query | any, the server ignores it | the server serves the single loaded one |
| Authorization | mandatory: without a key and with a wrong one — `401` | `curl -o /dev/null -w '%{http_code}'` |

There are several machines, and this is not a cluster with a balancer: **the client itself chooses the address and itself
switches to a spare.** The `llama.cpp` builds on them differ, the speed differs by
times — on the same picture the measurements gave 22 s and 9 s.

## 2. The addresses and the key

The addresses and the key live in the project's machine file (`.clacoto/.env`, rights `600`),
not in the code and not in the documentation:

| Variable | Meaning |
|------------|-------|
| `LLM_VISION_API_URL` | the main vision address, including the `/v1` suffix |
| `LLM_VISION_API_URL_FALLBACK` | a spare machine in case of the main one being switched off |
| `LLM_API_KEY` | a key, common with the textual model |

The reason is exactly the same as why this rule is in `docs/rule/docs_pattern.md` §4: the address of an internal
machine in a common repository is both a leak of topology and a dead line for everyone who is not in
this network.

**A local address and a public one are different entry points.** From the local network a public address of
the same machine is often unavailable at all (a router does not turn traffic onto itself), and a
local one does not work from outside. Which is why there are two variables, not one "correct" one: a client
tries in order and moves to the next on a connection error.

## 3. The query's contract

An image leaves into a user message's `content` as a list of parts: the task's text and a picture. The
bytes are encoded in base64 and embedded as a `data:`-URI.

```python
import base64, json, os, urllib.request

def vision_ask(image_path: str, prompt: str, max_tokens: int = 1000) -> str:
    """Ask a local model about an image. Returns the answer's text."""
    mime = "image/jpeg" if image_path.lower().endswith((".jpg", ".jpeg")) else "image/png"
    data = base64.b64encode(open(image_path, "rb").read()).decode()
    body = {
        "model": "vision",  # the server ignores it: one model is loaded
        "max_tokens": max_tokens,
        "temperature": 0.2,
        # The thinking is switched off for the same reason as with the textual model:
        # with it the budget goes into reasoning, and the `content` arrives empty.
        "chat_template_kwargs": {"enable_thinking": False},
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}},
        ]}],
    }
    request = urllib.request.Request(
        f"{os.environ['LLM_VISION_API_URL']}/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {os.environ['LLM_API_KEY']}",
                 "Content-Type": "application/json"},
    )
    answer = json.load(urllib.request.urlopen(request, timeout=240))
    return answer["choices"][0]["message"]["content"]
```

### Only a data-URI

❌ `{"url": "file:///home/user/shot.png"}` → `400`, `file:// URLs are not allowed`
❌ `{"url": "http://host/shot.png"}` → `500`, the server does not go after pictures itself
✅ `{"url": "data:image/png;base64,iVBORw0KG..."}`

The server has no access to your file system and does not act as an HTTP client. The file is always read and
encoded by the calling side.

### Several images

Into one message several `image_url` parts are put — the model sees them all and tells them
apart by order ("on the first… on the second…"). The price adds up from the price of each.

## 4. The price and the speed

The tokens are counted by the `usage` field in the answer. Measurements on one machine (the same model):

| Input | `prompt_tokens` | The picture's price |
|------|-----------------|---------------|
| only the task's text | 27 | — |
| 320×180 | 1104 | ~1077 |
| 640×360 | 1105 | ~1078 |
| 1920×1080 | 2069 | ~2042 |

What follows from this:

1. **A picture costs at least ~1000 tokens**, even a tiny one. Small icons are cheaper
   to describe in words than to send.
2. **The file's format does not affect the price.** A PNG and a JPEG of one picture gave exactly 2069 tokens,
   although a JPEG is three times heavier in bytes. The price is defined by the size in pixels, not by the weight —
   compressing before sending is pointless, **reducing the resolution is meaningful**.
3. A context of 131072 tokens is on the order of half a hundred large screenshots, but the answer's
   time grows together with them.

## 5. What the model does well and where it lies

Well: a description of a scene, the composition of elements, colors, mutual placement, reading large
text, parsing an interface on a screenshot.

Unreliable:

- **Similar glyphs.** In a measurement the line `11px:` was read as `1lpx:` — a one and a lowercase
  `l` are confused. Codes, hashes, version numbers from a picture are **obligatorily reconciled with
   a source**, if anything depends on them.
- **An exact geometry.** Wordings like "at about the same level", "of the same size"
  a model gives out confidently and is wrong: in one of the measurements figures equal in height were described
  as shifted.
- **Counting same-type objects** — a classic weakness of multimodal models.

## 6. When to use this

The sign is the same as with the textual local model: **the work is voluminous and mechanical, and
the whole context fits into the query**. For vision this is:

- parsing a screenshot of an error or a fallen interface down to text;
- deciphering a diagram, a chart, a photograph of a board into a description;
- a mass sorting of images by a sign;
- a draft caption (alt-text) to a set of pictures;
- matching "what is drawn" with "what was expected" on a mockup.

It does not serve when the decision depends on an accuracy to a symbol (see §5), when the context
of a repository that the model does not see matters, and when a picture contains personal data or
secrets — it leaves to a separate machine, and this is a deliberate transfer.

### 6.1 An answer into columns, not to a human's eye

An `ai_vision_describe` gives out prose. When an answer is put into the database's fields — a description and
a snapshot's tags, a list of what was found, measurements — an object is needed, and the turning is one and
the same: to ask for a JSON, take off the ```json framing and the chatter around, parse,
and on an unclear answer re-ask. This is `ai.vision.ai_vision_json`.

```bash
PYTHONPATH=. python3 -m clacoto_tools.ai_.vision.ai_vision_json snapshot.png 'fields: description, tags'
```

⚠ **The fields are named in the request.** A model does not guess a schema: do not name fields —
it will invent its own, and each time different ones. "Describe the photo" will give now a `caption`, now a `text`,
now a `summary` — there is nothing to fill a column with. Named fields it gives out exactly: on
a check they asked for `description` and `tags`, got exactly those.

⚠ **A list is asked as a field, not as an answer.** The parse (`json_from_string`) understands
only a top-level object: `{"tags": [...]}` — yes, a bare array — no.

⚠ **There is no empty dictionary from there.** "The model could not" and "there is nothing on the snapshot" — different outcomes; a quiet `{}` would lie in the database as a confident "nothing" and
would not be revisited again. A second unclear answer in a row — a refusal.

⚠ **A re-ask is a second call of the model.** On a local machine — seconds, on
a paid service — a double price. If it went in a string, the trouble is in the request, not in the model.

## 7. The check

```bash
set -a; . .clacoto/.env; set +a

# the model is in place and can see
curl -sS -H "Authorization: Bearer $LLM_API_KEY" \
     "${LLM_VISION_API_URL%/v1}/props" | grep -o '"modalities":{[^}]*}'
# we expect: "vision":true

# the key is really checked
curl -sS -o /dev/null -w '%{http_code}\n' "$LLM_VISION_API_URL/models"   # we expect 401
```

A checklist before you believe an answer:

- [ ] the answer has a `usage.prompt_tokens` noticeably over a hundred — the picture **arrived**
- [ ] the `finish_reason` is not `length`, otherwise the answer is cut by the `max_tokens` limit
- [ ] everything copied from a picture character by character is reconciled with a source
- [ ] the main address did not answer → the spare was tried, not a failure declared

## Pitfalls

1. **The picture did not attach, but an answer came** — a model does not say "there is no image", it
   describes an invented one. A query without an `image_url` at all gave a confident description of someone else's
   logo. One can tell it apart only by `prompt_tokens`: without a picture they are tens, with a
   picture — thousands.
2. **A `file://` and a link to a picture** — a `400` and a `500`. A file is read and encoded by a client.
3. **A public address from inside the local network** — a connection is not established, and this
   looks like "the model is switched off". It is checked by pinging a local address.
4. **An empty `content` with tokens spent** — the thinking switched on. It is cured by a
   `chat_template_kwargs: {enable_thinking: false}` or by increasing a `max_tokens`.
5. **Compressing a picture to save** — saves nothing, the price is from the resolution. One must reduce
   by the side, not by the quality.
6. **Belief in numbers from a picture** — a one against an `l`, a zero against an `O`. Reconcile.
7. **One machine is counted "that very server"** — the builds on the machines differ, the speed
   differs by times. A client is obliged to be able to switch.
