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
| [`cli_`](../clacoto_tools/cli_/) | CLI argument parsing and small command-line conveniences | [`tool/cli_argparse.md`](tool/cli_argparse.md) |
| [`config_`](../clacoto_tools/config_/) | environment registry, layered `.env` files, project root and machine settings | [`reference/env_registry.md`](reference/env_registry.md) |
| [`datetime_`](../clacoto_tools/datetime_/) | date and time parsing, formatting and timezone helpers | no page |
| [`event_`](../clacoto_tools/event_/) | lightweight event emitters and subscriptions | no page |
| [`function_`](../clacoto_tools/function_/) | lazy imports and pacing helpers for functions | no page |
| [`json_`](../clacoto_tools/json_/) | JSON reading, writing and output formatting helpers | no page |
| [`logging_`](../clacoto_tools/logging_/) | logging setup and secret-redacting log helpers | no page |
| [`proc_`](../clacoto_tools/proc_/) | process listing, memory and top-style inspection | [`tool/proc_mem.md`](tool/proc_mem.md) |
| [`round_`](../clacoto_tools/round_/) | round/day/slot bookkeeping and memory of ongoing rounds | [`tool/round.md`](tool/round.md) |
| [`setting_`](../clacoto_tools/setting_/) | stateful settings with change observation | [`tool/setting_state.md`](tool/setting_state.md) |
| [`state_`](../clacoto_tools/state_/) | JSON state files and change watches | no page |
| [`thread_`](../clacoto_tools/thread_/) | thread helpers and one-shot background workers | no page |
| [`worker_`](../clacoto_tools/worker_/) | worker shift scheduling and queue handoff | [`tool/worker_shift.md`](tool/worker_shift.md) |

### Files, text and documents (9)

| package | purpose | docs |
| --- | --- | --- |
| [`data_`](../clacoto_tools/data_/) | data masking helpers | [`tool/data_mask.md`](tool/data_mask.md) |
| [`dictionary_`](../clacoto_tools/dictionary_/) | Russian spell-check dictionary access | [`tool/dictionary_spell_check_ru.md`](tool/dictionary_spell_check_ru.md) |
| [`docx_`](../clacoto_tools/docx_/) | Word documents: pages, paragraphs, tables and table of contents | [`tool/docx.md`](tool/docx.md) |
| [`file_`](../clacoto_tools/file_/) | file checks, kinds, snapshots, safe replacement and atomic writes | [`tool/file_check.md`](tool/file_check.md), [`tool/file_snap.md`](tool/file_snap.md), [`tool/file_walk.md`](tool/file_walk.md) |
| [`i18n_`](../clacoto_tools/i18n_/) | transliteration and locale text helpers | no page |
| [`page_`](../clacoto_tools/page_/) | page contracts, slicing and wire formatting | [`tool/page_slice.md`](tool/page_slice.md) |
| [`pdf_`](../clacoto_tools/pdf_/) | PDF reading, reports, sheets, spans and object streams | [`tool/pdf_report.md`](tool/pdf_report.md), [`tool/pdf_tooling.md`](tool/pdf_tooling.md) |
| [`text_`](../clacoto_tools/text_/) | charset, Cyrillic, emoji, grammar, humanizing and short-text helpers | [`tool/text_charset.md`](tool/text_charset.md), [`tool/text_cyrillic.md`](tool/text_cyrillic.md), [`tool/text_emoji.md`](tool/text_emoji.md), [`tool/text_humanize.md`](tool/text_humanize.md), [`tool/translate.md`](tool/translate.md) |
| [`translate_`](../clacoto_tools/translate_/) | translation engines, false friends, fixes and review | [`tool/translate.md`](tool/translate.md) |

### Web, browser and networking (10)

