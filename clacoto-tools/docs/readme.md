# clacoto-tools documentation — a map of the tools library

> Start here: one table of contents to every guide, rule, tool and reference page; the package itself, its install and its frozen face are described in the package README.

Search: clacoto tools documentation index, find a tool by topic, universal tools library contents, clacoto-tools guides and rules

## 1. Contents

<!-- generated:docs-toc -->
| File | Contents |
|------|----------|
| `guide/your_collection.md` | Your own collection |
| `readme.md` | clacoto-tools documentation — a map of the tools library |
| `reference/env_registry.md` | Environment variable registry |
| `tool/adb_burst.md` | adb_burst — timed screen frames for speed and launch measurements |
| `tool/adb_cdp.md` | adb_cdp — DevTools inside an Android WebView |
| `tool/adb_control.md` | adb_control — read the screen map, tap, type and manage apps |
| `tool/adb_device.md` | adb_device — screenshots and the device passport over adb |
| `tool/adb_doc.md` | adb_doc — press Save in the Android system save dialog |
| `tool/adb_emulator.md` | adb_emulator — bring up an AVD and keep it awake |
| `tool/adb_file.md` | adb_file — push, pull and find files on the device |
| `tool/adb_hardware.md` | adb_hardware — read the device facts, cut at native pixels |
| `tool/adb_log.md` | adb_log — the device log, crash buffer and application pid |
| `tool/adb_rec.md` | adb_rec — record the screen and cut the mp4 into frames |
| `tool/adb_step.md` | adb_step — one action, one measurement, one report |
| `tool/ai_face.md` | Face in a frame — match, points, pattern, look measurements and local finishing |
| `tool/ai_framework.md` | AI framework — one contract for engines, one dispatcher for their requests |
| `tool/ai_llm.md` | LLM helpers — a test substitute, a reranker client and short agent memory |
| `tool/ai_mask.md` | ai_mask — which part of the frame is ours and which must stay as-is |
| `tool/ai_provider.md` | LLM providers — model name to a strategy, settings to a local server |
| `tool/ai_think.md` | Model answer and enum grammar — cut the thinking tail, force one value |
| `tool/ai_vision.md` | Vision LLM — local models that read images |
| `tool/apk_inspect.md` | apk_inspect — read an APK's resources, binary XML and vector paths |
| `tool/browser_apple_pay.md` | browser_apple_pay — press a test Apple Pay button in Chromium |
| `tool/browser_control.md` | browser_control — the long-lived browser container and its sessions |
| `tool/browser_file.md` | browser_file — upload into a form field and take a download back |
| `tool/browser_flow.md` | browser_flow — a one-off run with redirect and network recording |
| `tool/browser_login.md` | browser_login — keep a login, check it and protect the secrets |
| `tool/browser_meet.md` | browser_meet — join a Meet tab silently and read its captions |
| `tool/browser_once.md` | browser_once — drive a browser by hand with one command |
| `tool/browser_page.md` | browser_page — ask a live page for text, a frame, changes and errors |
| `tool/browser_probe.md` | browser_probe — reconnaissance for a scenario |
| `tool/browser_proxy.md` | browser_proxy — check an exit and keep the session that proved it |
| `tool/browser_scenario.md` | browser_scenario — deterministic steps, stored runs and their trace |
| `tool/browser_scenario_net.md` | browser_scenario_net — capture what a scenario sends and receives |
| `tool/browser_tab.md` | browser_tab — work with an already open tab of live Chrome |
| `tool/browser_view.md` | browser_view — stream a live session and take input back |
| `tool/browser_wait.md` | browser_wait — wait for a sign, not for the clock |
| `tool/browser_ws.md` | browser_ws — catch the websocket address a page opens |
| `tool/cli_argparse.md` | CLI argparse — a "did you mean" hint instead of argparse's dry refusals |
| `tool/cloudflare.md` | Cloudflare — the Turnstile widget on a live page |
| `tool/comfyui_gen.md` | comfyui_gen — a batch of a person's frames through the ComfyUI API |
| `tool/comfyui_trainer.md` | Training on the ComfyUI farm — monolith base, trainer patches, idempotent start |
| `tool/crypto_primitives.md` | crypto_ — primitives outside chains: Ed25519, proof-of-work |
| `tool/data_mask.md` | data_mask — secrets out of the dump before the dump goes outside |
| `tool/dictionary_spell_check_ru.md` | Dictionary Spell Check RU — typos in prose via the system dictionary |
| `tool/docx.md` | .docx without libraries — zip, XML and printed pages |
| `tool/email_address.md` | email_address — a mail address from a name, the way people create them |
| `tool/evm_signing.md` | EVM signing without eth-libraries — keys, typed data, EIP-3009 |
| `tool/file_check.md` | Is the file intact: stub, stub-length, head swap |
| `tool/file_snap.md` | A "key→value" table snapshot and a diff against the previous visit |
| `tool/file_walk.md` | File Walk — walking the tree without service branches |
| `tool/geo_address_style.md` | geo_address_style — an address the way a person writes it |
| `tool/geo_osm_address.md` | geo_osm_address — real residential addresses near a point |
| `tool/geo_osm_dump.md` | geo_osm_dump — a whole country's addresses from an OpenStreetMap dump |
| `tool/git_conflict.md` | Git Conflict — the mechanical kinds of a merge conflict, resolved; the rest reported |
| `tool/github_pages.md` | A public HTML page on GitHub Pages |
| `tool/gnome_window.md` | gnome_window — raise a window by title on GNOME Wayland |
| `tool/google_drive.md` | Google Drive — service account, tree, previews |
| `tool/gpu_vram.md` | GPU — video memory: how much, free or not, held by whom |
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
| `tool/image_scan.md` | Scanning a screenshot — background bands, text rows, glyph extent |
| `tool/image_sheet.md` | Contact sheets — pick a base by eye from many frames or crops |
| `tool/image_svg.md` | SVG into raster of an exact size — supersampling instead of luck |
| `tool/image_tone.md` | Image Tone — the frame's per-row tint: profile and the "band" verdict |
| `tool/image_tooling.md` | Picture tone — measure background brightness and level a pack by a reference |
| `tool/image_unique.md` | Frame uniqueness — perceptual hashes and feature points |
| `tool/image_uri.md` | image_uri — a picture as a `data:` string, there and back |
| `tool/insta_profile.md` | insta_profile — an Instagram profile as a travel subject |
| `tool/jetbrains_tab.md` | jetbrains_tab — a JetBrains terminal tab by title |
| `tool/jira_confluence_api.md` | Atlassian Cloud — Jira and Confluence from the terminal |
| `tool/journal.md` | Journal of failures (`clacoto_tools/journal_/`) |
| `tool/js_check.md` | js_check — parse JavaScript the way the browser parses it |
| `tool/js_mask.md` | js_mask — JavaScript text without strings, comments and regexes |
| `tool/js_spec_ids.md` | js_spec_ids — a map of test-case ids in JavaScript specs |
| `tool/js_static.md` | js_static — run a page module on node with its static paths |
| `tool/js_test_skip.md` | js_test_skip — who hid a test, and what justifies it |
| `tool/json_out.md` | JSON out to a human — Cyrillic as letters, dates by path |
| `tool/mail_box.md` | mail_box — a disposable mailbox, its letter and the confirmation link |
| `tool/mcp_client.md` | MCP HTTP client — handshake, tools list and tools call without a library |
| `tool/media_http_card.md` | media_http_card — render a request/response card with JSON-path marks |
| `tool/media_image_sbi.md` | media_image_sbi — reverse image search without accounts |
| `tool/media_web_rpc.md` | media_web_rpc — read a browser's secrets and replay the site's RPC |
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
| `tool/page_contract.md` | page_contract — check the keys a page reads against the router's answer |
| `tool/page_slice.md` | page_slice — one answer for a list page's bounds |
| `tool/page_wire.md` | page_wire — check that a page exists in route, template and navigation |
| `tool/pdf_report.md` | pdf_report — a PDF report from a folder with artifacts: printing, previews, checks |
| `tool/pdf_tooling.md` | PDF — what to look with, what to check by, what to print with |
| `tool/person_ua.md` | Person UA — a Ukrainian first name and surname, the way they are written in orders |
| `tool/phone_country.md` | phone_country — a phone number to its canon and operator code |
| `tool/proc_mem.md` | The machine's memory — from `/proc` without parsing the columns of `free` |
| `tool/qdrant.md` | Qdrant store — save documents, search hybrid, remove by metadata |
| `tool/round.md` | Rounds and visits — do once in N seconds while the shift runs |
| `tool/setting_state.md` | JSON state over `setting_`: defaults poured in, `dynamic=1` remembers |
| `tool/slack_alerts.md` | slack_alerts — summarize an alert channel and render a Slack dump |
| `tool/slack_session.md` | slack_session — a Slack session from the browser profile, replayed from Python |
| `tool/socketio_chat.md` | socketio_chat — a socket.io 2 chat over text frames, without a browser |
| `tool/sql_align.md` | Reconciling column lists in code (sql_align) |
| `tool/sql_split.md` | A SQL file into statements (`clacoto_tools/sql_/sql_split.py`) |
| `tool/ssh_fleet.md` | SSH Fleet — several machines at once and a file onto a target |
| `tool/systemd_status.md` | systemd — a unit's state and a journal without a human's eyes |
| `tool/telegram_ask.md` | telegram_ask — talk to a bot from a live account |
| `tool/telegram_members.md` | telegram_members — a Telegram account session and channel subscriber numbers |
| `tool/telegram_public.md` | telegram_public — public Telegram previews without a token |
| `tool/telegram_stars.md` | telegram_stars — bot payments in Telegram Stars |
| `tool/tests_panel.md` | The panel suite's harness (`clacoto_tools/tests_/`) |
| `tool/tests_sandbox.md` | The test sandbox — a pytest run lands in an OS sandbox, the real home is read-only |
| `tool/text_charset.md` | Project alphabet — Cyrillic only in comments, no foreign letters |
| `tool/text_cyrillic.md` | Text Cyrillic — does a string contain a Cyrillic character |
| `tool/text_emoji.md` | Text Emoji — emoji into one form after a foreign parse |
| `tool/text_grammar.md` | Grammar and spelling check — LanguageTool findings, fixes only in visible text |
| `tool/text_humanize.md` | text_humanize — a report's AI text in living language, with a local model |
| `tool/text_prose.md` | Repository prose — docstrings, comments, markdown and page text as addressed rows |
| `tool/text_short.md` | Bounded text — one line with an ellipsis, or whole lines up to a limit |
| `tool/tiktok_profile.md` | tiktok_profile — TikTok handles, cards and people search without a login |
| `tool/tmux_panes.md` | tmux_panes — tmux panes from the outside |
| `tool/translate.md` | Translation proofreading — spelling, false friends, meaning |
| `tool/useragent_profiles.md` | useragent_profiles — browser profiles, not a list of strings |
| `tool/uvicorn_dev.md` | The panel's edit cycle: restart, health, query — in this order |
| `tool/uvicorn_mirror.md` | A copy of the panel's page as a full-fledged origin: the body is its own, everything else is a proxy |
| `tool/uvicorn_panel.md` | A client of a running panel: logged in, checked, re-logged in by itself |
| `tool/uvicorn_sweep.md` | uvicorn_sweep — walk the panel's pages and find the dead ones |
| `tool/video.md` | video_ — a video as material: frames and faces |
| `tool/web_deck.md` | web_deck — check every slide of a deck |
| `tool/web_drive.md` | web_drive — run JavaScript on a live page and read the result |
| `tool/web_fill.md` | web_fill — is a marketplace live or frozen, by its goods |
| `tool/web_gallery.md` | web_gallery — full-size photos from an ordinary gallery page |
| `tool/web_grab.md` | web_grab — download a batch of links as honest files |
| `tool/web_hackmd.md` | web_hackmd — save a whole HackMD book as markdown |
| `tool/web_insta.md` | web_insta — list and download Instagram media without a browser |
| `tool/web_links.md` | web_links — a live check of every external link |
| `tool/web_menu.md` | web_menu — the site's sections from its navigation |
| `tool/web_peek.md` | web_peek — the raw answer of a live page, without a browser |
| `tool/web_probe.md` | web_probe — numbers from a page without a screenshot |
| `tool/web_shot.md` | web_shot — render a page or a served directory into PNG |
| `tool/web_signup_flow.md` | web_signup_flow — a wall, a registration, a letter, a login and a ledger |
| `tool/web_state.md` | web_state — ask a live panel for one field of its answer |
| `tool/web_unit.md` | web_unit — test a page's inline script on node with DOM stubs |
| `tool/web_watch.md` | web_watch — what the page's scripts changed, and whether it is visible |
| `tool/whatsapp_send.md` | whatsapp_send — write to a client as the number's owner, through a draft |
| `tool/worker_shift.md` | Worker shift — one recurring job per installation that does not double |
| `tool/x11_display.md` | x11_display — find the machine's X11 session for a headed browser |
| `tool/x402_serve.md` | x402 — a paid 402-challenge onto FastAPI routes |
<!-- /generated:docs-toc -->

