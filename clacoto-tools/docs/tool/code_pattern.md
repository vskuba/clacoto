# Pattern detection and recognition — a catalog, its signs, roles and an inventory

> Finds design-pattern instances in a folder, then measures each one against its catalog shape: the
> roles the code fills, the roles it misses, the drifts between the code and the shape. A catalog of
> 58 patterns, name and structure signs with confidence levels, and a pattern inventory.

Search: find design patterns in code, detect factory or strategy, pattern catalog report, pattern confidence from signs, symfony service pattern detection, roles completeness drifts, pattern inventory report

## 1. Purpose

The detector answers "which known patterns are built here?" over the `code_tree` parse. It reports
instances with their classes, functions, clues and a confidence level, plus hints for shapes that are
only suggested. Recognition answers the next question — "what the author built there": which catalog
shape the instance implements, which symbols fill its roles, where it is complete and where it
drifts. The result is a pattern inventory of the codebase, one row per instance, and the input for
the refactor proposals (`code_refactor.md`). All of it is read-only: no file is written into the
analyzed tree, and a run never calls a model, a network or a browser.

## 2. Commands

The detector itself has no CLI; the inventory does:

```bash
python3 -m clacoto_tools.code_.pattern.code_pattern_inventory src/App
python3 -m clacoto_tools.code_.pattern.code_pattern_inventory src/App --json
```

The default root is `.`. Exit code is always `0`; an unreadable file yields no rows rather than a
crash. The JSON report is the inventory dict with sorted keys, so the same input gives the same
text. From Python:

```python
from clacoto_tools.code_.code_tree import code_tree_facts
from clacoto_tools.code_.pattern.code_pattern import code_pattern_detect, code_pattern_texts

facts = code_tree_facts(['src/App'])
detected = code_pattern_detect(facts, code_pattern_texts(facts))  # {'instances': [...], 'hints': [...]}
```

The rendering page and the diagrams (a separate `code_pattern` CLI that draws a code-map page) live
in the patterns plugin, on top of these same functions; this layer holds only the mechanical part.

## 3. How it works

| Step | Module | What it does |
|---|---|---|
| facts | `clacoto_tools.code_.code_tree` | the shared parse: classes, methods, functions, namespaces |
| detector | `clacoto_tools.code_.pattern.code_pattern` | facts plus regular markers over source text → instances and hints per the catalog |
| catalog | `clacoto_tools.code_.pattern.code_pattern_catalog` | 58 patterns: 23 GoF, Parameter Object and 34 architectural/framework; 22 dialects link to their GoF parent through `dialect_of`; 12 architectural patterns are independent; each has a plain-word `desc` |
| roles | `clacoto_tools.code_.pattern.code_pattern_roles` | the role model: a pattern's shape, who fills its roles, what is missing or contradicts |
| inventory | `clacoto_tools.code_.pattern.code_pattern_inventory` | the pipeline: parse → detect → role verdict → one row per instance; the CLI |
| report | `clacoto_tools.code_.pattern.code_pattern_report` | the same inventory as text or JSON, stable for the same input |

The language table is `CODE_TREE_LANGS` (PHP, Python, JavaScript, TypeScript). A new language
changes only the parse; the detector and the catalog stay.

### 3.1 Signs and confidence

Names (`*Factory`, `create*`, `make*`, `build*`, `getInstance`, `build`, `subscribe`/`notify`) and
structure (inheritance, interface implementations, method sets, `new`, fluent returns such as
`return $this`, constructor and property typing, language magic such as `__clone`, `__iter__`,
`@abstractmethod`, `#[AsEventListener]`, DI tags) are two layers of signs. The container config is
read too: `config/services*.yaml` and `*.xml` next to the code contribute `factory:`,
`decorator:` and `decorates:` as signs on par with the source.

