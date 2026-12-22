# clacoto-tools documentation

`clacoto-tools` is the universal tools library of the Clacoto project. It is a plain Python
distribution with its own regular import package, `clacoto_tools/`: no core imports, no shared
PEP 420 namespace, no plugin packaging. Its 84 topic packages are used by the Clacoto core and by
projects that pin this distribution.

## Package index

Every package below is one directory under `clacoto_tools/`; tests live next to the code as
`*_test.py`.

### Core, configuration and runtime (14)

| package | purpose | docs |
| --- | --- | --- |
| [`async_`](../clacoto_tools/async_/) | asyncio helpers: gathering, timeouts, running awaitables from sync code | no page |
| [`cli_`](../clacoto_tools/cli_/) | CLI argument parsing and small command-line conveniences | [`cli_argparse.md`](cli_argparse.md) |
| [`config_`](../clacoto_tools/config_/) | environment registry, layered `.env` files, project root and machine settings | [`env_registry.md`](env_registry.md) |
| [`datetime_`](../clacoto_tools/datetime_/) | date and time parsing, formatting and timezone helpers | no page |
| [`event_`](../clacoto_tools/event_/) | lightweight event emitters and subscriptions | no page |
| [`function_`](../clacoto_tools/function_/) | lazy imports and pacing helpers for functions | no page |
| [`json_`](../clacoto_tools/json_/) | JSON reading, writing and output formatting helpers | no page |
| [`logging_`](../clacoto_tools/logging_/) | logging setup and secret-redacting log helpers | no page |
| [`proc_`](../clacoto_tools/proc_/) | process listing, memory and top-style inspection | [`proc_mem.md`](proc_mem.md) |
| [`round_`](../clacoto_tools/round_/) | round/day/slot bookkeeping and memory of ongoing rounds | [`round.md`](round.md) |
| [`setting_`](../clacoto_tools/setting_/) | stateful settings with change observation | [`setting_state.md`](setting_state.md) |
| [`state_`](../clacoto_tools/state_/) | JSON state files and change watches | no page |
| [`thread_`](../clacoto_tools/thread_/) | thread helpers and one-shot background workers | no page |
| [`worker_`](../clacoto_tools/worker_/) | worker shift scheduling and queue handoff | [`worker_shift.md`](worker_shift.md) |

### Files, text and documents (9)

| package | purpose | docs |
| --- | --- | --- |
| [`data_`](../clacoto_tools/data_/) | data masking helpers | [`data_mask.md`](data_mask.md) |
| [`dictionary_`](../clacoto_tools/dictionary_/) | Russian spell-check dictionary access | [`dictionary_spell_check_ru.md`](dictionary_spell_check_ru.md) |
| [`docx_`](../clacoto_tools/docx_/) | Word documents: pages, paragraphs, tables and table of contents | [`docx.md`](docx.md) |
| [`file_`](../clacoto_tools/file_/) | file checks, kinds, snapshots, safe replacement and atomic writes | [`file_check.md`](file_check.md), [`file_snap.md`](file_snap.md), [`file_walk.md`](file_walk.md) |
| [`i18n_`](../clacoto_tools/i18n_/) | transliteration and locale text helpers | no page |
| [`page_`](../clacoto_tools/page_/) | page contracts, slicing and wire formatting | [`page_slice.md`](page_slice.md) |
| [`pdf_`](../clacoto_tools/pdf_/) | PDF reading, reports, sheets, spans and object streams | [`pdf_report.md`](pdf_report.md), [`pdf_tooling.md`](pdf_tooling.md) |
| [`text_`](../clacoto_tools/text_/) | charset, Cyrillic, emoji, grammar, humanizing and short-text helpers | [`text_charset.md`](text_charset.md), [`text_cyrillic.md`](text_cyrillic.md), [`text_emoji.md`](text_emoji.md), [`text_humanize.md`](text_humanize.md), [`translate.md`](translate.md) |
| [`translate_`](../clacoto_tools/translate_/) | translation engines, false friends, fixes and review | [`translate.md`](translate.md) |

### Web, browser and networking (10)

