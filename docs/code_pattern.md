# Code patterns → report (`src/clacoto/code_/pattern`)

A tool against "code without a device": a human does not reread classes, but looks at **how the code
is built** — where a factory is, where a builder is, where a one-for-everything is, where an interface with two
implementations and a context that holds it is. Functions and logic do not matter on the diagram: what matters are the directory's
patterns, their carriers and the signs by which they were determined. The report — in the same form as the code map
(`code_map`): pattern instances — the page's scenarios, the file tree and the anchors — are as in code_map.

## Command: `code-pattern <folder>`

```bash
PYTHONPATH=.clacoto/core python3 -m clacoto.code_.pattern.code_pattern src/App      # → <project>/.clacoto/report/App/index.html
PYTHONPATH=.clacoto/core python3 -m clacoto.code_.pattern.code_pattern a/ b/ --out /tmp/patterns --title App
PYTHONPATH=.clacoto/core python3 -m clacoto.code_.pattern.code_pattern src/App --json   # instances and hints to stdout
```

The default directory — `.clacoto/report/<name>` of the parsed repository; in a repository
without `.clacoto` — `~/.cache/clacoto/report/<project>/<name>`; `CODE_PATTERN_HOME` overrides. `--png` captures the page frame
(`web_shot` → `index.png`), `--json` prints instances and hints as JSON, the path — as the last line.
No such path — exit code 2.

What is in the directory: `index.html` — the page (Mermaid with a CDN); `artifact.html` — the same without
`<html>/<head>` for an artifact; `model.json` — scenarios, steps, finds; `patterns.json` — the catalog
(57), instances and hints.

## The visible "Found patterns" block

The block's header — one line: "Found patterns: N instances total, M patterns, K hints…". A pattern's name in the card comes
first in English (`Strategy`), then its Russian translation (the `name_ru` field) and the category.

The page's default view — file cards (`CODE_MAP_RENDER_TABS` = one "What it does" tab): without
the top block a human who opened the report would not have seen the patterns — names, confidence, classes and
clues would have stayed in the JSON data script. `_code_pattern_extra` builds raw HTML from the instances and
puts it at the very start of the main column (`code_map_render_page(..., extra=…)` — the named
parameter `extra`): the block is visible both on the page and in the fragment; an empty `extra` — the page does not change.

The grouping — by pattern: a group's header carries `name_ru`, `name_en`, the category in words and an ⓘ icon,
under it — a card per instance:

| what | how |
|-----|-----|
| pattern description | `ⓘ` next to the name — a span `.pattern-info` with a `title` tooltip from the catalog's `desc` field: browser-native, without JS |
| confidence | a badge: `high` (green) / `medium` (yellow) — colors like the finds' |
| anchor | `file.php:line` — a link to the IDE (`CODE_MAP_RENDER_TREE_IDE`, as in the tree) |
| classes | chips from the instance's `classes` |
| composition flowchart | Mermaid: who is the context, who the contract, who the implementations and how they are linked (the section below) |
| contract implementations | for patterns with a contract (strategy, decorator, …) — the classes implementing it in the parsed tree, each with a link; the lineage is read by the same `_CodePatternCtx` as the detection (`implements` from the source — rake 5, vendor `*Interface` included) |
| clues | the `evidence` list: the sign's text + a `file:line` link to the IDE |

Styles — minimal `.pattern-*` in the renderer's CSS (`code_map_render._STYLE`), on both themes'
variables; links — the existing `.ln` class; the ⓘ icon has its own `.pattern-info` (`cursor:help`, `--muted`).

The description at the icon — the `desc` field of the catalog records: 1–2 phrases in plain words about the pattern's
essence and structure (per GoF and architectural meaning, no advertising). Into the instance cards `desc` is not
duplicated — it is one per group header, taken from `CODE_PATTERN_DESCS` by `id`.

## Composition flowchart of a pattern

The chips list classes but do not show **who is who**. `code_pattern_render_diagram`
puts a `<pre class="mermaid">` into each instance card — `flowchart LR`, where a node is a class with
a subtitle "role: …", and an edge — a link with meaning:

| node role | who this is | color (the `classDef` class) |
|-----------|---------|-------------------------|
| context, factory, builder, publisher, wrapper, repository, base class | the carrier — the instance's first class | `pctx` (a border like `--n-entry`) |
| contract, product, entity, source | a deal or the thing worked upon | `pcontract` (`--n-cond`) |
| implementations, listeners, handlers, descendant | the contract's descendants and participants | `pimpl` (`--n-fn`) |
| instance, participant | a lone node of the general parse | `ppart` (`--n-ext`) |