| package | purpose | docs |
| --- | --- | --- |
| [`browser`](../clacoto_tools/browser/) | browser automation: pages, APIs, captures, cookies and payment flows | [`tool/browser_apple_pay.md`](tool/browser_apple_pay.md), [`tool/browser_control.md`](tool/browser_control.md), [`tool/browser_flow.md`](tool/browser_flow.md), [`tool/browser_page.md`](tool/browser_page.md), [`tool/browser_probe.md`](tool/browser_probe.md), [`tool/browser_proxy.md`](tool/browser_proxy.md), [`tool/browser_scenario.md`](tool/browser_scenario.md) |
| [`cloudflare_`](../clacoto_tools/cloudflare_/) | Cloudflare API helpers | [`tool/cloudflare.md`](tool/cloudflare.md) |
| [`http_`](../clacoto_tools/http_/) | HTTP guard, GraphQL, heartbeat and client helpers | [`tool/http_graphql_drift.md`](tool/http_graphql_drift.md), [`tool/http_heartbeat.md`](tool/http_heartbeat.md), [`tool/http_hops.md`](tool/http_hops.md), [`tool/http_proxy.md`](tool/http_proxy.md), [`tool/http_probe.md`](tool/http_probe.md) |
| [`mcp_`](../clacoto_tools/mcp_/) | MCP server and client helpers | [`tool/http_probe.md`](tool/http_probe.md) |
| [`net_`](../clacoto_tools/net_/) | ports, private addresses, DNS PTR, desktop serving and WireGuard | [`tool/net_port.md`](tool/net_port.md), [`tool/net_ptr.md`](tool/net_ptr.md), [`tool/net_serve.md`](tool/net_serve.md), [`tool/net_sockets.md`](tool/net_sockets.md), [`tool/net_sub.md`](tool/net_sub.md), [`tool/net_who.md`](tool/net_who.md), [`tool/net_wireguard.md`](tool/net_wireguard.md) |
| [`socketio_`](../clacoto_tools/socketio_/) | Socket.IO v2 protocol helpers | [`tool/socketio.md`](tool/socketio.md) |
| [`uvicorn_`](../clacoto_tools/uvicorn_/) | uvicorn app bases, dev mirrors, panels and validation | [`tool/uvicorn_dev.md`](tool/uvicorn_dev.md), [`tool/uvicorn_mirror.md`](tool/uvicorn_mirror.md), [`tool/uvicorn_panel.md`](tool/uvicorn_panel.md), [`tool/uvicorn_sweep.md`](tool/uvicorn_sweep.md) |
| [`web_`](../clacoto_tools/web_/) | web tools: decks, driving, forms, galleries, grabbing and screenshots | [`tool/web_deck.md`](tool/web_deck.md), [`tool/web_gallery.md`](tool/web_gallery.md), [`tool/web_grab.md`](tool/web_grab.md), [`tool/web_links.md`](tool/web_links.md), [`tool/web_peek.md`](tool/web_peek.md), [`tool/web_shot.md`](tool/web_shot.md), [`tool/web_signup_flow.md`](tool/web_signup_flow.md) |
| [`x402_`](../clacoto_tools/x402_/) | x402 payment serving helpers | [`tool/x402_serve.md`](tool/x402_serve.md) |
| [`useragent_`](../clacoto_tools/useragent_/) | user-agent parsing and generation | [`tool/useragent.md`](tool/useragent.md) |

### AI, vision and media (7)

| package | purpose | docs |
| --- | --- | --- |
| [`adb_`](../clacoto_tools/adb_/) | Android device bridge devices, apps, taps, files and screenshots | [`tool/adb_control.md`](tool/adb_control.md), [`tool/adb_device.md`](tool/adb_device.md), [`tool/adb_emulator.md`](tool/adb_emulator.md), [`tool/adb_hardware.md`](tool/adb_hardware.md), [`tool/adb_rec.md`](tool/adb_rec.md), [`tool/adb_step.md`](tool/adb_step.md) |
| [`ai_`](../clacoto_tools/ai_/) | local/remote LLM access, rerank, fake models, memory and vision helpers | [`tool/ai_mask.md`](tool/ai_mask.md), [`tool/ai_vision.md`](tool/ai_vision.md) |
| [`comfyui_`](../clacoto_tools/comfyui_/) | ComfyUI graphs, models, collections and generation | [`tool/comfyui_gen.md`](tool/comfyui_gen.md), [`tool/comfyui_trainer.md`](tool/comfyui_trainer.md) |
| [`image_`](../clacoto_tools/image_/) | image bands, frames, fonts, arrows, film and pixel measurements | [`tool/image_band.md`](tool/image_band.md), [`tool/image_body.md`](tool/image_body.md), [`tool/image_film.md`](tool/image_film.md), [`tool/image_fix.md`](tool/image_fix.md), [`tool/image_font_pick.md`](tool/image_font_pick.md), [`tool/image_frames.md`](tool/image_frames.md), [`tool/image_glass.md`](tool/image_glass.md), [`tool/image_grain.md`](tool/image_grain.md), [`tool/image_layout.md`](tool/image_layout.md), [`tool/image_pair.md`](tool/image_pair.md), [`tool/image_scan.md`](tool/image_scan.md), [`tool/image_svg.md`](tool/image_svg.md), [`tool/image_tone.md`](tool/image_tone.md), [`tool/image_tooling.md`](tool/image_tooling.md), [`tool/image_unique.md`](tool/image_unique.md), [`tool/image_uri.md`](tool/image_uri.md) |
| [`media_`](../clacoto_tools/media_/) | shared media composers for HTTP, images and web output | [`tool/http_card.md`](tool/http_card.md), [`tool/image_sbi.md`](tool/image_sbi.md) |
| [`microphone_`](../clacoto_tools/microphone_/) | microphone capture helpers | no page |
| [`video`](../clacoto_tools/video/) | video probing and frame helpers | [`tool/video.md`](tool/video.md) |