| package | purpose | docs |
| --- | --- | --- |
| [`browser`](../clacoto_tools/browser/) | browser automation: pages, APIs, captures, cookies and payment flows | [`browser_apple_pay.md`](browser_apple_pay.md), [`browser_control.md`](browser_control.md), [`browser_flow.md`](browser_flow.md), [`browser_page.md`](browser_page.md), [`browser_probe.md`](browser_probe.md), [`browser_proxy.md`](browser_proxy.md), [`browser_scenario.md`](browser_scenario.md) |
| [`cloudflare_`](../clacoto_tools/cloudflare_/) | Cloudflare API helpers | [`cloudflare.md`](cloudflare.md) |
| [`http_`](../clacoto_tools/http_/) | HTTP guard, GraphQL, heartbeat and client helpers | [`http_graphql_drift.md`](http_graphql_drift.md), [`http_heartbeat.md`](http_heartbeat.md), [`http_hops.md`](http_hops.md), [`http_proxy.md`](http_proxy.md), [`rest_probe.md`](rest_probe.md) |
| [`mcp_`](../clacoto_tools/mcp_/) | MCP server and client helpers | [`rest_probe.md`](rest_probe.md) |
| [`net_`](../clacoto_tools/net_/) | ports, private addresses, DNS PTR, desktop serving and WireGuard | [`net_port.md`](net_port.md), [`net_ptr.md`](net_ptr.md), [`net_serve.md`](net_serve.md), [`net_sockets.md`](net_sockets.md), [`net_sub.md`](net_sub.md), [`net_who.md`](net_who.md), [`net_wireguard.md`](net_wireguard.md) |
| [`socketio_`](../clacoto_tools/socketio_/) | Socket.IO v2 protocol helpers | [`socketio.md`](socketio.md) |
| [`uvicorn_`](../clacoto_tools/uvicorn_/) | uvicorn app bases, dev mirrors, panels and validation | [`uvicorn_dev.md`](uvicorn_dev.md), [`uvicorn_mirror.md`](uvicorn_mirror.md), [`uvicorn_panel.md`](uvicorn_panel.md), [`uvicorn_sweep.md`](uvicorn_sweep.md) |
| [`web_`](../clacoto_tools/web_/) | web tools: decks, driving, forms, galleries, grabbing and screenshots | [`web_deck.md`](web_deck.md), [`web_gallery.md`](web_gallery.md), [`web_grab.md`](web_grab.md), [`web_links.md`](web_links.md), [`web_peek.md`](web_peek.md), [`web_shot.md`](web_shot.md), [`web_signup_flow.md`](web_signup_flow.md) |
| [`x402_`](../clacoto_tools/x402_/) | x402 payment serving helpers | [`x402_serve.md`](x402_serve.md) |
| [`useragent_`](../clacoto_tools/useragent_/) | user-agent parsing and generation | [`useragent.md`](useragent.md) |

### AI, vision and media (7)

| package | purpose | docs |
| --- | --- | --- |
| [`adb_`](../clacoto_tools/adb_/) | Android device bridge devices, apps, taps, files and screenshots | [`mobile_control.md`](mobile_control.md), [`mobile_device.md`](mobile_device.md), [`mobile_emulator.md`](mobile_emulator.md), [`mobile_hardware.md`](mobile_hardware.md), [`mobile_rec.md`](mobile_rec.md), [`mobile_steps.md`](mobile_steps.md) |
| [`ai_`](../clacoto_tools/ai_/) | local/remote LLM access, rerank, fake models, memory and vision helpers | [`ai_mask.md`](ai_mask.md), [`vision_llm.md`](vision_llm.md) |
| [`comfyui_`](../clacoto_tools/comfyui_/) | ComfyUI graphs, models, collections and generation | [`comfyui_gen.md`](comfyui_gen.md), [`comfyui_trainer.md`](comfyui_trainer.md) |
| [`image_`](../clacoto_tools/image_/) | image bands, frames, fonts, arrows, film and pixel measurements | [`image_band.md`](image_band.md), [`image_body.md`](image_body.md), [`image_film.md`](image_film.md), [`image_fix.md`](image_fix.md), [`image_font_pick.md`](image_font_pick.md), [`image_frames.md`](image_frames.md), [`image_glass.md`](image_glass.md), [`image_grain.md`](image_grain.md), [`image_layout.md`](image_layout.md), [`image_pair.md`](image_pair.md), [`image_scan.md`](image_scan.md), [`image_svg.md`](image_svg.md), [`image_tone.md`](image_tone.md), [`image_tooling.md`](image_tooling.md), [`image_unique.md`](image_unique.md), [`image_uri.md`](image_uri.md) |
| [`media_`](../clacoto_tools/media_/) | shared media composers for HTTP, images and web output | [`http_card.md`](http_card.md), [`image_sbi.md`](image_sbi.md) |
| [`microphone_`](../clacoto_tools/microphone_/) | microphone capture helpers | no page |
| [`video`](../clacoto_tools/video/) | video probing and frame helpers | [`video.md`](video.md) |

