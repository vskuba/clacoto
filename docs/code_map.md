# Code → diagram (`src/clacoto/code_/map`)

A tool against "vibe-code": a human does not read the code, but looks at **what the code does** —
which foreign systems it calls, which data it writes and who reads it later, where it throws an exception
and where it drops a check's result. There are no functions on the diagram: own calls are expanded in place,
only actions over entities come out outward. Any language — through tree-sitter.

## Command: `code-map <folder>`

```bash
code-map processors/Payco                # → ~/code-maps/Payco/index.html (the path — as the last line)
code-map processors/Payco --no-describe  # without model descriptions: in a second, signatures from the code
code-map a/ b/ --out /tmp/map --title App
```

In Claude Code — `/code-map <folder>`: builds, publishes `artifact.html` as an artifact and sends
the link (skill `skills/code-map/SKILL.md`). The command — `skills/code-map/code-map`, links to it and
to the skill stand in `~/.local/bin/code-map` and `~/.claude/skills/code-map`; on a new machine:

```bash
# from the project root; the symlink's target is absolute, otherwise the link looks into nowhere
ln -sfn "$PWD/.clacoto/core/skills/code-map/code-map" ~/.local/bin/code-map
ln -sfn "$PWD/.clacoto/core/skills/code-map" ~/.claude/skills/code-map
```

⚠ The time — almost all of it on the descriptions: a new folder — minutes (the local model, ~15 s per function, two
at a time), the build itself — under a second (Payco, 30 files: 0.8 s). Descriptions are cached by the function's
text: after edits the model is called only for the changed ones. The default directory —
`CODE_MAP_HOME` (`~/code-maps`).

What is in the directory: `index.html` — the page (Mermaid with a CDN); `artifact.html` — the same without
`<html>/<head>` for a claude.ai artifact; `model.json` — scenarios, steps, keys, finds. One tab "What it
does" is visible (`CODE_MAP_RENDER_TABS`); the other views
(`CODE_MAP_RENDER_VIEWS`: sequence, classes, call graph) are not built while they are not in the
shown ones.

## Pipeline

| step | module | what it does |
|-----|--------|-----------|
| facts | `code_map_parse` | tree-sitter → functions, calls (is the result dropped), keys `x['k']`, throws, returns, conditions (`else`, `elif`, `case` — each its own); constants, ancestors (`extends`) and class namespaces |
| model | `code_map_model` | entry points → scenarios; own calls expanded; steps: `external`, `db`, `queue`, `key`, `throw`, `drop` |
| checks | `code_map_check` | `drop` (crit), `unsafe` (minor), `escape` (minor) |
| pictures | `code_map_render` | Mermaid: data passing, overview, a ribbon per scenario; the HTML page |

A language — one line `CODE_MAP_PARSE_LANGS`: which tree-sitter node types mean "function",
"call", "throw"… Now: PHP, Python, JavaScript, TypeScript. A new language — a new line,
the model and the checks do not change.

## Three views

1. **Data passing** (file `data.mmd`, not shown on the page) — writers → key → readers. Only the keys one scenario
   writes while another reads (`extra['payco_session_token']`: the deposit writes, the status poll reads).
2. **Overview** — each entry and the foreign systems, storage, queue it talks with. A scenario's color —
   its worst find.
3. **Scenario ribbon** — actions in execution order (arguments before the call), conditions —
   `opt` blocks, finds — a red/orange rectangle with an explanation.

## File tree — where the code lies

On the page's left — all parsed files as a tree (`code_map_render_tree`): folders
collapse, a file shows the number of its actions and the point of its worst find, files without actions are gray.
A click on a file — a card: scenarios through the file (links to their ribbons), actions with lines,
finds, functions; scenario ribbons with this file are highlighted, the rest are dimmed. A line —
an "open in IDE" link to the built-in JetBrains server `localhost:63342/api/file?file=…&line=…`
(works when PyCharm/PhpStorm is running; the first time the IDE will ask permission). The cards' data
travels into the page as JSON in `#code-map-data` — the same model as in `model.json`.

## The essence in plain words (`code_map_describe`)

The device of the code the parse knows, the meaning — no: it sees `$requestData['checksum'] = …`, while a human needs
"gathers data for a request to the provider". The meaning is written by a local model: per function — the essence
in one phrase, what it takes, what it gives, and up to 7 steps in words; from the functions' essences — the file's essence, from
files — the folder's essence and the whole code's. The model also receives the **function's place in the system** (file, class, who calls
it, whom it calls, scenarios): without a goal the essence cannot be understood.

Harnessing so the picture does not lie (research of 02.12 — subagent answers: models describe intention,
not behavior; checking mechanically):
- a step is obliged to reference lines, the lines must lie inside the function — otherwise the step is dropped;
- the step's kind — from a closed list; then **comparison with the parse's facts** (`code_map_plain_align`):
  "saves to the database" without a write to storage on those lines → writing data, "calls an external
  system" without a trip outward → passing work;