## 2. Public face and package

The core may only rely on the frozen interface in `clacoto_tools/api.py`:

- `CLACOTO_TOOLS_API_MAJOR` is the interface major version;
- `CLACOTO_TOOLS_API_NAMES` is the sorted unique `module:entry` addresses the core may import;
- `CLACOTO_TOOLS_API_MODULES` is the sorted unique modules that make up the face.

The face grows only inside one major version: new names may be added while both tuples stay sorted and unique, and existing names and modules are not removed or renamed without a major bump. `clacoto_tools/tests_/tests_face_test.py` checks the face against its baseline. `clacoto_tools/path.py` keeps the root helpers under the same public names, including `clacoto_path_bootstrap` and `clacoto_path_root`.

The runtime floor is `Pillow`, `numpy`, `cryptography` and `pycryptodome`; each extra lists its dependencies in `pyproject.toml`. There is no `setup.py`, no `requirements*.txt` and no import-path shim: a checkout and an installed wheel both expose the regular `clacoto_tools` package.

Clacoto discovers collections only through the `clacoto.collections` entry-point group; `clacoto-tools` is registered as `clacoto-tools = "clacoto_tools"`. A collection with the same layout follows `guide/your_collection.md`.

`clacoto-tools` follows semantic versioning for its public face: a patch keeps the face and behaviour, a minor adds tools, face entries or optional extras, and a major changes the face or the import package name. The core pins the distribution as `clacoto-tools>=1.0,<2` and talks to it only through `clacoto_tools.api`; the tools package has no dependency on the core and never imports `clacoto`. The `clacoto` package remains the core's package only.

Imports use `clacoto_tools.<pkg>` instead of `clacoto.<pkg>`: `from clacoto_tools.config_ import config_env`, `import clacoto_tools.web_.web_shot`, `import clacoto_tools.path`, `import clacoto_tools.api` and `clacoto.tests_.tests_isolation` becomes `clacoto_tools.tests_.tests_isolation`. After migration the checkout works with `pip install -e ".[tools]"` and `pytest` from the repository root, without `sitecustomize.py`, a root `conftest.py` or a `PYTHONPATH` hook.
