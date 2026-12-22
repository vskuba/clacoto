# clacoto-tools documentation

`clacoto-tools` is the universal tools library of the Clacoto project. It is a plain Python
distribution with its own regular import package, `clacoto_tools/`: no core imports, no shared
PEP 420 namespace, no plugin packaging. Its 84 topic packages are used by the Clacoto core and by
projects that pin this distribution.

## Package index

Every package below is one directory under `clacoto_tools/`; tests live next to the code as
`*_test.py`.

### Core, configuration and runtime (14)

| package | purpose |
| --- | --- |
| [`async_`](../clacoto_tools/async_/) | asyncio helpers: gathering, timeouts, running awaitables from sync code |
| [`cli_`](../clacoto_tools/cli_/) | CLI argument parsing and small command-line conveniences |
| [`config_`](../clacoto_tools/config_/) | environment registry, layered `.env` files, project root and machine settings |
| [`datetime_`](../clacoto_tools/datetime_/) | date and time parsing, formatting and timezone helpers |
| [`event_`](../clacoto_tools/event_/) | lightweight event emitters and subscriptions |
| [`function_`](../clacoto_tools/function_/) | lazy imports and pacing helpers for functions |
| [`json_`](../clacoto_tools/json_/) | JSON reading, writing and output formatting helpers |
| [`logging_`](../clacoto_tools/logging_/) | logging setup and secret-redacting log helpers |
| [`proc_`](../clacoto_tools/proc_/) | process listing, memory and top-style inspection |
| [`round_`](../clacoto_tools/round_/) | round/day/slot bookkeeping and memory of ongoing rounds |
| [`setting_`](../clacoto_tools/setting_/) | stateful settings with change observation |
| [`state_`](../clacoto_tools/state_/) | JSON state files and change watches |
| [`thread_`](../clacoto_tools/thread_/) | thread helpers and one-shot background workers |
| [`worker_`](../clacoto_tools/worker_/) | worker shift scheduling and queue handoff |

### Files, text and documents (9)

| package | purpose |
| --- | --- |
| [`data_`](../clacoto_tools/data_/) | data masking helpers |
| [`dictionary_`](../clacoto_tools/dictionary_/) | Russian spell-check dictionary access |
| [`docx_`](../clacoto_tools/docx_/) | Word documents: pages, paragraphs, tables and table of contents |
| [`file_`](../clacoto_tools/file_/) | file checks, kinds, snapshots, safe replacement and atomic writes |
| [`i18n_`](../clacoto_tools/i18n_/) | transliteration and locale text helpers |
| [`page_`](../clacoto_tools/page_/) | page contracts, slicing and wire formatting |
| [`pdf_`](../clacoto_tools/pdf_/) | PDF reading, reports, sheets, spans and object streams |
| [`text_`](../clacoto_tools/text_/) | charset, Cyrillic, emoji, grammar, humanizing and short-text helpers |
| [`translate_`](../clacoto_tools/translate_/) | translation engines, false friends, fixes and review |

### Web, browser and networking (10)

| package | purpose |
| --- | --- |
| [`browser`](../clacoto_tools/browser/) | browser automation: pages, APIs, captures, cookies and payment flows |
| [`cloudflare_`](../clacoto_tools/cloudflare_/) | Cloudflare API helpers |
| [`http_`](../clacoto_tools/http_/) | HTTP guard, GraphQL, heartbeat and client helpers |
| [`mcp_`](../clacoto_tools/mcp_/) | MCP server and client helpers |
| [`net_`](../clacoto_tools/net_/) | ports, private addresses, DNS PTR, desktop serving and WireGuard |
| [`socketio_`](../clacoto_tools/socketio_/) | Socket.IO v2 protocol helpers |
| [`uvicorn_`](../clacoto_tools/uvicorn_/) | uvicorn app bases, dev mirrors, panels and validation |
| [`web_`](../clacoto_tools/web_/) | web tools: decks, driving, forms, galleries, grabbing and screenshots |
| [`x402_`](../clacoto_tools/x402_/) | x402 payment serving helpers |
| [`useragent_`](../clacoto_tools/useragent_/) | user-agent parsing and generation |

### AI, vision and media (7)