The edge kinds are fixed per pattern (`CODE_PATTERN_RENDER_FAMILY` and the label maps in
`code_pattern_render`): strategy — carrier → contract (the edge's label is taken from the clue:
"the strategy is injected by the constructor — …" → `injected by the constructor`) and a dashed
`contract -.implements.-> descendants`; the factory `creates`, the builder `assembles`, the observer
`notifies` (the descendants — `listeners`), the chain — `next` in order, the decorator/proxy
`wraps`, the adapter/bridge `translates`, the repository `reads/writes` the entity (the name — the carrier without
the `Repository` suffix), the singleton — class → `::instance` (`the single instance`), the template
method — base → descendants (`template`); a kind without a special map — the classes in the clues' order. Implementations
are visible only when a lineage with `implements` is passed: `facts['classes']` from `code_map_parse` does not
carry it, so the card builds extended facts `{'classes': {name: ancestors}}` from `_CodePatternCtx` — the same rake 5 as
the detector's.

The browser draws it itself (Mermaid with a CDN, the same `CODE_MAP_RENDER_MERMAID` as code_map's diagrams); in the tree's
JS (`code_map_render_tree`) — a guarded hook: the page's `pre.mermaid` nodes are once run
through `mermaid.run` by the same loader as the tabs (`mermaidReady`), and are repainted for the theme
(`getComputedStyle` on the same CSS variables as `draw()`), a code_map page without such nodes does not
change. The initialization order: the page calls `mermaid.initialize` only when Mermaid really
arrived (`if (window.mermaid)` — otherwise there would be an Uncaught ReferenceError and global page damage), and
with `startOnLoad:false` — the auto-start on DOMContentLoaded is deliberately off so that `pre.mermaid` nodes
do not run a second time over the explicit `mermaid.run`. Captions with `<br/>` are drawn only
because of the `%%{init: {"flowchart": {"htmlLabels": true}}}%%` directive on the diagram: the global
`mermaid.initialize` stays `securityLevel:'strict'` (experiment: without the directive strict cuts
`<br/>` — "Syntax error"; the `<|..` arrow is not supported in flowchart at all — implementations go
dashed). The `artifact.html` fragment without its own scripts stays the diagram's visible source — that is
the artifact's deliberate look: it waits out the Mermaid wrapper — the hook will draw it too, it does not wait it out — the source.

## Pipeline

| step | module | what it does |
|-----|--------|-----------|
| facts | `code_map_parse` | tree-sitter → classes, methods, functions, namespaces; the parse shared with `code_map` |
| detector | `code_pattern_detect` | facts + regular markers over the source → instances and hints per the catalog |
| catalog | `code_pattern_catalog` | 57 patterns: 23 GoF + 34 architectural/framework, `dialect_of` links 22 dialects to their GoF parents, `desc` — a text description for the ⓘ tooltip |
| model | `code_map_model` | instances → the page's scenarios (anchor-class = scenario) |
| diagram | `code_pattern_render` | instance + lineage → Mermaid text: the classes' roles and composition edges for the card |
| report | `code_map_render_page` | the same page as `code_map`'s: tree, diagrams, finds |

The language — the same `CODE_MAP_PARSE_LANGS` (PHP, Python, JavaScript, TypeScript). A new language changes
only the parse; the detector and the catalog are not touched.

## Signs and confidence

Two layers of signs. **Names** — classes and methods from the facts (`*Factory`, `create*`, `getInstance`,
`build`, `subscribe`/`notify`). **Structure** — inheritance and interface implementation, method
sets, `new`/instantiation, fluent returns (`return $this`), constructor and property typing,
language magic (`__clone`, `__iter__`, `@abstractmethod`, `#[AsEventListener]`, DI tags). Plus
**the container config**: `src/clacoto/config_/services*.yaml` and `*.xml` next to the analyzed code are read if
they exist, and the `factory:`/`decorator:`/`decorates:` keys count as signs on par with the source.
Each sign carries a level: `strong` (the structure leaves almost no doubt), `medium` (a typical
sign, also met in other devices), `weak` (a hint).

The decision about an instance — by threshold:

| hints | verdict |
|-----------|---------|
| ≥1 strong | instance, confidence `high` |
| ≥2 medium | instance, confidence `medium` |
| exactly 1 medium | a `warn` hint — the pattern is possible, the structure not confirmed |
| only weak | a `minor` hint — a hint, did not make it into an instance |

One class can fit several patterns (a service-orchestrator and a factory at once) —
each pattern gives its own instance. An instance carries `id`, names, category, confidence, an anchor
(`file`, `line`), `evidence` (hints with `file:line` and level), `classes`, `funcs`.

## Dialects

A framework marker makes an instance a **dialect** of its GoF parent: `__clone` fired — the pattern
is `prototype_via_clone`, not `prototype`; fluent setters — `builder_via_fluent_setters`. In the catalog
there are 22 such dialects (`dialect_of`); the report may show a dialect's id instead of the GoF parent — that is not
a discrepancy, but a refinement of the device. Independent architectural patterns number 12 (`repository`,
`service_layer`, `registry`, `mvc`, …) — they have no GoF parent.

## Symfony dialects

Symfony code builds the same GoF forms, but with framework signs — they are read as medium/strong
alongside the classical ones:

| where | marker | what is read |
|-----|--------|--------------|
| voters / authenticators / guard | `implements VoterInterface`, ≥2 contract implementations, the name `*Voter`/`*Authenticator` | strategy — a contract outside the tree (`implements` from the source) |
| `findTaggedServiceIds` + a key from the tag (`$attributes[…]`) | tagged services, indexing by key | strategy (`strategy_via_tagged_services`), registry |
| compiler pass (`CompilerPassInterface::process(ContainerBuilder)`) | build stages by priority | chain_of_responsibility, builder (`addMethodCall`/`addTag`), registry (a service locator) |
| `EventSubscriberInterface` / `getSubscribedEvents`, `#[AsEventListener]`, `getSubscribingMethods` | subscribing to events | observer (`observer_via_listeners`) |
| `*Configurator` + `getProcessorArguments` (the swarrot stack) | a pipeline stage from configuration | chain_of_responsibility (`cor_via_middleware_stack`) |
| ≥2 handlers of one `*Interface` with `process`/`handle` | a stack without direct links, the container assembles it | chain_of_responsibility |
| `factory:` in `services.yaml` | the container's service-factory | factory_method (`factory_via_di_container`), strong |
| `decorator:`/`decorates:` in config, the name `*Decorator` | decorating at the container level | decorator (`decorator_via_decoration`), strong |
| a contract wrapper (`*Adapter`) or a `serialize*/deserialize*` pair behind a `*Interface` | converting one type into another | adapter (`adapter_via_wrappers`) |
| `parent::` in an override (without `__construct`) | the override preserves the base's skeleton | template_method |
| `publish(MessageInterface $m)` at a `*Publisher`/bus | an action by a message-object | command (the messenger's dialect) |

A vendor contract (an interface declared in `vendor/`, not in the tree) is recognized by the `*Interface` name
and by the lineage from `implements`: strategies and decorators are read even without the contract's declaration in the analyzed
sources. The config is searched by climbing up from the sources (up to 6 levels) to the `config` directory.

## Pitfalls

1. **A name is not a pattern.** A class `InvoiceFactory` without creator methods (`create*`/`make*`/
   `build*`) and without structure signs — only a `warn` hint, not an instance: the name sign is
   `medium`, that alone is little. A name works as an anchor only together with structure.
2. **An ordinary fluent is not a builder.** A class with `return $this` in setters, but without a terminal
   `build()`/`create()` and without an anchor name — a `builder` hint (`warn`), not an instance. A builder is
   what makes it a terminal assembler or a `*Builder` name plus a chain.
3. **Weak hints do not argue with instances.** A `minor` hint — a place to look, not a
   found pattern; it does not get into instances and does not affect a confident verdict.
4. **The anchor is the declaration's line, not a file per class.** The parse does not store a file per class: one class with
   the same name in two files — the first match is taken, the anchor serves the declaration's line.
   A class's region — up to the next declaration in the file, so signs do not leak between neighbors.
5. **The lineage from the source, not from the facts.** `code_map_parse` does not give ancestor-interfaces (an interface is
   not an ancestor), and patterns need the whole lineage: the detector strips `extends`/`implements`/`:` with a regex
   over the text (`_CODE_PATTERN_HERITAGE`) and merges it with the facts. Without this an interface with two
   implementations does not read as an abstract factory or a bridge.
6. **The overlap of repository and registry is acceptable.** A collection class with `save`/`find`/`all` and
   a store by name fits both a repository and a catalog — both instances are honest, this is not a duplicate.
7. **The container config is also code.** `factory:`/`decorates:` in `services.yaml` give a strong sign;
   the config is searched by climbing up from the sources, so when running `src/Security` the root
   `src/clacoto/config_/services.yaml` is seen nearby. A class name in the config is compared case- and namespace-insensitively.

## Verification

```bash
PYTHONPATH=. python3 -m pytest -q -p no:cacheprovider src/clacoto/code_/pattern   # catalog, detection, diagram, report
PYTHONPATH=. python3 -m clacoto.tool_.tool_typo                              # prose before a commit — clean
```

The tests prove: the catalog is whole (57 unique ids, valid categories, non-empty `desc`, `dialect_of`
leads to its own ids), ten snippet patterns — instances, negatives (a name factory, an ordinary
fluent) — only
hints, the report writes four files with instances and scenarios, a pattern's name on the page has —
an ⓘ icon with a `title` from `desc`. `code_pattern_symfony_test.py`
proves the Symfony dialects' coverage: voters (a strategy by a vendor contract), a subscriber
(an observer), a compiler pass (a chain + a registry + strategies by tag), a stack of processors and a configurator,
a serializer handler (an adapter + an observer), `factory:`/`decorates:` from `services.yaml`, `parent::`
(a template method); negatives — a name subscriber and a "checker" without structure. `code_pattern_render_test.py`
proves the flowchart's honesty: roles and edges per kind map, an edge label from a clue, and without lineage
facts — a diagram without implementation nodes (and it invents nothing); in `code_pattern_test.py` — a diagram and
the JS hook in the default page.