Every sign carries a level: `strong` (structure leaves almost no doubt), `medium` (a typical sign,
also met in other devices) or `weak` (a hint). The decision is a threshold: at least one strong
sign is an instance with `high` confidence; at least two medium signs is an instance with `medium`
confidence; exactly one medium sign is a `warn` hint; weak signs alone are `minor` hints and never
instances. One class may fit several patterns; each pattern gets its own instance with `id`,
names, category, confidence, anchor (`file`, `line`), `evidence`, `classes` and `funcs`.
Classless modules add candidates too: a public `main()` with argparse or a `__main__` guard gives
`front_controller`, at least four public functions with at least three returning data give
`service_layer`, and a module-level dict constant with at least three lowercase tag keys gives
`registry`; their anchors are functions or the constant line.

### 3.2 Dialects

A marker that selects a more specific dialect gives it that id instead of the GoF parent: `__clone`
gives `prototype_via_clone`; three or more fluent returns without a terminal build, or a chain to a
`*Builder`, give `builder_via_fluent_setters`. The catalog has 22 such dialects. The report may
show a dialect's id instead of its GoF parent — a refinement, not a discrepancy. Independent
architectural patterns such as `repository`, `service_layer`, `registry` and `mvc` have no GoF
parent.

Symfony signs are read alongside classical ones:

| Where | Marker | Read as |
|---|---|---|
| voters / authenticators / guard | `implements VoterInterface`, at least two contract implementations, name `*Voter`/`*Authenticator` | strategy — a contract outside the tree, `implements` from source |
| `findTaggedServiceIds` + a key from the tag (`$attributes[…]`) | tagged services, indexing by key | strategy (`strategy_via_tagged_services`), registry |
| compiler pass (`CompilerPassInterface::process(ContainerBuilder)`) | build stages by priority | chain_of_responsibility, builder (`addMethodCall`/`addTag`), registry (service locator) |
| `EventSubscriberInterface` / `getSubscribedEvents`, `#[AsEventListener]`, `getSubscribingMethods` | subscribing to events | observer (`observer_via_listeners`) |
| `*Configurator` class or `*ConfiguratorInterface` parent (e.g. `getProcessorArguments`) | a pipeline stage from configuration | chain_of_responsibility (`cor_via_middleware_stack`) |
| at least two handlers of one `*Interface` with `process`/`handle` | a stack without direct links, assembled by the container | chain_of_responsibility |
| `factory:` in `services.yaml` | the container's service factory | factory_method (`factory_via_di_container`), strong |
| `decorator:`/`decorates:` in config (strong); name `*Decorator` or same interface + holding the wrapped one (medium) | decorating at the container level | decorator (`decorator_via_decoration`) when config fires |
| `*Adapter` with a typed dependency, or a `serialize*`/`deserialize*` pair behind a `*Interface` | converting one type into another | adapter (`adapter_via_wrappers`) |
| `parent::` in an override (without `__construct`) | the override preserves the base's skeleton | template_method |
| `publish(MessageInterface $m)` at a `*Publisher`/bus | an action by a message object | command (the messenger dialect) |

A vendor contract (an interface declared in `vendor/`, not in the tree) is recognized by its
`*Interface` name and by the lineage from `implements`; strategies and decorators are read even
without the contract's declaration in the analyzed sources. The config is found by climbing at most
6 levels to a `config/` directory.

### 3.3 Roles and the inventory

Recognition adds no parser and no new facts: it reads the same `code_tree_facts` facts, sources
(`code_pattern_texts`) and detector evidence as the detector. `CODE_PATTERN_ROLES_SHAPES` resolves
a fired pattern to the catalog shape it is measured against. A dialect inherits its parent's roles
through `dialect_of`: `strategy_via_tagged_services` is measured against the `strategy` shape.
Each shape has a role check that asks the catalog's expectations of the analyzed tree:

| Shape | Required roles | Named drifts |
|---|---|---|
| strategy | context, contract, implementations | `strategy_without_context` |
| observer | subscription, notification | `observer_without_unsubscribe`, `observer_without_subject` (optional roles) |
| factory_method | factory, creator | `factory_config_contradicts` |
| chain_of_responsibility | handlers, passing | `chain_without_passing` |
| builder | builder, assembly steps (terminal assembly and product optional) | `builder_without_terminal` |
| state | states, transitions | the context is optional and silent |
| composite | component, parts, children | `composite_without_children` |
| command | action, sender (receiver optional) | `command_without_sender` |
| proxy | proxy, target (contract and lazy control optional) | `proxy_without_lazy` (optional) |
| template_method | base, skeleton, descendants | `template_method_without_descendants` |
| front_controller / mvc | entry, routing (controllers optional); controller, model (view optional) | `front_controller_without_routing`, `mvc_without_models` |
| service_layer / dependency_injection | api, collaborators / typed constructors, container | `service_layer_without_collaborators`, `dependency_injection_without_container` |

`CODE_PATTERN_ROLES_SHAPE_CHECKS` covers 36 shapes; an id without its own check keeps a single
`carrier` role and lands in the inventory without a shape verdict.

A role line carries either the filling symbols (`symbol`, `file`, `line` — a class, method, marker
region or the evidence cue) or the expectation in words. `completeness` is the percent of required
roles filled. Two drift kinds exist: `absent` — a role nobody fills (a missing optional role drifts
only when its absence is a named deviation, such as the observer's unsubscribe); `contradiction` —
roles that disagree, such as a container config declaring a factory while the class has no creation
method or product. Drift text names the rule; drift evidence points at the spot.

The detector's confidence enters the row as `detected`; the row's `confidence` drops one level
(`high → medium`, `medium → low`) when completeness is under `CODE_PATTERN_INVENTORY_TRUST` (70),
there are two or more drifts, or at least one `contradiction`. Both fields stay on the row; the
text report prints `(detected …)` only when they differ.

## 4. Known problems

1. **A name is not a pattern.** A class `InvoiceFactory` without creator methods
   (`create*`/`make*`/`build*`) and without structure signs is only a `warn` hint: the name sign is
   `medium`, and that alone is little. A name works as an anchor only with structure.
2. **An ordinary fluent is not a builder.** `return $this` in setters without a terminal
   `build()`/`make()`/`result()` step and without an anchor name is a `builder` hint, not an
   instance. A builder needs structure: a terminal assembly step, a `*Builder` name plus fluent
   setters, or a chain to a builder.
3. **Weak hints do not argue with instances.** A `minor` hint is a place to look, not a found
   pattern; it does not enter instances and does not affect a verdict.
4. **The anchor is the declaration line, not a file per class.** The parse stores no file per
   class: one class with the same name in two files takes the first match; the anchor serves the
   declaration's line. A class's region runs up to the next declaration, so signs do not leak
   between neighbors.
5. **Lineage comes from source text, not facts.** `code_tree_facts` does not give ancestor
   interfaces (an interface is not an ancestor); the detector strips `extends`/`implements`/`:`
   with `_CODE_PATTERN_HERITAGE` and merges it with the facts. Without this, an interface with two
   implementations does not read as an abstract factory or a bridge.
6. **Repository and registry may both fire.** A collection with `save`/`find`/`all` and a named
   store is honestly both; this is not a duplicate.
7. **Container config is code.** `factory:`/`decorates:` in `services.yaml` give a strong sign;
   config is found by climbing at most 6 levels to `config/`, so `src/Security` sees the project
   root's `config/services.yaml`. Class names are compared case- and namespace-insensitively.
8. **Recognition does not replace detection.** It reads detector instances; a shape the detector
   did not fire never enters the inventory.
9. **A gap is not always a defect.** An id without its own role check keeps only a carrier role and
   is not judged.
10. **Named drifts are a closed list.** A deviation the shape does not name appears as an absent
    role or only lowers confidence.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          564b54ed
code_pattern  98b0458c  unverified
code_pattern_catalog 1e8e0a99  unverified
code_pattern_inventory ae819270  unverified
code_pattern_report cdeaefc5  unverified
code_pattern_roles 54e1ba9b  unverified
-->