| package | purpose |
| --- | --- |
| [`adb_`](../clacoto_tools/adb_/) | Android device bridge devices, apps, taps, files and screenshots |
| [`ai_`](../clacoto_tools/ai_/) | local/remote LLM access, rerank, fake models, memory and vision helpers |
| [`comfyui_`](../clacoto_tools/comfyui_/) | ComfyUI graphs, models, collections and generation |
| [`image_`](../clacoto_tools/image_/) | image bands, frames, fonts, arrows, film and pixel measurements |
| [`media_`](../clacoto_tools/media_/) | shared media composers for HTTP, images and web output |
| [`microphone_`](../clacoto_tools/microphone_/) | microphone capture helpers |
| [`video`](../clacoto_tools/video/) | video probing and frame helpers |

### Data stores and queues (10)

| package | purpose |
| --- | --- |
| [`cronicle_`](../clacoto_tools/cronicle_/) | Cronicle scheduling API, logs and shifts |
| [`journal_`](../clacoto_tools/journal_/) | journal catch, keys and sinks |
| [`mysql_`](../clacoto_tools/mysql_/) | MySQL queries, migrations, backups, exports, snapshots and hosts |
| [`opensearch_`](../clacoto_tools/opensearch_/) | OpenSearch queries, aggregations, logwatch and timeline |
| [`qdrant`](../clacoto_tools/qdrant/) | Qdrant collection and vector helpers |
| [`queue_`](../clacoto_tools/queue_/) | persistent queue helpers |
| [`rabbitmq_`](../clacoto_tools/rabbitmq_/) | RabbitMQ fleets, peeks, purges, resends and stats |
| [`redis_`](../clacoto_tools/redis_/) | Redis access and queues |
| [`sql_`](../clacoto_tools/sql_/) | SQL alignment, building and splitting |
| [`sqlite3_`](../clacoto_tools/sqlite3_/) | SQLite databases, blobs and helpers |

### Communication, social and geo (11)

| package | purpose |
| --- | --- |
| [`email_`](../clacoto_tools/email_/) | email address construction and validation |
| [`geo_`](../clacoto_tools/geo_/) | OSM address lookup, dumps and address styling |
| [`google_drive_`](../clacoto_tools/google_drive_/) | Google Drive files, bytes and tree walking |
| [`insta_`](../clacoto_tools/insta_/) | Instagram helpers |
| [`mail_`](../clacoto_tools/mail_/) | mailbox access and waiting for mail |
| [`person`](../clacoto_tools/person/) | Ukrainian person names and postcodes |
| [`phone_`](../clacoto_tools/phone_/) | phone country resolution |
| [`slack_`](../clacoto_tools/slack_/) | Slack messages, alerts and rendering |
| [`telegram_`](../clacoto_tools/telegram_/) | Telegram dialogs, sessions, members, asks and stars |
| [`tiktok`](../clacoto_tools/tiktok/) | TikTok helpers |
| [`whatsapp`](../clacoto_tools/whatsapp/) | WhatsApp inbox, listener, reports and the Node bridge |

### DevOps, cloud, security and OS (21)

| package | purpose |
| --- | --- |
| [`apk_`](../clacoto_tools/apk_/) | Android APK inspection helpers |
| [`auth_`](../clacoto_tools/auth_/) | authentication and password primitive helpers |
| [`circleci_`](../clacoto_tools/circleci_/) | CircleCI API, blame, board, releases and watches |
| [`confluence_`](../clacoto_tools/confluence_/) | Confluence page API helpers |
| [`crypto_`](../clacoto_tools/crypto_/) | Ed25519 and proof-of-work helpers |
| [`docker_`](../clacoto_tools/docker_/) | Docker Compose operations and container helpers |
| [`evm_`](../clacoto_tools/evm_/) | EVM keys, EIP-3009 and typed data |
| [`git_`](../clacoto_tools/git_/) | Git commands, commits, diffs, conflicts, picks and refs |
| [`github_`](../clacoto_tools/github_/) | GitHub Pages helpers |
| [`gnome`](../clacoto_tools/gnome/) | GNOME window helpers |
| [`gpu`](../clacoto_tools/gpu/) | GPU VRAM inspection |
| [`jetbrains`](../clacoto_tools/jetbrains/) | JetBrains tab helpers |
| [`jira_`](../clacoto_tools/jira_/) | Jira API helpers |
| [`osint_`](../clacoto_tools/osint_/) | OSINT archives, CT, flavors, keys, shops, twins and wikis |
| [`php_`](../clacoto_tools/php_/) | PHP worktree helpers |
| [`sentry_`](../clacoto_tools/sentry_/) | Sentry API helpers |
| [`ssh_`](../clacoto_tools/ssh_/) | SSH fleets, puts and X forwarding |
| [`symfony`](../clacoto_tools/symfony/) | Symfony helpers |
| [`systemd_`](../clacoto_tools/systemd_/) | systemd journal, services, status and units |
| [`tmux`](../clacoto_tools/tmux/) | tmux session helpers |
| [`x11`](../clacoto_tools/x11/) | X11 display and window helpers |