### Data stores and queues (10)

| package | purpose | docs |
| --- | --- | --- |
| [`cronicle_`](../clacoto_tools/cronicle_/) | Cronicle scheduling API, logs and shifts | no page |
| [`journal_`](../clacoto_tools/journal_/) | journal catch, keys and sinks | [`journal.md`](journal.md) |
| [`mysql_`](../clacoto_tools/mysql_/) | MySQL queries, migrations, backups, exports, snapshots and hosts | [`db_sync.md`](db_sync.md), [`mysql_remote.md`](mysql_remote.md), [`mysql_repository.md`](mysql_repository.md) |
| [`opensearch_`](../clacoto_tools/opensearch_/) | OpenSearch queries, aggregations, logwatch and timeline | [`opensearch.md`](opensearch.md) |
| [`qdrant`](../clacoto_tools/qdrant/) | Qdrant collection and vector helpers | no page |
| [`queue_`](../clacoto_tools/queue_/) | persistent queue helpers | no page |
| [`rabbitmq_`](../clacoto_tools/rabbitmq_/) | RabbitMQ fleets, peeks, purges, resends and stats | no page |
| [`redis_`](../clacoto_tools/redis_/) | Redis access and queues | no page |
| [`sql_`](../clacoto_tools/sql_/) | SQL alignment, building and splitting | [`db_sync.md`](db_sync.md), [`sql_align.md`](sql_align.md), [`sql_split.md`](sql_split.md) |
| [`sqlite3_`](../clacoto_tools/sqlite3_/) | SQLite databases, blobs and helpers | no page |

### Communication, social and geo (11)

| package | purpose | docs |
| --- | --- | --- |
| [`email_`](../clacoto_tools/email_/) | email address construction and validation | [`email_address.md`](email_address.md) |
| [`geo_`](../clacoto_tools/geo_/) | OSM address lookup, dumps and address styling | [`geo_address_style.md`](geo_address_style.md), [`geo_osm_address.md`](geo_osm_address.md), [`geo_osm_dump.md`](geo_osm_dump.md) |
| [`google_drive_`](../clacoto_tools/google_drive_/) | Google Drive files, bytes and tree walking | [`google_drive.md`](google_drive.md) |
| [`insta_`](../clacoto_tools/insta_/) | Instagram helpers | [`insta.md`](insta.md) |
| [`mail_`](../clacoto_tools/mail_/) | mailbox access and waiting for mail | [`web_signup_flow.md`](web_signup_flow.md) |
| [`person`](../clacoto_tools/person/) | Ukrainian person names and postcodes | [`person_ua.md`](person_ua.md) |
| [`phone_`](../clacoto_tools/phone_/) | phone country resolution | no page |
| [`slack_`](../clacoto_tools/slack_/) | Slack messages, alerts and rendering | no page |
| [`telegram_`](../clacoto_tools/telegram_/) | Telegram dialogs, sessions, members, asks and stars | [`telegram.md`](telegram.md), [`telegram_public.md`](telegram_public.md), [`telegram_stars.md`](telegram_stars.md) |
| [`tiktok`](../clacoto_tools/tiktok/) | TikTok helpers | [`tiktok.md`](tiktok.md) |
| [`whatsapp`](../clacoto_tools/whatsapp/) | WhatsApp inbox, listener, reports and the Node bridge | [`whatsapp.md`](whatsapp.md) |

### DevOps, cloud, security and OS (21)