### Data stores and queues (10)

| package | purpose | docs |
| --- | --- | --- |
| [`cronicle_`](../clacoto_tools/cronicle_/) | Cronicle scheduling API, logs and shifts | no page |
| [`journal_`](../clacoto_tools/journal_/) | journal catch, keys and sinks | [`tool/journal.md`](tool/journal.md) |
| [`mysql_`](../clacoto_tools/mysql_/) | MySQL queries, migrations, backups, exports, snapshots and hosts | [`tool/mysql_sync.md`](tool/mysql_sync.md), [`tool/mysql_remote.md`](tool/mysql_remote.md), [`tool/mysql_repository.md`](tool/mysql_repository.md) |
| [`opensearch_`](../clacoto_tools/opensearch_/) | OpenSearch queries, aggregations, logwatch and timeline | [`tool/opensearch.md`](tool/opensearch.md) |
| [`qdrant`](../clacoto_tools/qdrant/) | Qdrant collection and vector helpers | no page |
| [`queue_`](../clacoto_tools/queue_/) | persistent queue helpers | no page |
| [`rabbitmq_`](../clacoto_tools/rabbitmq_/) | RabbitMQ fleets, peeks, purges, resends and stats | no page |
| [`redis_`](../clacoto_tools/redis_/) | Redis access and queues | no page |
| [`sql_`](../clacoto_tools/sql_/) | SQL alignment, building and splitting | [`tool/mysql_sync.md`](tool/mysql_sync.md), [`tool/sql_align.md`](tool/sql_align.md), [`tool/sql_split.md`](tool/sql_split.md) |
| [`sqlite3_`](../clacoto_tools/sqlite3_/) | SQLite databases, blobs and helpers | no page |

### Communication, social and geo (11)

| package | purpose | docs |
| --- | --- | --- |
| [`email_`](../clacoto_tools/email_/) | email address construction and validation | [`tool/email_address.md`](tool/email_address.md) |
| [`geo_`](../clacoto_tools/geo_/) | OSM address lookup, dumps and address styling | [`tool/geo_address_style.md`](tool/geo_address_style.md), [`tool/geo_osm_address.md`](tool/geo_osm_address.md), [`tool/geo_osm_dump.md`](tool/geo_osm_dump.md) |
| [`google_drive_`](../clacoto_tools/google_drive_/) | Google Drive files, bytes and tree walking | [`tool/google_drive.md`](tool/google_drive.md) |
| [`insta_`](../clacoto_tools/insta_/) | Instagram helpers | [`tool/insta.md`](tool/insta.md) |
| [`mail_`](../clacoto_tools/mail_/) | mailbox access and waiting for mail | [`tool/web_signup_flow.md`](tool/web_signup_flow.md) |
| [`person`](../clacoto_tools/person/) | Ukrainian person names and postcodes | [`tool/person_ua.md`](tool/person_ua.md) |
| [`phone_`](../clacoto_tools/phone_/) | phone country resolution | no page |
| [`slack_`](../clacoto_tools/slack_/) | Slack messages, alerts and rendering | no page |
| [`telegram_`](../clacoto_tools/telegram_/) | Telegram dialogs, sessions, members, asks and stars | [`tool/telegram.md`](tool/telegram.md), [`tool/telegram_public.md`](tool/telegram_public.md), [`tool/telegram_stars.md`](tool/telegram_stars.md) |
| [`tiktok`](../clacoto_tools/tiktok/) | TikTok helpers | [`tool/tiktok.md`](tool/tiktok.md) |
| [`whatsapp`](../clacoto_tools/whatsapp/) | WhatsApp inbox, listener, reports and the Node bridge | [`tool/whatsapp.md`](tool/whatsapp.md) |