- the model's text is marked on the page ("the description was written by a model from the code — checked against the lines"), and
  the parse's finds stay nearby: on 02.12 the model wrote "checks the authenticity of the answers", although
  the check's result is dropped — that is what the `drop` find shows.

The cache — by the hash of the function's text with context and the prompt version (`~/.cache/code_map/describe.json`):
Payco first time ~11 min (55 functions, ~15 s each, 2 threads), again — under a second. In the CLI
it is on by default, `--no-describe` — without a model (diagrams by the parse's facts); in `code_map()` —
off (tests do not call a model).


## Vertical scrolling only

The page scrolls only down (a request of 03.12): a function's steps — as a column, a file's functions and a folder's paths —
one under another (`direction TB`), nodes wrap their text at 320 px. When rendering, the diagram is fitted to the
column (`fit` in the script): the scale is no more than 1.15 (larger — a bloated font), the missing width is made up by
the sheet itself (`viewBox` wider), and the function/path frames stretch across its whole width; wider than the column — it shrinks.

## Finds — on the steps themselves

A parse find lands on the semantic step whose lines it falls into (`_code_map_render_mark`):
the step is highlighted by the level's color, in the decoding — "⚠ defect: …". On Payco this way the step "checks the notification's
signature" burns red: the model described the intention, the parse showed that the check's result is dropped.
That is the tool's whole point — the error is visible on the picture, not in a table under it.

## Icons and legend

The tree — SVG icons (folder open/closed, file, class, function, entry function); a file
expands to its classes and functions. On the diagrams a step's kind — Mermaid's **shape** and color: a foreign
system — a hexagon, storage — a cylinder, queue — a capsule, reading/writing data —
parallelograms, an exception — a flag, a check — an elongated yellow hexagon (not a rhombus: a rhombus grows from the text in all directions), a dropped check — a red rectangle, a table —
a double frame, functions — rounded (a foreign file — gray dashed). The shape table is one for the diagrams and
the legend — `CODE_MAP_RENDER_TREE_SHAPES`. The legend — a button at the right edge, a panel slides out (Esc).
⚠ There are no emoji signs: without a colored emoji font (as on the development machine, 02.12) they are squares.

## Tabs and the main block

Above the main block — tabs by diagram view; the block is always open and shows what is selected in the tree
(by default — the whole code):

| tab | what | builds |
|---------|-----|--------|
| What it does | for a file — functions by steps; for a folder — its parts as blocks with their essence and the links between them | `code_map_render_file` / `code_map_render_dir_blocks` |
| Flowchart | one function: steps, conditions — rhombuses "yes"/"no", an exception cuts the branch off; a function — by buttons | `code_map_render_flowchart` |
| Sequence | scenarios through the selection — message exchange; a scenario — by buttons | `code_map_render_flow` |
| Classes | classes with methods (+/−) and "calls"; over 8 — only the related, the rest as a note | `code_map_render_classes` |
| Call graph | functions grouped by files and who calls whom (×N) | `code_map_render_calls` |

The main block — three columns: **left** the list inside the selection (for a file — the class and functions, on
"Sequence" — the scenarios; for a folder there is no left column — its logic is one for all files), **center** the selection's logic (for a function on
"Content" — its steps as a column top-down, on the "Flowchart" — the flowchart), **right** —
the decoding of the element you clicked in the diagram (by default — the chosen function or a summary).
On a narrow screen the columns stack one under another.

Each diagram travels into the page as a pair `{text, meta}`: `meta` — the decoding of the vertices (`_meta`: what it is,
kind, file and line, details, transitions). A click on a vertex — the decoding in the right column with a link
to the IDE and the buttons "Function flowchart" / "Open file".
A vertex is recognized by the id in Mermaid's SVG (`flowchart-s3-12`, `classId-C0-1` — our id inside); the
sequence has no id — the n-th arrow caption ↔ the n-th `meta` record.

## A folder — what it consists of and why it is together