| package | purpose | docs |
| --- | --- | --- |
| [`apk_`](../clacoto_tools/apk_/) | Android APK inspection helpers | [`apk_inspect.md`](apk_inspect.md) |
| [`auth_`](../clacoto_tools/auth_/) | authentication and password primitive helpers | no page |
| [`circleci_`](../clacoto_tools/circleci_/) | CircleCI API, blame, board, releases and watches | no page |
| [`confluence_`](../clacoto_tools/confluence_/) | Confluence page API helpers | [`atlassian_api.md`](atlassian_api.md) |
| [`crypto_`](../clacoto_tools/crypto_/) | Ed25519 and proof-of-work helpers | [`crypto_primitives.md`](crypto_primitives.md) |
| [`docker_`](../clacoto_tools/docker_/) | Docker Compose operations and container helpers | no page |
| [`evm_`](../clacoto_tools/evm_/) | EVM keys, EIP-3009 and typed data | [`evm_signing.md`](evm_signing.md) |
| [`git_`](../clacoto_tools/git_/) | Git commands, commits, diffs, conflicts, picks and refs | [`git_conflict.md`](git_conflict.md) |
| [`github_`](../clacoto_tools/github_/) | GitHub Pages helpers | [`github_pages.md`](github_pages.md) |
| [`gnome`](../clacoto_tools/gnome/) | GNOME window helpers | no page |
| [`gpu`](../clacoto_tools/gpu/) | GPU VRAM inspection | [`gpu_vram.md`](gpu_vram.md) |
| [`jetbrains`](../clacoto_tools/jetbrains/) | JetBrains tab helpers | no page |
| [`jira_`](../clacoto_tools/jira_/) | Jira API helpers | [`atlassian_api.md`](atlassian_api.md) |
| [`osint_`](../clacoto_tools/osint_/) | OSINT archives, CT, flavors, keys, shops, twins and wikis | [`osint.md`](osint.md) |
| [`php_`](../clacoto_tools/php_/) | PHP worktree helpers | no page |
| [`sentry_`](../clacoto_tools/sentry_/) | Sentry API helpers | no page |
| [`ssh_`](../clacoto_tools/ssh_/) | SSH fleets, puts and X forwarding | [`ssh_fleet.md`](ssh_fleet.md) |
| [`symfony`](../clacoto_tools/symfony/) | Symfony helpers | no page |
| [`systemd_`](../clacoto_tools/systemd_/) | systemd journal, services, status and units | [`systemd_status.md`](systemd_status.md) |
| [`tmux`](../clacoto_tools/tmux/) | tmux session helpers | no page |
| [`x11`](../clacoto_tools/x11/) | X11 display and window helpers | no page |

### Testing and diagnostics (2)

| package | purpose | docs |
| --- | --- | --- |
| [`js_`](../clacoto_tools/js_/) | JavaScript checks, masking, spec IDs, static analysis and test-skip rules | [`js_check.md`](js_check.md), [`js_mask.md`](js_mask.md), [`js_spec_ids.md`](js_spec_ids.md), [`js_test_skip.md`](js_test_skip.md) |
| [`tests_`](../clacoto_tools/tests_/) | pytest session isolation, guards, budgets, order analysis and seam helpers | [`tests_panel.md`](tests_panel.md), [`tests_sandbox.md`](tests_sandbox.md) |

## Contents