### DevOps, cloud, security and OS (21)

| package | purpose | docs |
| --- | --- | --- |
| [`apk_`](../clacoto_tools/apk_/) | Android APK inspection helpers | [`tool/apk_inspect.md`](tool/apk_inspect.md) |
| [`auth_`](../clacoto_tools/auth_/) | authentication and password primitive helpers | no page |
| [`circleci_`](../clacoto_tools/circleci_/) | CircleCI API, blame, board, releases and watches | no page |
| [`confluence_`](../clacoto_tools/confluence_/) | Confluence page API helpers | [`tool/jira_confluence_api.md`](tool/jira_confluence_api.md) |
| [`crypto_`](../clacoto_tools/crypto_/) | Ed25519 and proof-of-work helpers | [`tool/crypto_primitives.md`](tool/crypto_primitives.md) |
| [`docker_`](../clacoto_tools/docker_/) | Docker Compose operations and container helpers | no page |
| [`evm_`](../clacoto_tools/evm_/) | EVM keys, EIP-3009 and typed data | [`tool/evm_signing.md`](tool/evm_signing.md) |
| [`git_`](../clacoto_tools/git_/) | Git commands, commits, diffs, conflicts, picks and refs | [`tool/git_conflict.md`](tool/git_conflict.md) |
| [`github_`](../clacoto_tools/github_/) | GitHub Pages helpers | [`tool/github_pages.md`](tool/github_pages.md) |
| [`gnome`](../clacoto_tools/gnome/) | GNOME window helpers | no page |
| [`gpu`](../clacoto_tools/gpu/) | GPU VRAM inspection | [`tool/gpu_vram.md`](tool/gpu_vram.md) |
| [`jetbrains`](../clacoto_tools/jetbrains/) | JetBrains tab helpers | no page |
| [`jira_`](../clacoto_tools/jira_/) | Jira API helpers | [`tool/jira_confluence_api.md`](tool/jira_confluence_api.md) |
| [`osint_`](../clacoto_tools/osint_/) | OSINT archives, CT, flavors, keys, shops, twins and wikis | [`tool/osint.md`](tool/osint.md) |
| [`php_`](../clacoto_tools/php_/) | PHP worktree helpers | no page |
| [`sentry_`](../clacoto_tools/sentry_/) | Sentry API helpers | no page |
| [`ssh_`](../clacoto_tools/ssh_/) | SSH fleets, puts and X forwarding | [`tool/ssh_fleet.md`](tool/ssh_fleet.md) |
| [`symfony`](../clacoto_tools/symfony/) | Symfony helpers | no page |
| [`systemd_`](../clacoto_tools/systemd_/) | systemd journal, services, status and units | [`tool/systemd_status.md`](tool/systemd_status.md) |
| [`tmux`](../clacoto_tools/tmux/) | tmux session helpers | no page |
| [`x11`](../clacoto_tools/x11/) | X11 display and window helpers | no page |

### Testing and diagnostics (2)

| package | purpose | docs |
| --- | --- | --- |
| [`js_`](../clacoto_tools/js_/) | JavaScript checks, masking, spec IDs, static analysis and test-skip rules | [`tool/js_check.md`](tool/js_check.md), [`tool/js_mask.md`](tool/js_mask.md), [`tool/js_spec_ids.md`](tool/js_spec_ids.md), [`tool/js_test_skip.md`](tool/js_test_skip.md) |
| [`tests_`](../clacoto_tools/tests_/) | pytest session isolation, guards, budgets, order analysis and seam helpers | [`tool/tests_panel.md`](tool/tests_panel.md), [`tool/tests_sandbox.md`](tool/tests_sandbox.md) |

## Contents

