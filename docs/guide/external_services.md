# External services and device tools — HTTP, browsers, documents and phones

> The universal tools that talk to outside services and devices: Cronicle logs, HTTP cards
> and heartbeats, translation, a microphone, adb phones, web pages, PDF, APK and the browser
> service. Each has its own tool page; this page keeps the cross-tool rules and the boundary
> between neighbors.

Search: external services universal tools, adb phone automation, browser service boundary, pdf apk web tools, http heartbeat and translate

<!-- pattern_lint: allow required — a catalogue of services, not a step-by-step job: each linked page carries its own commands and failure steps. -->

## 1. Cronicle and HTTP

* `cronicle_` — the Cronicle scheduler from the disk side. `cronicle_log_prune` removes
  daily-rotation archives older than N days; Cronicle itself never removes them, so hundreds
  of files pile up. `cronicle_log_sizes` and `cronicle_log_report` show both piles. It does
  not touch the run history: Cronicle cleans that by `job_data_expire_days`, and its size in
  the report is the only way to see whether that setting arrived. The directory is a parameter.
* `http_` — a foreign site without a browser. `http_shot` renders an API request → response card
  in PNG for a ticket (secrets masked, long keys folded; CLI
  `python3 -m clacoto_tools.http_.http_shot`). `http_heartbeat_*` keeps an already obtained
  session alive with a hit on a timer: **one** long-lived client for all sessions, cookie per
  request ([http_heartbeat.md](../../clacoto-tools/docs/tool/http_heartbeat.md)).
  `http_pool_client` is a one-off client over a shared pool where a call has its own cookies:
  `async with http_pool_client(timeout=…) as client`, with `http_pool_transport` under it. The
  client is built here, not by the caller, and **it is not closed**: one built by hand rides to
  `aclose()`, which is the shared transport's `aclose()` — a measurement of 5 requests to one
  address gave 5 new TCP handshakes instead of one.

## 2. Translation, microphone and adb

* `translate_/translate_engine` — `translate_text` is machine translation over Google
  Translate, minding the 5000-character limit and network errors. The former
  `translator_/translator_.py` was consolidated into the `translate_` namespace.