<!-- generated:docs-toc -->
| File | Contents |
|------|----------|
| `ai_mask.md` | ai_mask — which part of the frame is ours and which must stay as-is |
| `apk_inspect.md` | APK on the machine: what is inside, without touching the phone |
| `atlassian_api.md` | Atlassian Cloud — Jira and Confluence from the terminal |
| `browser_apple_pay.md` | Apple Pay emulation — `clacoto_tools/browser/browser_apple_pay.py` |
| `browser_control.md` | Browser Control — a browser as a separate long-lived service |
| `browser_flow.md` | Browser flow — a one-off run with redirect and network recording |
| `browser_page.md` | Browser Page — what you can ask an open page |
| `browser_probe.md` | Browser probe — page reconnaissance for a scenario |
| `browser_proxy.md` | Exit for the browser: check and not let go |
| `browser_scenario.md` | Browser Scenario — a scenario over a page and its run |
| `cli_argparse.md` | CLI argparse — a "did you mean" hint instead of argparse's dry refusals |
| `cloudflare.md` | Cloudflare — the Turnstile widget on a live page |
| `comfyui_gen.md` | comfyui_gen — a batch of a person's frames through the ComfyUI API |
| `comfyui_trainer.md` | Training and generation on the ComfyUI farm: monolith base, trainer patches, idempotent start |
| `crypto_primitives.md` | crypto_ — primitives outside chains: Ed25519, proof-of-work |
| `data_mask.md` | data_mask — secrets out of the dump before the dump goes outside |
| `db_sync.md` | Db sync — database comparison, migration rehearsal, SQL building |
| `dictionary_spell_check_ru.md` | Dictionary Spell Check RU — typos in prose via the system dictionary |
| `docx.md` | .docx without libraries — zip, XML and printed pages |
| `email_address.md` | Email address — a mail address from a name, the way people create them |
| `env_registry.md` | Environment variable registry |
| `evm_signing.md` | EVM signing without eth-libraries (`evm_keys`, `evm_typed`, `evm_eip3009`) |
| `file_check.md` | Is the file intact: stub, stub-length, head swap |
| `file_snap.md` | A "key→value" table snapshot and a diff against the previous visit |
| `file_walk.md` | File Walk — walking the tree without service branches |
| `geo_address_style.md` | geo_address_style — an address the way a person writes it |
| `geo_osm_address.md` | geo_osm_address — real residential addresses near a point |
| `geo_osm_dump.md` | geo_osm_dump — a whole country's addresses from an OpenStreetMap dump |
| `git_conflict.md` | Git Conflict — the mechanical kinds of a merge conflict, resolved; the rest reported |
| `github_pages.md` | A public HTML page on GitHub Pages |
| `google_drive.md` | Reading Google Drive: service account, tree, previews |
| `gpu_vram.md` | GPU — video memory: how much, free or not, held by whom |
| `http_card.md` | http_card — a "request → response" card as an image, with marks by JSON path |
| `http_graphql_drift.md` | http_graphql_drift — drift of GraphQL operations from JS against the schema, offline |
| `http_heartbeat.md` | HTTP heartbeat: someone else's session lives without a browser |
| `http_hops.md` | Redirect chains in batches: the build's canonical seam is visible as a matrix |
| `http_proxy.md` | HTTP proxy — going outside and checking that it really hides |
| `image_band.md` | Band locators: where the needed color is in a long frame |
| `image_body.md` | The figure's passport (clacoto_tools/image_/body_/) — categorical fields instead of pixels |
| `image_film.md` | image_film — a film from frames: what changed and a GIF in order |
| `image_fix.md` | Editing screenshot frames: erasing baked-in text, two-dimensional clearing with glass, filling a window, blurring PII windows, a stroke into alpha |
| `image_font_pick.md` | image_font_pick — the font you can write this exact text with |
| `image_frames.md` | Scroll frames and animation: delta, canvas, "is the frame moving", montage |
| `image_glass.md` | Image Glass — a glass tile: transparent webp with a translucent plate |
| `image_grain.md` | image_grain — grain and focus: why the patch looks "painted" |
| `image_layout.md` | Frame geometry: where the background is, where the content's border is, where the dots are, the cutout of a rounded rectangle |
| `image_pair.md` | Image Pair — comparing a frame pair row by row and splicing a band in |
| `image_sbi.md` | image_sbi — searching by photo without accounts |
| `image_scan.md` | Scanning a screenshot: background bands, text rows, glyph extent |
| `image_svg.md` | SVG into raster of an exact size: supersampling instead of "however it turns out" |
| `image_tone.md` | Image Tone — the frame's per-row tint: profile and the "band" verdict |
| `image_tooling.md` | Picture tone: what to measure background brightness with and what to level a pack by a reference |
| `image_unique.md` | Frame uniqueness: perceptual hashes and feature points |
| `image_uri.md` | image_uri — a picture as a `data:` string, there and back |
| `insta.md` | insta_ — an Instagram profile as an object of travel |
| `journal.md` | Journal of failures (`clacoto_tools/journal_/`) |
| `js_check.md` | JS is alive the way the browser reads it: parsing ESM and classic scripts, the address of the breakage, the import graph |
| `js_mask.md` | JS mask — suite text without strings, comments and regexes, positions intact |
| `js_spec_ids.md` | A map of test-case ids in JS specs: duplicates, Cyrillic, levels |
| `js_test_skip.md` | Test skip lint — who is hidden in mocha/wdio, who turned it off with a condition, and what justifies it |
| `mobile_control.md` | Mobile control — driving the phone from code |
| `mobile_device.md` | Mobile device — how to look at the phone and what it takes |
| `mobile_emulator.md` | Mobile emulator — a device without a phone |
| `mobile_hardware.md` | Mobile hardware — the iron is read from the device, not memorized |
| `mobile_rec.md` | Phone video screen: `screenrecord` with an action in the middle of the recording and frame dissection |
| `mobile_steps.md` | Mobile steps — a step with a check instead of an action by feel |
| `mysql_remote.md` | Mysql remote — a one-off query to the production database |
| `mysql_repository.md` | Mysql repository — base class to find one or many table rows by criteria |
| `net_port.md` | The port as a subject: is it free, and wait until it is taken |
| `net_ptr.md` | PTR census: the neighborhood's reverse zone as the hoster's machine map |
| `net_serve.md` | Serve a directory in the background and clean up after yourself |
| `net_sockets.md` | Machine sockets: who holds them and where they lead |
| `net_sub.md` | Subdomain probe: a live host versus the wildcard-DNS phantom |
| `net_who.md` | net_who — who hosts: DNS records, authoritative answer, IP owner, and dates |
| `net_wireguard.md` | WireGuard for a single process — `clacoto_tools/net_/net_wireguard.py` |
| `opensearch.md` | OpenSearch logs — the CLI output contract: an empty agg and the env in watch |
| `osint.md` | OSINT traces: the CT log, the answer's flavor, the archive, keys, storefronts, twins, Wikipedia |
| `page_slice.md` | Page slice — a list page in one answer |
| `pdf_report.md` | pdf_report — a PDF report from a folder with artifacts: printing, previews, checks |
| `pdf_tooling.md` | PDF — what to look with, what to check by, what to print with |
| `person_ua.md` | Person UA — a Ukrainian first name and surname, the way they are written in orders |
| `proc_mem.md` | The machine's memory — from `/proc` without parsing the columns of `free` |
| `readme.md` | clacoto-tools documentation |
| `rest_probe.md` | Recon of a foreign API (`http_rest`, `http_watch`, `mcp_client`) |
| `round.md` | Rounds and visits — `clacoto_tools/round_/`: do once in N seconds while the shift runs |
| `setting_state.md` | JSON state over `setting_`: defaults poured in, `dynamic=1` remembers |
| `socketio.md` | socket.io 2 without a browser: the site's chat by text frames |
| `sql_align.md` | Reconciling column lists in code (sql_align) |
| `sql_split.md` | A SQL file into statements (`clacoto_tools/sql_/sql_split.py`) |
| `ssh_fleet.md` | SSH Fleet — several machines at once and a file onto a target |
| `systemd_status.md` | systemd — a unit's state and a journal without a human's eyes |
| `telegram.md` | telegram_ — subscribers of channels with an open number |
| `telegram_public.md` | Public telegram previews: a channel's feed without a token |
| `telegram_stars.md` | Telegram Stars: payment in a bot with stars |
| `tests_panel.md` | The panel suite's harness (`clacoto_tools/tests_/`) |
| `tests_sandbox.md` | The test sandbox — a pytest run lands in an OS sandbox, the real home is read-only |
| `text_charset.md` | The project's alphabet (text_charset) |
| `text_cyrillic.md` | Text: Cyrillic (text_cyrillic) |
| `text_emoji.md` | Text Emoji — emoji into one form after a foreign parse |
| `text_humanize.md` | text_humanize — a report's AI text in living language, with a local model |
| `tiktok.md` | tiktok_ — TikTok without a login |
| `translate.md` | Proofreading a translation: spelling, false friends, meaning |
| `useragent.md` | User agent — browser profiles, not a list of strings |
| `uvicorn_dev.md` | The panel's edit cycle: restart, health, query — in this order |
| `uvicorn_mirror.md` | A copy of the panel's page as a full-fledged origin: the body is its own, everything else is a proxy |
| `uvicorn_panel.md` | A client of a running panel: logged in, checked, re-logged in by itself |
| `uvicorn_sweep.md` | uvicorn_sweep — walk the panel's pages and find the dead ones |
| `video.md` | video_ — a video as material: frames and faces |
| `vision_llm.md` | Vision LLM — local models that read images |
| `web_deck.md` | A deck whole: every slide in a frame, nothing cut off in a frame |
| `web_gallery.md` | Photos from a gallery page: full-size links and a download without a browser |
| `web_grab.md` | A batch of links into honest files: the type by a head, a browser's UA, a refusal in words |
| `web_links.md` | web_links — a census of external links: a live fact is obliged to have a live link |
| `web_peek.md` | A raw answer of a live page without a browser: status, body, markers |
| `web_shot.md` | A screenshot and a probe of a web page: a headless Chrome with serving, a time budget, and a state |
| `web_signup_flow.md` | Someone else's platform: a wall, a registration, a confirmation, a login — the flow and the pitfalls |
| `whatsapp.md` | whatsapp_ — to write to a client on WhatsApp in the name of the number's owner |
| `worker_shift.md` | A worker's shift (`clacoto_tools/worker_/`) |
| `x402_serve.md` | x402: a paid 402-challenge onto FastAPI routes (`x402_serve`) |
| `your_collection.md` | Your own collection |
<!-- /generated:docs-toc -->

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