<!-- generated:docs-toc -->
| File | Contents |
|------|----------|
| `guide/your_collection.md` | Your own collection |
| `readme.md` | clacoto-tools documentation |
| `reference/env_registry.md` | Environment variable registry |
| `tool/adb_control.md` | Mobile control — driving the phone from code |
| `tool/adb_device.md` | Mobile device — how to look at the phone and what it takes |
| `tool/adb_emulator.md` | Mobile emulator — a device without a phone |
| `tool/adb_hardware.md` | Mobile hardware — the iron is read from the device, not memorized |
| `tool/adb_rec.md` | Phone video screen: `screenrecord` with an action in the middle of the recording and frame dissection |
| `tool/adb_step.md` | Mobile steps — a step with a check instead of an action by feel |
| `tool/ai_face.md` | Face in a frame — match, points, pattern, look measurements and local finishing |
| `tool/ai_framework.md` | AI framework — one contract for engines, one dispatcher for their requests |
| `tool/ai_llm.md` | LLM helpers — a test substitute, a reranker client and short agent memory |
| `tool/ai_mask.md` | ai_mask — which part of the frame is ours and which must stay as-is |
| `tool/ai_provider.md` | LLM providers — model name to a strategy, settings to a local server |
| `tool/ai_think.md` | Model answer and enum grammar — cut the thinking tail, force one value |
| `tool/ai_vision.md` | Vision LLM — local models that read images |
| `tool/apk_inspect.md` | APK on the machine: what is inside, without touching the phone |
| `tool/browser_apple_pay.md` | Apple Pay emulation — `clacoto_tools/browser/browser_apple_pay.py` |
| `tool/browser_control.md` | Browser Control — a browser as a separate long-lived service |
| `tool/browser_flow.md` | Browser flow — a one-off run with redirect and network recording |
| `tool/browser_page.md` | Browser Page — what you can ask an open page |
| `tool/browser_probe.md` | Browser probe — page reconnaissance for a scenario |
| `tool/browser_proxy.md` | Exit for the browser: check and not let go |
| `tool/browser_scenario.md` | Browser Scenario — a scenario over a page and its run |
| `tool/cli_argparse.md` | CLI argparse — a "did you mean" hint instead of argparse's dry refusals |
| `tool/cloudflare.md` | Cloudflare — the Turnstile widget on a live page |
| `tool/comfyui_gen.md` | comfyui_gen — a batch of a person's frames through the ComfyUI API |
| `tool/comfyui_trainer.md` | Training on the ComfyUI farm — monolith base, trainer patches, idempotent start |
| `tool/crypto_primitives.md` | crypto_ — primitives outside chains: Ed25519, proof-of-work |
| `tool/data_mask.md` | data_mask — secrets out of the dump before the dump goes outside |
| `tool/dictionary_spell_check_ru.md` | Dictionary Spell Check RU — typos in prose via the system dictionary |
| `tool/docx.md` | .docx without libraries — zip, XML and printed pages |
| `tool/email_address.md` | Email address — a mail address from a name, the way people create them |
| `tool/evm_signing.md` | EVM signing without eth-libraries — keys, typed data, EIP-3009 |
| `tool/file_check.md` | Is the file intact: stub, stub-length, head swap |
| `tool/file_snap.md` | A "key→value" table snapshot and a diff against the previous visit |
| `tool/file_walk.md` | File Walk — walking the tree without service branches |
| `tool/geo_address_style.md` | geo_address_style — an address the way a person writes it |
| `tool/geo_osm_address.md` | geo_osm_address — real residential addresses near a point |
| `tool/geo_osm_dump.md` | geo_osm_dump — a whole country's addresses from an OpenStreetMap dump |
| `tool/git_conflict.md` | Git Conflict — the mechanical kinds of a merge conflict, resolved; the rest reported |
| `tool/github_pages.md` | A public HTML page on GitHub Pages |
| `tool/google_drive.md` | Google Drive — service account, tree, previews |
| `tool/gpu_vram.md` | GPU — video memory: how much, free or not, held by whom |
| `tool/http_card.md` | http_card — a "request → response" card as an image, with marks by JSON path |
| `tool/http_graphql_drift.md` | http_graphql_drift — drift of GraphQL operations from JS against the schema, offline |
| `tool/http_heartbeat.md` | HTTP heartbeat: someone else's session lives without a browser |
| `tool/http_hops.md` | Redirect chains in batches: the build's canonical seam is visible as a matrix |
| `tool/http_probe.md` | Recon of a foreign API (`http_rest`, `http_watch`, `mcp_client`) |
| `tool/http_proxy.md` | HTTP proxy — going outside and checking that it really hides |
| `tool/i18n.md` | Transliteration and multilingual values — KMU 55 for documents, a stable table for identifiers |
| `tool/image_arrow.md` | Screenshot annotation — arrows with captions and hotspots with markup |
| `tool/image_band.md` | Band locators — where the needed color is in a long frame |
| `tool/image_body.md` | The figure's passport — categorical fields instead of pixels |
| `tool/image_film.md` | image_film — a film from frames: what changed and a GIF in order |
| `tool/image_fix.md` | Editing screenshot frames — erase text, glass inpaint, fill, blur, stroke alpha |
| `tool/image_font_pick.md` | image_font_pick — the font you can write this exact text with |
| `tool/image_frames.md` | Scroll frames and animation — delta, canvas, drift, shift, montage |
| `tool/image_glass.md` | Image Glass — a glass tile: transparent webp with a translucent plate |
| `tool/image_grain.md` | image_grain — grain and focus: why the patch looks "painted" |
| `tool/image_layout.md` | Frame geometry — background field, content border, dots, rounded cutout |
| `tool/image_manifest.md` | Image batch manifest — where a created frame came from |
| `tool/image_pair.md` | Image Pair — comparing a frame pair row by row and splicing a band in |
| `tool/image_probe.md` | Frame probe — zone medians, outside diff and patch seam in numbers |
| `tool/image_sbi.md` | image_sbi — searching by photo without accounts |
| `tool/image_scan.md` | Scanning a screenshot — background bands, text rows, glyph extent |
| `tool/image_sheet.md` | Contact sheets — pick a base by eye from many frames or crops |
| `tool/image_svg.md` | SVG into raster of an exact size — supersampling instead of luck |
| `tool/image_tone.md` | Image Tone — the frame's per-row tint: profile and the "band" verdict |
| `tool/image_tooling.md` | Picture tone — measure background brightness and level a pack by a reference |
| `tool/image_unique.md` | Frame uniqueness — perceptual hashes and feature points |
| `tool/image_uri.md` | image_uri — a picture as a `data:` string, there and back |
| `tool/insta.md` | insta_ — an Instagram profile as an object of travel |
| `tool/jira_confluence_api.md` | Atlassian Cloud — Jira and Confluence from the terminal |
| `tool/journal.md` | Journal of failures (`clacoto_tools/journal_/`) |
| `tool/js_check.md` | JS is alive the way the browser reads it: parsing ESM and classic scripts, the address of the breakage, the import graph |
| `tool/js_mask.md` | JS mask — suite text without strings, comments and regexes, positions intact |
| `tool/js_spec_ids.md` | A map of test-case ids in JS specs: duplicates, Cyrillic, levels |
| `tool/js_test_skip.md` | Test skip lint — who is hidden in mocha/wdio, who turned it off with a condition, and what justifies it |
| `tool/json_out.md` | JSON out to a human — Cyrillic as letters, dates by path |
| `tool/mcp_client.md` | MCP HTTP client — handshake, tools list and tools call without a library |
| `tool/mysql_remote.md` | Mysql remote — a one-off query to the production database |
| `tool/mysql_repository.md` | Mysql repository — base class to find one or many table rows by criteria |
| `tool/mysql_sync.md` | Db sync — database comparison, migration rehearsal, SQL building |
| `tool/net_port.md` | The port as a subject: is it free, and wait until it is taken |
| `tool/net_ptr.md` | PTR census: the neighborhood's reverse zone as the hoster's machine map |
| `tool/net_serve.md` | Serve a directory in the background and clean up after yourself |
| `tool/net_sockets.md` | Machine sockets: who holds them and where they lead |
| `tool/net_sub.md` | Subdomain probe: a live host versus the wildcard-DNS phantom |
| `tool/net_who.md` | net_who — who hosts: DNS records, authoritative answer, IP owner, and dates |
| `tool/net_wireguard.md` | WireGuard for a single process — `clacoto_tools/net_/net_wireguard.py` |
| `tool/opensearch.md` | OpenSearch logs — the CLI output contract: an empty agg and the env in watch |
| `tool/osint.md` | OSINT traces — CT log, answer flavor, archive, keys, storefronts, twins, Wikipedia |
| `tool/page_slice.md` | Page slice — a list page in one answer |
| `tool/pdf_report.md` | pdf_report — a PDF report from a folder with artifacts: printing, previews, checks |
| `tool/pdf_tooling.md` | PDF — what to look with, what to check by, what to print with |
| `tool/person_ua.md` | Person UA — a Ukrainian first name and surname, the way they are written in orders |
| `tool/proc_mem.md` | The machine's memory — from `/proc` without parsing the columns of `free` |
| `tool/qdrant.md` | Qdrant store — save documents, search hybrid, remove by metadata |
| `tool/round.md` | Rounds and visits — do once in N seconds while the shift runs |
| `tool/setting_state.md` | JSON state over `setting_`: defaults poured in, `dynamic=1` remembers |
| `tool/socketio.md` | socket.io 2 without a browser: the site's chat by text frames |
| `tool/sql_align.md` | Reconciling column lists in code (sql_align) |
| `tool/sql_split.md` | A SQL file into statements (`clacoto_tools/sql_/sql_split.py`) |
| `tool/ssh_fleet.md` | SSH Fleet — several machines at once and a file onto a target |
| `tool/systemd_status.md` | systemd — a unit's state and a journal without a human's eyes |
| `tool/telegram.md` | telegram_ — subscribers of channels with an open number |
| `tool/telegram_public.md` | Public telegram previews: a channel's feed without a token |
| `tool/telegram_stars.md` | Telegram Stars: payment in a bot with stars |
| `tool/tests_panel.md` | The panel suite's harness (`clacoto_tools/tests_/`) |
| `tool/tests_sandbox.md` | The test sandbox — a pytest run lands in an OS sandbox, the real home is read-only |
| `tool/text_charset.md` | Project alphabet — Cyrillic only in comments, no foreign letters |
| `tool/text_cyrillic.md` | Text Cyrillic — does a string contain a Cyrillic character |
| `tool/text_emoji.md` | Text Emoji — emoji into one form after a foreign parse |
| `tool/text_grammar.md` | Grammar and spelling check — LanguageTool findings, fixes only in visible text |
| `tool/text_humanize.md` | text_humanize — a report's AI text in living language, with a local model |
| `tool/text_prose.md` | Repository prose — docstrings, comments, markdown and page text as addressed rows |
| `tool/text_short.md` | Bounded text — one line with an ellipsis, or whole lines up to a limit |
| `tool/tiktok.md` | tiktok_ — TikTok without a login |
| `tool/translate.md` | Translation proofreading — spelling, false friends, meaning |
| `tool/useragent.md` | User agent — browser profiles, not a list of strings |
| `tool/uvicorn_dev.md` | The panel's edit cycle: restart, health, query — in this order |
| `tool/uvicorn_mirror.md` | A copy of the panel's page as a full-fledged origin: the body is its own, everything else is a proxy |
| `tool/uvicorn_panel.md` | A client of a running panel: logged in, checked, re-logged in by itself |
| `tool/uvicorn_sweep.md` | uvicorn_sweep — walk the panel's pages and find the dead ones |
| `tool/video.md` | video_ — a video as material: frames and faces |
| `tool/web_deck.md` | A deck whole: every slide in a frame, nothing cut off in a frame |
| `tool/web_gallery.md` | Photos from a gallery page: full-size links and a download without a browser |
| `tool/web_grab.md` | A batch of links into honest files: the type by a head, a browser's UA, a refusal in words |
| `tool/web_links.md` | web_links — a census of external links: a live fact is obliged to have a live link |
| `tool/web_peek.md` | A raw answer of a live page without a browser: status, body, markers |
| `tool/web_shot.md` | A screenshot and a probe of a web page: a headless Chrome with serving, a time budget, and a state |
| `tool/web_signup_flow.md` | Someone else's platform: a wall, a registration, a confirmation, a login — the flow and the pitfalls |
| `tool/whatsapp.md` | whatsapp_ — to write to a client on WhatsApp in the name of the number's owner |
| `tool/worker_shift.md` | Worker shift — one recurring job per installation that does not double |
| `tool/x402_serve.md` | x402 — a paid 402-challenge onto FastAPI routes |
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

Landing, versions and releases: [`tool/deploy_integrate.md`](../../docs/tool/deploy_integrate.md) of the core.

The runtime floor is `Pillow`, `numpy`, `cryptography` and `pycryptodome`; every extra's
dependencies are listed inline in `pyproject.toml`. There is no `setup.py`, no
`requirements*.txt` and no import-path shim: a checkout and an installed wheel both expose the
regular `clacoto_tools` package.

## Collections

Clacoto discovers tool collections only through the `clacoto.collections` entry-point group;
`clacoto-tools` is the first collection, registered as `clacoto-tools = "clacoto_tools"`. To add
your own collection with the same layout, follow [Your own collection](guide/your_collection.md).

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
