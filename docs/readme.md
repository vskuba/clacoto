# Docs Common — universal rules for all projects

> Here lies the documentation **without a tie to a specific project**: rules that
> apply the same across all repositories. Everything containing table names, ports,
> containers, routes and other details of one installation lives in the project's own `.claude/docs/`.
>
> **The only source is `.clacoto/core/docs/`.** The folder lives in the common submodule and
> is connected into the project with a symlink `.claude/docs-common -> ../clacoto/docs`. An edit
> is made here once and arrives in all projects with a submodule update; there are no longer
> copies that diverge.
>
> **Universal tools documentation lives in its own repository.** The universal packages are
> shipped as the separate `clacoto-tools` distribution and maintained in
> <https://github.com/vskuba/clacoto-tools>; its README is the upstream reference for the
> package inventory, installation and compatibility contract. This index covers the topics
> that remain in the base repository.

## How to separate `docs-common/` and `docs/`

| | `.claude/docs-common/` | `.claude/docs/` |
|--|------------------------|-----------------|
| What it describes | a rule, a principle, a pattern | how it is implemented here |
| Example | "the schema lives in one migration file" | "the schema is `migrations/20260101000000_initial_schema.sql`" |
| Example | "a page is registered in the menu map" | "append the URL to `groupMap` in `base.html`" |
| Portability | copied into a new project as is | has no meaning outside the project |

A practical test: **if a file cannot be copied into an empty new project without edits —
it is not for `docs-common/`.** Specifics are replaced with a role: not `migrations/20260101000000_initial_schema.sql`,
but "the single DDL file"; not `uvicorn`, but "the application container".

## How to edit

1. The edit is made **in `.clacoto/core/docs/`** — that is the source.
2. The commit goes to the `clacoto` repository, not into the project.
3. In projects that need a fresh version, the submodule pointer is moved:
   `git submodule update --remote Clacoto` and a commit of the new pointer.

The reverse rule looks the same: **editing a file through the symlink from the project means editing
the common repository.** The changes will be seen by everyone, which is why project specifics do not get
here (the portability test above).

⚠️ Copies of this folder must not be set up in projects. It already happened: before the move `code_rules.md`
diverged between projects by 67 lines — an edit was made in one and not carried over, and in a
month that was two different documents with one name.

## Contents