### Testing and diagnostics (2)

| package | purpose |
| --- | --- |
| [`js_`](../clacoto_tools/js_/) | JavaScript checks, masking, spec IDs, static analysis and test-skip rules |
| [`tests_`](../clacoto_tools/tests_/) | pytest session isolation, guards, budgets, order analysis and seam helpers |

## Install

```bash
pip install clacoto-tools                  # runtime floor
pip install "clacoto-tools[tools]"         # agent tool stack, databases, HTTP, documents, tests
pip install "clacoto-tools[doc]"           # PDF and font documents
pip install "clacoto-tools[vision]"        # heavy vision stack
pip install "clacoto-tools[rerank]"        # optional search refiners
pip install "clacoto-tools @ git+https://github.com/vskuba/clacoto@<sha>#subdirectory=clacoto-tools"
pip install -e ".[tools]"                  # editable development checkout
```

Landing, versions and releases: [`deploy_integrate.md`](../../docs/deploy_integrate.md) of the core.

The runtime floor is `Pillow`, `numpy`, `cryptography` and `pycryptodome`; every extra's
dependencies are listed inline in `pyproject.toml`. There is no `setup.py`, no
`requirements*.txt` and no import-path shim: a checkout and an installed wheel both expose the
regular `clacoto_tools` package.

## Collections

Clacoto discovers tool collections only through the `clacoto.collections` entry-point group;
`clacoto-tools` is the first collection, registered as `clacoto-tools = "clacoto_tools"`. To add
your own collection with the same layout, follow [Your own collection](your_collection.md).

## Tools face

The core may only rely on the frozen interface in [`clacoto_tools/api.py`](../clacoto_tools/api.py):

* `CLACOTO_TOOLS_API_MAJOR` — the interface major version;
* `CLACOTO_TOOLS_API_NAMES` — sorted unique `module:entry` addresses the core may import;
* `CLACOTO_TOOLS_API_MODULES` — sorted unique modules that make up the face.

The face grows only inside one major version: new names may be added while the tuples stay
sorted and unique; existing names and modules are never removed or renamed without a major bump. The test
`clacoto_tools/tests_/tests_face_test.py` checks the face against its baseline, and
`clacoto_tools/path.py` keeps the root helpers (`clacoto_path_bootstrap`,
`clacoto_path_root`, layer and module-address helpers) under the same public names.

## Versioning and compatibility with the core

`clacoto-tools` follows semantic versioning for its public face:

* **patch** — fixes that keep the face and behaviour;
* **minor** — new tools, new face entries, new optional extras;
* **major** — a breaking face change or a change to the import package name.

The core pins the tools distribution, currently `clacoto-tools>=1.0,<2`, and talks to it only
through `clacoto_tools.api`. The tools package has no dependency on the core and never imports
`clacoto`; the core, in turn, keeps its own `clacoto` package for its own modules. Version 1.x of
the tools is the compatibility line for core releases whose tools-API major is 1.

## Migration from `clacoto.<pkg>`

The former shared `clacoto` namespace (PEP 420) is dropped. Update imports, strings and command
examples from `clacoto.<pkg>` to `clacoto_tools.<pkg>`:

| before | after |
| --- | --- |
| `from clacoto.config_ import config_env` | `from clacoto_tools.config_ import config_env` |
| `import clacoto.web_.web_shot` | `import clacoto_tools.web_.web_shot` |
| `import clacoto_path` | `import clacoto_tools.path` |
| `import clacoto_tools_api` | `import clacoto_tools.api` |
| `clacoto.tests_.tests_isolation` | `clacoto_tools.tests_.tests_isolation` |
| `python -m clacoto.web_.web_shot` | `python -m clacoto_tools.web_.web_shot` |

The `clacoto` package remains the core's package only. After migration the checkout works with a
plain `pip install -e ".[tools]"` and `pytest` from the repository root; no `sitecustomize.py`,
root `conftest.py` or `PYTHONPATH` hook is needed.