A folder does not repeat its files' logic (it is visible at the files): the diagram (`code_map_render_dir_blocks`) — its
parts as blocks, a file and a subfolder with a short essence (the description's first phrase), "calls ×N" arrows — who among
the parts calls whom; left to right, unrelated ones — in rows of three. The folder's essence above the diagram — **why these
parts lie together**: the joining sign and the links (`CODE_MAP_DESCRIBE_FOLDER`, the model is given the parts with their
essences and the links "A calls B"); folders are described from the deep ones to the root. A click on a block — the full essence and the
"Open file" / "Open folder" button. ⚠ 02.12 the "path columns" variant repeated the files' steps — dropped.

## A file's and a folder's logic — on click

- **File** — each function a strip of its own steps in execution order: what it reads → whom it calls
  (its own function "→ name()", a foreign file — gray dashed) → where it goes → what it writes → what it throws;
  the entry (▶) first, a step under a condition — a dashed frame, a long strip — rows of 6. A dictionary file
  (an error mapping) shows its table: "table: 20 records". An own helper without actions does not
  get into a strip, functions without actions — one line "no actions: …".
  ⚠ The variant "functions — vertices, calls — arrows" on `ApiManager.php` gave a tangle — dropped.
  ⚠ Rows and strips are linked only invisibly (`~~~`) and only by subgraphs: an arrow node→node across
  a subgraph's border cancels its `direction LR`, and the row stands as a column.
- **Folder** — files with links, calls between them (×N) and exits outward: foreign files, foreign system
  addresses, storage; subfolders — as groups, files without links in a folder — one vertex per group.

The file's and folder's diagrams are drawn on click (`mermaid.render`): in an artifact — the page's Mermaid, in
a separate file — its own; neither — it loads from jsDelivr. ⚠ Mermaid sets the SVG
`width=100%` — the diagram shrank to the card to unreadable; the width is set by the `viewBox`, wider
than the card — a scroll; the font and indents are compressed by the `%%{init}%%` directive (`_COMPACT`).
⚠ `call` is a Mermaid service word (`click … call`): a class with such a name breaks the parse of the whole diagram.

## The rules the diagram stands on

- **An entry point** — a public function that nobody from the parsed code calls (the
  framework calls it); declared inside another function — a detail of its body, not an entry. A scenario without an
  action (a request body builder) does not go to the diagram — except where input data is read: that is where the
  find about an unchecked key lives.
- **Call resolution — by name, strictly.** `$this->x()` — one's own class, in it the nearest by file and
  namespace; not in one's own — ancestors by `extends`. `$this->api->x()` — the class whose name contains the
  receiver's name (`api` → `ApiManager`); a bare function — first the one declared inside the caller, then
  one's own single one, without a class. Duplicates from different files — we do not resolve. Unresolved —
  foreign code; it becomes a step only if it is an action.
  ⚠ 02.12 the soft rule ("the single function with this name — that one") resolved
  `$apiResponse->getPaymentStatus()` into the status provider, and every deposit "polled the status".
- **A foreign system** — a call argument with an address string (`/api/…`, `http…`) or a constant with
  one; `fetch`, `requests.post`. The signature — the address's last piece (`payment.do`).
- **A key** — a pair (variable family, name): `$extra`, `$payment->getExtra()` — one `extra`
  family; `threeD` in a request body and in a response — different data, no link. A key's name —
  the whole string: an insertion from a variable stays as `payco_{…}`, so the key does not merge with
  a neighbor's. `x.get('k')` — a protected key read, but not for a client (`requests.get('https://…')`
  — a trip outward). A key can be a constant (`self::KEY`) — its value is substituted.
  A write `$x['a']['b'] = …` writes both keys, and does not read `a`. An index variable (`x[i]`) — not a key.
- **`drop`** — a call of one's own function returning `bool` (or `validate*`/`verify*`/`is*`/`has*`)
  standing as a statement: the check's result goes nowhere.
- **`unsafe`** — only for input data (variable name: request, response, notification,
  body, json, decode …): a key is read without `??`/`isset`/`.get` and was not checked earlier in the scenario
  in the same family — a check `isset($request['k'])` does not cover `$response['k']`.
  ⚠ Without the input filter on `clacoto` there were 71 false out of 71 — own dictionaries read by key legitimately.
- **`escape`** — a trifle, a line per scenario: for a library a throw is a contract. It matters where
  the framework turns an exception into an outcome (a payment FAILED).

## Verified on

- `acme-service-payment-gateway/processors/Payco` (30 PHP files): 10 scenarios — six
  processors, a deposit page and response parsing; the data passing matched the manual reference
  diagram (`payco_session_token`, `payco_relation_transaction_id`, `payco_user_payment_option_id`);
  finds — `validateNotification()` dropped (a real defect), reads of `PPP_TransactionID`,
  `acsTransID` and `required_fields` without a check, exceptions outward.
- `clacoto/tool_` and neighboring namespaces (Python): 9 scenarios, 2 finds, no noise.

## Boundaries

- Call resolution by name, without types: a call through an interface/factory (`$factory->create()->x()`)
  is not expanded — a step will be lost unless it is an action by the dictionary.
- Behind a getter (`$this->manager()->x()`) the class is not visible: it is searched by the last receiver's
  name, and a class not found stays a separate entry.
- Statuses (a state machine) are not built yet: each system's status mapping is its own.
- Rendering — Mermaid; large scenarios collapse after `CODE_MAP_RENDER_STEPS` steps.