<!-- generated:docs-toc -->
| File | Contents |
|------|----------|
| `ai_mask.md` | ai_mask — which part of the frame is ours and which must stay as-is |
| `alias_registry.md` | Deprecated alias registry |
| `api_rules.md` | API Rules — the endpoint contract |
| `apk_inspect.md` | APK on the machine: what is inside, without touching the phone |
| `atlassian_api.md` | Atlassian Cloud — Jira and Confluence from the terminal |
| `auth_rules.md` | Auth Rules — authentication, roles, permissions |
| `backup_rules.md` | Backup Rules — seed and backup |
| `browser_apple_pay.md` | Apple Pay emulation — `clacoto_tools/browser/browser_apple_pay.py` |
| `browser_control.md` | Browser Control — a browser as a separate long-lived service |
| `browser_flow.md` | Browser flow — a one-off run with redirect and network recording |
| `browser_page.md` | Browser Page — what you can ask an open page |
| `browser_probe.md` | Browser probe — page reconnaissance for a scenario |
| `browser_proxy.md` | Exit for the browser: check and not let go |
| `browser_scenario.md` | Browser Scenario — a scenario over a page and its run |
| `clacoto.md` | clacoto — the common layer of libraries for all projects |
| `claude/hook/claude_hook.md` | Claude Hook — the Claude Code hook contract in one place for all gates |
| `claude/hook/claude_hook_gate.md` | Claude Gate — the interruption policy: valve, budget, memory |
| `claude/hook/claude_hook_gate_code_review.md` | The code-review gate after an edit — the code is cut across three files, compare with the rules |
| `claude/hook/claude_hook_gate_deploy.md` | The deploy gate — do not let a deploy command through with unpassed checks |
| `claude/hook/claude_hook_gate_find_first.md` | claude_hook_gate_find_first — search first, or no code |
| `claude/hook/claude_hook_gate_loop.md` | Creation hook — offer matured tools and create project tools directly |
| `claude/hook/claude_hook_gate_shared_tmp.md` | The shared-temp gate — a delete that sweeps another session's live roots out of `/tmp` is refused |
| `claude/hook/claude_hook_gate_stray_file.md` | The stray-file gate — temp output belongs in /tmp |
| `claude/hook/claude_hook_gate_test_sandbox.md` | The test-sandbox gate — a pytest run that does not go through the sandbox is held |
| `claude/hook/claude_hook_gate_tool_exists_check.md` | The code-writing gate — first look whether this is already in the common layer |
| `claude/hook/claude_hook_gate_tool_shadow.md` | claude_hook_gate_tool_shadow — the hidden twin of a same-named file |
| `claude/hook/readme.md` | Gates — what stands in the agent's path |
| `claude_plugin_ext.md` | Extension points: how a harness is mixed into Clacoto |
| `claude_session_switch.md` | Claude Code sessions panel — graduated to an extension plugin |
| `cli_argparse.md` | CLI argparse — a "did you mean" hint instead of argparse's dry refusals |
| `cloudflare.md` | Cloudflare — the Turnstile widget on a live page |
| `code_cyrillic.md` | Cyrillic in code names: find it without confusing it with comments and strings |
| `code_dead.md` | Tool dead — names that are defined but nobody reads them |
| `code_import.md` | Tool import — imports that nobody in the file reads |
| `code_map.md` | Code map — graduated to an extension plugin |
| `code_overengineering.md` | Tool overengineering — wrapping that outlived its reason |
| `code_pattern.md` | Code patterns — graduated to an extension plugin |
| `code_rules.md` | Code Rules — naming, placement, splitting, docstringing |
| `code_unbound.md` | A variable read before assignment: `UnboundLocalError` before a run |
| `comfyui_gen.md` | comfyui_gen — a batch of a person's frames through the ComfyUI API |
| `comfyui_trainer.md` | Training and generation on the ComfyUI farm: monolith base, trainer patches, idempotent start |
| `crypto_primitives.md` | crypto_ — primitives outside chains: Ed25519, proof-of-work |
| `css_check.md` | CSS check — graduated to an extension plugin |
| `data_mask.md` | data_mask — secrets out of the dump before the dump goes outside |
| `database_rules.md` | Database Rules — schema, migrations, prod safety |
| `datetime_rules.md` | Datetime Rules — time and time zones |
| `db_sync.md` | Db sync — database comparison, migration rehearsal, SQL building |
| `deploy_integrate.md` | Deploy Integrate — the integration loop in one command |
| `deploy_precheck.md` | Deploy Precheck — twenty-eight checks of what leaves for prod |
| `deploy_rules.md` | Deploy Rules — Blue-Green deploy |
| `deploy_sha.md` | Static deploy to surge and the hash check |
| `dictionary_spell_check_ru.md` | Dictionary Spell Check RU — typos in prose via the system dictionary |
| `docs_blocks.md` | Docs Blocks — generated tables inside markdown pages |
| `docs_rules.md` | Docs Rules — documentation format |
| `docx.md` | .docx without libraries — zip, XML and printed pages |
| `ecosystem.md` | The Clacoto ecosystem: the base layer and its extensions |
| `email_address.md` | Email address — a mail address from a name, the way people create them |
| `english_style.md` | English style: docstrings, messages, and documentation |
| `env_config_rules.md` | Env & Config Rules — environment, secrets, settings |
| `env_registry.md` | Environment variable registry |
| `evm_signing.md` | EVM signing without eth-libraries (`evm_keys`, `evm_typed`, `evm_eip3009`) |
| `file_check.md` | Is the file intact: stub, stub-length, head swap |
| `file_snap.md` | A "key→value" table snapshot and a diff against the previous visit |
| `file_walk.md` | File Walk — walking the tree without service branches |
| `font_tooling.md` | Font tooling — graduated to an extension plugin |
| `frontend_check_rules.md` | Frontend Check Rules — acceptance of an interface written blind |
| `frontend_rules.md` | Frontend Rules — server-side rendering of the admin panel |
| `geo_address_style.md` | geo_address_style — an address the way a person writes it |
| `geo_osm_address.md` | geo_osm_address — real residential addresses near a point |
| `geo_osm_dump.md` | geo_osm_dump — a whole country's addresses from an OpenStreetMap dump |
| `getting_started.md` | Where to start — clacoto in your project |
| `git_conflict.md` | Git Conflict — the mechanical kinds of a merge conflict, resolved; the rest reported |
| `github_pages.md` | A public HTML page on GitHub Pages |
| `google_drive.md` | Reading Google Drive: service account, tree, previews |
| `gpu_vram.md` | GPU — video memory: how much, free or not, held by whom |
| `hook_pattern.md` | Hook pattern: the one shape of a Claude Code hook (`code_lint`, profile `hook`) |
| `html_translate.md` | html_translate — graduated to an extension plugin |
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
| `llm_rules.md` | LLM Rules — routing, fallback, parallelism |
| `mobile_control.md` | Mobile control — driving the phone from code |
| `mobile_device.md` | Mobile device — how to look at the phone and what it takes |
| `mobile_emulator.md` | Mobile emulator — a device without a phone |
| `mobile_hardware.md` | Mobile hardware — the iron is read from the device, not memorized |
| `mobile_rec.md` | Phone video screen: `screenrecord` with an action in the middle of the recording and frame dissection |
| `mobile_steps.md` | Mobile steps — a step with a check instead of an action by feel |
| `mysql_remote.md` | Mysql remote — a one-off query to the production database |
| `mysql_repository.md` | Mysql repository — base class to find one or many table rows by criteria |
| `naming_rules.md` | Naming rules: the trailing underscore on layer packages |
| `net_port.md` | The port as a subject: is it free, and wait until it is taken |
| `net_ptr.md` | PTR census: the neighborhood's reverse zone as the hoster's machine map |
| `net_serve.md` | Serve a directory in the background and clean up after yourself |
| `net_sockets.md` | Machine sockets: who holds them and where they lead |
| `net_sub.md` | Subdomain probe: a live host versus the wildcard-DNS phantom |
| `net_who.md` | net_who — who hosts: DNS records, authoritative answer, IP owner, and dates |
| `net_wireguard.md` | WireGuard for a single process — `clacoto_tools/net_/net_wireguard.py` |
| `new_project.md` | New Project — the skeleton of a new project |
| `observability_rules.md` | Observability Rules — the execution trace |
| `opensearch.md` | OpenSearch logs — the CLI output contract: an empty agg and the env in watch |
| `osint.md` | OSINT traces: the CT log, the answer's flavor, the archive, keys, storefronts, twins, Wikipedia |
| `outcome_pattern.md` | Outcome Pattern — the record shape of a learned search outcome |
| `page_slice.md` | Page slice — a list page in one answer |
| `panel.md` | The panel skeleton (`dashboard/src/panel/`) |
| `pdf_report.md` | pdf_report — a PDF report from a folder with artifacts: printing, previews, checks |
| `pdf_tooling.md` | PDF — what to look with, what to check by, what to print with |
| `person_ua.md` | Person UA — a Ukrainian first name and surname, the way they are written in orders |
| `plugin.md` | Clacoto as a Claude Code plugin |
| `proc_mem.md` | The machine's memory — from `/proc` without parsing the columns of `free` |
| `project_probe_ssh.md` | Project probe ssh — domain code inside the prod container |
| `project_runtime.md` | Project runtime — what to run code with in a project and what to ask its database with |
| `project_submodule.md` | The Clacoto pointer: state and bump without stealing someone else's line |
| `project_test.md` | The project's suite in one line: the same interpreter as the panel's |
| `project_tools.md` | Project tools: `cct` on top of clacoto |
| `readme.md` | Docs Common — universal rules for all projects |
| `rest_probe.md` | Recon of a foreign API (`http_rest`, `http_watch`, `mcp_client`) |
| `retrospective.md` | Retrospective — a tools review after a task |
| `round.md` | Rounds and visits — `clacoto_tools/round_/`: do once in N seconds while the shift runs |
| `search_memory.md` | Search Memory — how a search learns its outcome |
| `setting_state.md` | JSON state over `setting_`: defaults poured in, `dynamic=1` remembers |
| `socketio.md` | socket.io 2 without a browser: the site's chat by text frames |
| `sql_align.md` | Reconciling column lists in code (sql_align) |
| `sql_split.md` | A SQL file into statements (`clacoto_tools/sql_/sql_split.py`) |
| `ssh_fleet.md` | SSH Fleet — several machines at once and a file onto a target |
| `systemd_status.md` | systemd — a unit's state and a journal without a human's eyes |
| `telegram.md` | telegram_ — subscribers of channels with an open number |
| `telegram_public.md` | Public telegram previews: a channel's feed without a token |
| `telegram_stars.md` | Telegram Stars: payment in a bot with stars |
| `testing_rules.md` | Testing Rules — a check after implementation |
| `tests_panel.md` | The panel suite's harness (`clacoto_tools/tests_/`) |
| `tests_sandbox.md` | The test sandbox — a pytest run lands in an OS sandbox, the real home is read-only |
| `text_charset.md` | The project's alphabet (text_charset) |
| `text_cyrillic.md` | Text: Cyrillic (text_cyrillic) |
| `text_emoji.md` | Text Emoji — emoji into one form after a foreign parse |
| `text_humanize.md` | text_humanize — a report's AI text in living language, with a local model |
| `tiktok.md` | tiktok_ — TikTok without a login |
| `tool_cost.md` | Tool Cost — how long the agent would have taken to make a tool itself |
| `tool_find.md` | Tool Find — find a tool by intent, not by memory |
| `tool_pattern.md` | Tool pattern: the one shape of a module tool (`code_lint`) |
| `tool_report.md` | Tool Report — the statistics engine in the base; the HTML page in clacoto-dashboard |
| `tool_rules.md` | Tool Rules — auto-discoverable tools for an LLM |
| `tool_typo.md` | Tool Typo — traces of a botched edit in prose, before a commit |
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
<!-- /generated:docs-toc -->