* `microphone` — sound capture.
* `adb_` — an Android device via adb. To look: `adb_devices`, `adb_capture` (a shot right away
  as RGB-JPEG), `adb_screen_size`, `adb_screen_describe`
  ([adb_device.md](../../clacoto-tools/docs/tool/adb_device.md)). To control: `adb_ui` (a
  screen map with coordinates), `adb_input` (taps, gestures, input), `adb_app` (what is open,
  launch, pulling an APK to the machine — base and splits, `adb_app_pull_apk`; the data reset
  `adb_app_clear` only with `confirm=True`, for the WebView HTTP cache after reinstalling an
  APK, never on a user's phone), `adb_log` (journal and crashes)
  ([adb_control.md](../../clacoto-tools/docs/tool/adb_control.md)). A step with a check —
  `adb_step`; measurement and comparison — `adb_state`; a cutout at natural size — `adb_crop`
  ([adb_step.md](../../clacoto-tools/docs/tool/adb_step.md)). An emulator without a phone —
  `adb_emu` ([adb_emulator.md](../../clacoto-tools/docs/tool/adb_emulator.md)). WebView content
  from the inside — `adb_cdp` over `adb_ws` (restarting the app and waiting for DevTools —
  `adb_cdp_restart`). Files on the device — `adb_file`; the system save dialog — `adb_doc`; a
  burst of shots — `adb_burst`; screen video — `adb_rec`, with `adb_rec_sheet` and
  `adb_rec_compare` ([adb_rec.md](../../clacoto-tools/docs/tool/adb_rec.md)). Every module has
  its own CLI, for example `python3 -m clacoto_tools.adb_.adb_ui map`.

## 3. Web, PDF and APK

* `web_` — rendering web pages outside the browser: `web_shot_capture` (headless Chrome
  screenshot: serves local HTML itself, waits for CSS transitions, opens a state by
  `inject_js`, cuts a long frame by `crop`), `web_shot_serve` (serve a directory for the
  duration of a block), `web_probe` / `web_probe_rects` (the page answers with numbers via
  `--dump-dom`: the probe's JSON in a hidden `<pre>`, selectors → `getBoundingClientRect`,
  seeding `localStorage` before the page's scripts), `web_drive_eval` (the page under control
  via CDP: JS with `await`, waits, reading `localStorage`, collecting the console, feeding a
  file via DataTransfer, a screenshot), `web_unit_run` (the page's inline `<script>` as a unit
  on node with DOM/FileReader/Image stubs). CLIs: `python3 -m clacoto_tools.web_.web_shot`,
  `web_probe`, `web_drive`, `web_unit`; pitfalls:
  [web_shot.md](../../clacoto-tools/docs/tool/web_shot.md).
* `pdf_` — `pdf_info` (passport), `pdf_text`, `pdf_render`, `pdf_diff` (comparison against a
  reference, windows with the `"page"` key), `pdf_diff_multi` (a sheet and a bundle of zones
  in one render), `pdf_whiteout`, `pdf_print_html` (headless Chrome), `pdf_fonts_extract`
  (embedded fonts by bytes), `pdf_spans_get` (words with coordinates in mm, size accounting
  for scale), `pdf_xobject_get` (pictures with their places via a stream walk with CTM),
  `pdf_build_toc` (TOC page numbers in two passes, the search text from the TOC's own lines),
  `pdf_contact_sheet` (pages as a grid into one PNG). CLIs: `python3 -m
  clacoto_tools.pdf_.pdf_`, `pdf_spans`, `pdf_xobject`, `pdf_toc`, `pdf_sheet`;
  [pdf_tooling.md](../../clacoto-tools/docs/tool/pdf_tooling.md).
* `apk_` — an APK on the machine, without a phone: `apk_entries`, `apk_dump` (resources and
  themes table, configuration filter), `apk_xml` (binary AXML into a readable tree),
  `apk_pathdata` (geometry of vector icons), `apk_extract` (files outward, webp → png). It
  finds `aapt2` from the SDK itself. The chain: pull — `adb_app_pull_apk`, scale a vector —
  `image_svg_render`. CLI: `python3 -m clacoto_tools.apk_.apk_`;
  [apk_inspect.md](../../clacoto-tools/docs/tool/apk_inspect.md).

## 4. The browser service and the boundary

`browser_` is **a whole service, not a set of functions**: Chromium with sessions-as-contexts
(`browser_pool`), its HTTP handles in one router (`browser_router`), a live window, action
recording and an inspector. Scenarios — `browser_scenario*` (editing a foreign scenario with
point operations — `browser_scenario_edit`; parsing a run with one command —
`browser_scenario_trace`), questions to a live page — `browser_read`, `browser_capture`,
`browser_watch`, `browser_console`, `browser_cookie`, `browser_file`, `browser_wait`. The
project connects the pool and the router; see
[browser_control.md](../../clacoto-tools/docs/tool/browser_control.md),
[browser_scenario.md](../../clacoto-tools/docs/tool/browser_scenario.md) and
[browser_page.md](../../clacoto-tools/docs/tool/browser_page.md). A one-off action by hand:
`python3 -m clacoto_tools.browser.browser read <url>`. Form entry and PNG of several pages in
one command (credentials by env key names, clicks after entry, arrows on elements by selector
`--mark`, a frame by element `--crop`, PII under frosted glass `--blur` with a report
`pii-report.md` whose values show only a prefix ≤ 10 characters) — `browser_login_shots`.

**The boundary with the neighbors:** a one-off frame or page probe without a session — `web_`;
keeping an already obtained session without a browser — `http_`.

## 5. What to read nearby

| Question | File |
|---|---|
| The universal tools topic map | [universal_tools.md](universal_tools.md) |
| One-off code in a project | [project_runtime.md](project_runtime.md) |
| Containers and services | [project_containers.md](project_containers.md) |