## Dependencies

The libraries of common modules are declared next to them, and are not guessed in a project:

```bash
pip install -r .clacoto/core/requirements.txt          # base dependency: clacoto-tools floor + httpx
pip install -r .clacoto/core/requirements-tools.txt    # clacoto-tools[tools]: agent tools (dotenv, http, mysql, pytest…) without torch
pip install -r .clacoto/core/requirements-vision.txt   # clacoto-tools[vision]: vision through ai_vision (pydantic-ai)
pip install -r .clacoto/core/requirements-doc.txt      # clacoto-tools[doc]: documents: pdf_ and font_
```

The universal tools and their runtime floor (Pillow, numpy, cryptography, pycryptodome) come from
the `clacoto-tools` distribution; the base requirements add `httpx>=0.28` for core. The extras
are `clacoto-tools` extras, not separate base packages.

The project must install nothing by hand: `.clacoto/core/src/clacoto/project/bin/cct_setup`
sets up the project's `.venv` and puts `requirements-tools.txt` into it itself
(`docs/project_tools.md`, §0). In the project's application requirements — still
one line `-r .clacoto/core/requirements.txt`: then the venv installs the tools dependency
together with the common modules' dependencies, and does not top the packages up in a separate
session; the needed extra the project tops up with its own line.

The split exists for one reason: `adb_` works without the LLM stack, and a screen measurement
must not drag either `pydantic-ai` or PDF parsing. The halves connect their own lazily, inside
functions, therefore **importing a module does not check dependencies** — a function call
falls, not the `import`.

## The rules of this folder itself

1. **One file — one topic.** The guide is ~200 lines; more — a signal to split.
2. **Names** — lowercase snake_case, the `_rules` suffix for rule files.
3. **No secrets and no hosts.** Neither passwords, nor domains, nor IP — even in examples.
4. **Code examples are generalized.** `<entity>`, `<domain>`, `<namespace>` instead of real names.
5. **A rule is added when you stepped on a rake twice.** Speculative best practices
   without a debugging history are not needed in this folder.
