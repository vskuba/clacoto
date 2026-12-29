"""The dependency map of this distribution: what the code imports against what pyproject offers.

Search: third-party imports against declared extras, topic covers the imports of its folders,
union of the topics is tools, library declared nowhere, package folder import map

`[tools]` splits into topics — one bag per thing a service actually does — and a split is worth its
name only while four laws hold:

* **law 1, nothing undeclared** — every third-party name the code imports stands in the base floor
  or in a topic. The exceptions are a short list, each with its reason: a library that lives in
  another extra (`insightface` in `vision`) or one the code asks for inside a function and refuses
  for in words when it is absent (`osmium`, `fastembed`, `x402`);
* **law 2, nothing imaginary** — every library of a topic is asked for by a folder OF THAT TOPIC,
  at import time or at call time. A name rides along in no topic unseen; the three it does ride
  along with (`requests`, `mcp`, `pytest-xdist`) stand in one short list with the reason;
* **law 3, enough to import** — with the base floor and one topic only, every module of the folders
  of that topic imports: the module-level closure of a topic's folders fits inside the topic. This
  is why `httpx`, `python-dotenv` and `python-json-logger` repeat across topics — `logging_` and
  `config_` stand under almost everything;
* **law 4, the whole bag is the split** — `[tools]` resolves to exactly the union of the topics,
  pin for pin, so nobody who installs it notices the change.

The map is read from the code, never from a list someone keeps by hand: `ast` over every module of
`clacoto_tools/`, skipping the suite files and `tests_proof_samples` (copies of a stranger's project
used as proof fixtures, not this package's code). Both halves count. An import that runs WHEN A
MODULE IS IMPORTED decides whether a topic can be installed and imported on its own; an import that
runs LATER — a function body, a `function_lazy_importer` table, an `importlib.import_module("name")`
call — decides whether the code of that folder can work.

Running this module as a script prints the map the four laws are judged on.
"""
import ast
import sys
from collections import defaultdict
from pathlib import Path

import pytest

from clacoto_tools.function_.function_lazy_importer import LAZY_IMPORT_DISTRIBUTIONS

PACKAGE = Path(__file__).resolve().parents[1]           # .../clacoto_tools
MANIFEST = PACKAGE.parent / "pyproject.toml"

# An import of one of these is not a dependency of the distribution.
LOCAL_NAMES = frozenset({"clacoto_tools", "clacoto"})

# What the map skips: the suite of the package itself, and the fixtures that copy another project.
SKIP_FILES = frozenset({"conftest.py", "sitecustomize.py", "setup.py"})
SKIP_PARTS = frozenset({"tests_proof_samples"})

# An import name that differs from the distribution shipping it: the lazy importer's table — one
# copy for the whole package, the same one a missing library is answered from — plus the one name a
# manifest spells with no import at all (`pytest-xdist` is loaded by pytest as `xdist`).
IMPORT_ALIASES = dict(LAZY_IMPORT_DISTRIBUTIONS, xdist="pytest-xdist")

# Law 1's exceptions: imports no extra of THIS distribution declares, each with its reason.
UNDECLARED_IMPORTS = {
    "insightface": "declared by the `vision` extra, not by a topic: ai_/ai_face.py asks for it inside "
                   "the function that finds faces, and `[vision]` is what a person installs for that",
    "fastembed": "the local encoder of qdrant/qdrant.py, named in its lazy table; an embedding model "
                 "is a service decision, never part of the tools floor",
    "osmium": "geo_/geo_osm_dump.py asks for it inside the parse and refuses with a pip-install line "
              "when it is absent; a native OSM reader, never part of the tools floor",
    "x402": "x402_/x402_serve.py asks for it inside the wrap; the payment SDK is opted in per service",
}

# Law 2's exceptions: declared libraries no module imports by any name, each with its reason.
UNIMPORTED_LIBRARIES = {
    "requests": "the HTTP floor deep-translator sits on, and what a person's own glue code calls; "
                "the package itself asks for httpx",
    "mcp": "the SDK pydantic-ai mounts to reach an MCP server; the layer's own client "
           "(mcp_/mcp_client.py) speaks JSON-RPC over httpx and imports no library",
    "pytest-xdist": "a pytest plugin: pytest loads it by the entry-point name when a run says `-n`, "
                    "no module imports it",
}

# The topics of the manifest and the package folders each one is for. A folder stands in exactly one
# topic, so law 2 judges a library against the folders that actually use it.
TOPIC_FOLDERS = {
    "http": ["http_", "web_", "net_", "osint_", "insta_", "mail_", "cronicle_", "google_drive_",
             "confluence_", "i18n_", "useragent_", "page_", "dictionary_", "text_", "translate_",
             "email_", "geo_", "opensearch_", "jira_"],
    "api": ["api", "uvicorn_", "socketio_", "x402_", "auth_", "event_", "async_", "thread_",
            "crypto_", "evm_"],
    "ai": ["ai_", "mcp_", "qdrant", "comfyui_"],
    "mysql": ["mysql_", "sql_", "journal_", "state_", "datetime_", "sqlite3_"],
    "redis": ["redis_", "queue_", "worker_", "round_", "rabbitmq_"],
    "browser": ["browser", "cloudflare_", "media_", "whatsapp", "tiktok", "slack_"],
    "pdf": ["pdf_", "docx_", "font_", "css_", "html_", "js_", "php_", "symfony", "jetbrains"],
    "media": ["image_", "video", "microphone_", "x11", "gnome", "adb_", "apk_", "phone_", "person"],
    "telegram": ["telegram_"],
    "code": ["code_", "git_", "github_", "circleci_", "docker_", "ssh_", "systemd_", "tmux",
             "gpu", "proc_", "sentry_"],
    "config": ["config_", "settings_", "setting_", "logging_", "data_", "function_", "file_",
               "json_", "cli_", "check_", "path"],
    "tests": ["tests_"],
}

WHOLE_EXTRA = "tools"

# The extras that are not topics. Their sets are frozen: a person installs them by name today, and
# a split that moved one of them would be noticed by every service that already does.
LEGACY_EXTRAS = {
    "dev": {"pytest", "pytest-xdist"},
    "doc": {"pypdf", "pypdfium2", "fonttools"},
    "vision": {"pydantic-ai", "insightface", "onnxruntime", "opencv-python-headless"},
    "rerank": {"httpx", "python-dotenv"},
}


# ── the four laws ──

def test_every_third_party_import_is_declared():
    """Law 1: every name the code imports stands in the base floor or in a topic, or is explained."""
    declared = _declared()
    found = _import_names()
    missing = sorted(name for name in found
                     if _distribution(name, declared) not in declared and name not in UNDECLARED_IMPORTS)
    assert not missing, [f"{name} is imported by {sorted(_folders_of(name))} and declared nowhere"
                         for name in missing]
    stale = sorted(name for name in UNDECLARED_IMPORTS if name not in found)
    assert not stale, f"the undeclared list names libraries the code no longer imports: {stale}"


def test_every_topic_library_is_asked_for_by_its_own_code():
    """Law 2: a library of a topic is asked for by the code of that topic, or is explained.

    Asked for means: a folder of the topic imports it (at import time or later), or the module-level
    closure of those folders reaches it — the floor `logging_` and `config_` put under everything.
    """
    declared = _declared()
    graph = _graph()
    bags = _manifest()
    top, call = _by_folder()
    findings = []
    for topic, folders in TOPIC_FOLDERS.items():
        own = set()
        for folder in folders:
            own |= {_distribution(one, declared) for one in top.get(folder, set())}
            own |= {_distribution(one, declared) for one in call.get(folder, set())}
        asked = own | _closure_dists(folders, graph) | bags["base"] | set(UNDECLARED_IMPORTS)
        for name in sorted(bags[topic] - asked):
            if name not in UNIMPORTED_LIBRARIES:
                findings.append(f"{topic}: carries {name}, which its own folders neither import nor "
                                f"need in order to be imported")
    assert not findings, findings
    imported = {_distribution(one, declared) for one in _import_names()}
    stale = sorted(name for name in UNIMPORTED_LIBRARIES if name in imported)
    assert not stale, f"the unimported list names libraries the code does import: {stale}"


def test_every_topic_installs_enough_to_import_its_folders():
    """Law 3: the base floor plus one topic imports every module of the folders of that topic."""
    bags = _manifest()
    graph = _graph()
    silence = []
    for topic, folders in TOPIC_FOLDERS.items():
        allowed = bags["base"] | bags[topic] | set(UNDECLARED_IMPORTS)
        need = _closure_dists(folders, graph) - allowed
        if need:
            silence.append(f"{topic}: importing its folders needs {sorted(need)}, the extra carries "
                           f"{sorted(bags[topic])}")
    assert not silence, silence


def test_tools_extra_is_the_union_of_the_topics():
    """Law 4: `[tools]` is exactly the topics together, and the topics are exactly `[tools]`."""
    bags = _manifest()
    union = set().union(*(bags[topic] for topic in TOPIC_FOLDERS))
    assert union == bags[WHOLE_EXTRA], (f"only in [tools]: {sorted(bags[WHOLE_EXTRA] - union)}; "
                                        f"only in a topic: {sorted(union - bags[WHOLE_EXTRA])}")


def test_a_topic_never_states_another_version_than_tools():
    """One library, one pin: a topic repeats a `[tools]` line exactly, never with its own bound."""
    pins = _manifest_lines()
    whole = pins[WHOLE_EXTRA]
    clashes = [f"{topic}: {line} against [tools] {whole[name]}"
               for topic in TOPIC_FOLDERS
               for name, line in pins[topic].items()
               if name in whole and whole[name] != line]
    assert not clashes, clashes


# ── the shape of the split ──

def test_every_folder_stands_in_exactly_one_topic():
    """No folder of the package is left out of the topic table, and none stands in two of them."""
    folders = {row["folder"] for row in _graph().values()}
    tabled = [one for fs in TOPIC_FOLDERS.values() for one in fs]
    assert not sorted(folders - set(tabled)), "these folders belong to no topic"
    assert not sorted(set(tabled) - folders), "these topics name a folder the package does not have"
    assert len(tabled) == len(set(tabled)), "a folder stands in two topics"


def test_the_topics_are_plain_words_and_few():
    """Topic names are plain lowercase words, and few enough to hold in one's head."""
    assert len(TOPIC_FOLDERS) <= 12, f"{len(TOPIC_FOLDERS)} topics is more than a person can hold"
    for topic in TOPIC_FOLDERS:
        assert topic.islower() and topic.replace("_", "").isalpha(), topic
        assert topic != WHOLE_EXTRA, "the whole bag is not a topic"


def test_the_legacy_extras_keep_their_sets():
    """`dev`, `doc`, `vision`, `rerank` still resolve to exactly the libraries they always did."""
    bags = _manifest()
    for extra, expected in LEGACY_EXTRAS.items():
        assert bags[extra] == expected, f"{extra} drifted: {sorted(bags[extra])}"


def test_the_map_reads_the_package_it_ships_in():
    """The map is not an empty pass: dozens of folders and dozens of names come back from the AST."""
    top, call = _by_folder()
    assert len(top) > 60, len(top)
    assert len(_import_names()) > 25, _import_names()
    assert any(call.values())


# ── the reading ──

def _map(root=None) -> dict:
    """`folder -> {at_import: [...], at_call: [...]}` of the distributions a package folder needs.

    Search: package folder third-party dependency map, ast import map of a package, lazy import
    table read, module-level against call-time imports

    Args:
        root: the package directory to read; empty — this package.

    Returns:
        dict: per top-level folder the distribution names imported when a module of it is imported,
            and the names imported later (a function body, a `function_lazy_importer` table, an
            `importlib.import_module` call). Names no extra declares appear too: the caller decides
            whether that is a finding, so the map serves any package, not only this one.
    """
    base = Path(root) if root else PACKAGE
    out = defaultdict(lambda: {"at_import": set(), "at_call": set()})
    for path in sorted(base.rglob("*.py")):
        rel = path.relative_to(base)
        if not _shipped(rel):
            continue
        top, call, _ = _imports(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)))
        folder = rel.parts[0] if len(rel.parts) > 1 else rel.stem
        out[folder]["at_import"] |= {_distribution(one, _declared()) for one in top}
        out[folder]["at_call"] |= {_distribution(one, _declared()) for one in call}
    return {one: {"at_import": sorted(row["at_import"]), "at_call": sorted(row["at_call"])}
            for one, row in sorted(out.items())}


def _topics() -> dict:
    """`{topic: [distribution names]}` of this manifest, base floor apart — what the map prints."""
    return {one: sorted(row - _manifest()["base"]) for one, row in _manifest().items()
            if one in TOPIC_FOLDERS}


def _shipped(rel: Path) -> bool:
    """Whether a package-relative path is code of a folder: not a suite file, not a fixture copy."""
    if SKIP_PARTS & set(rel.parts):
        return False
    return not (rel.name.endswith("_test.py") or rel.name in SKIP_FILES or rel.name == "__init__.py")


def _dotted(rel: Path) -> str:
    """The dotted module address of a package-relative path."""
    parts = list(rel.parts[:-1]) + ([rel.stem] if rel.stem != "__init__" else [])
    return ".".join(parts)


def _imports(tree):
    """`(module-level names, call-time names, internal addresses)` of one parsed module."""
    body = {id(node) for node in tree.body}
    top, call, internal = set(), set(), set()

    def outside(name):
        return bool(name) and name not in sys.stdlib_module_names and name not in LOCAL_NAMES

    def literal(node):
        return (node.value.split(".")[0]
                if isinstance(node, ast.Constant) and isinstance(node.value, str) else None)

    def lazy_table(node):
        """The module paths a `function_lazy_importer` table declares: the first item of each row."""
        table = node.args[1] if len(node.args) > 1 else None
        if isinstance(table, ast.Dict):
            for value in table.values:
                if isinstance(value, ast.Tuple) and value.elts:
                    add = literal(value.elts[0])
                    if outside(add):
                        call.add(add)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                head = alias.name.split(".")
                if head[0] in LOCAL_NAMES:
                    internal.add(".".join(head[1:]))
                elif outside(head[0]):
                    (top if id(node) in body else call).add(head[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level or not node.module:
                continue
            head = node.module.split(".")
            if head[0] in LOCAL_NAMES:
                internal.add(".".join(head[1:]))
                for alias in node.names:
                    internal.add(".".join(head[1:] + [alias.name]))
            elif outside(head[0]):
                (top if id(node) in body else call).add(head[0])
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name == "import_module" and node.args:
                add = literal(node.args[0])
                if outside(add):
                    call.add(add)
            if name == "function_lazy_importer":
                lazy_table(node)
    return top, call, internal


_GRAPH = None


def _graph() -> dict:
    """Every shipped module of the package: its folder, its two import halves, its internal edges."""
    global _GRAPH
    if _GRAPH is None:
        rows = {}
        for path in sorted(PACKAGE.rglob("*.py")):
            rel = path.relative_to(PACKAGE)
            if not _shipped(rel):
                continue
            at_import, at_call, internal = _imports(
                ast.parse(path.read_text(encoding="utf-8"), filename=str(path)))
            rows[str(rel)] = {"module": _dotted(rel),
                              "folder": rel.parts[0] if len(rel.parts) > 1 else rel.stem,
                              "at_import": at_import, "at_call": at_call, "internal": internal}
        _GRAPH = rows
    return _GRAPH


def _by_folder():
    """`(module-level names, call-time names)` collected per folder of the package."""
    top, call = defaultdict(set), defaultdict(set)
    for row in _graph().values():
        top[row["folder"]] |= row["at_import"]
        call[row["folder"]] |= row["at_call"]
    return top, call


def _import_names():
    top, call = _by_folder()
    return {one for group in top.values() for one in group} | {one for group in call.values()
                                                               for one in group}


def _folders_of(name: str):
    """The folders whose code names this import — the line a finding points the reader at."""
    top, call = _by_folder()
    for folder in sorted(set(top) | set(call)):
        if name in top.get(folder, set()) or name in call.get(folder, set()):
            yield folder


def _closure_dists(folders, graph) -> set:
    """The distributions a folder set needs to be IMPORTED: the module-level closure of its graph.

    Search: import-time closure of package folders, what installing one extra must carry

    Importing one module runs the module-level imports of every module it names, and theirs — so a
    topic that carries only what its own folders spell still installs a set that cannot be imported.
    """
    declared = _declared()
    by_module = defaultdict(list)
    for path, row in graph.items():
        by_module[row["module"]].append(path)

    def resolve(ref):
        if ref in by_module:
            return by_module[ref]
        return [p for name, paths in by_module.items() if name.startswith(ref + ".") for p in paths]

    names, seen = set(), set()
    stack = [p for p, row in graph.items() if row["folder"] in set(folders)]
    while stack:
        path = stack.pop()
        if path in seen:
            continue
        seen.add(path)
        names |= graph[path]["at_import"]
        for ref in graph[path]["internal"]:
            stack.extend(resolve(ref))
    return {_distribution(one, declared) for one in names}


def _distribution(name: str, declared):
    """The distribution an import name answers to: the alias, the declared spelling, or itself."""
    if name in IMPORT_ALIASES:
        return IMPORT_ALIASES[name]
    if name in declared:
        return name
    folded = {one.replace("-", "_").lower(): one for one in declared}
    return folded.get(name.lower(), name)


def _declared() -> set:
    """Every distribution any bag of this manifest names."""
    bags = _manifest()
    return bags["base"] | set().union(*(bags[one] for one in bags))


def _manifest_lines() -> dict:
    """`{bag: {distribution: requirement line}}` of this manifest: `base` plus every extra."""
    data = _toml()
    out = {"base": {_bare(one): one for one in data["project"].get("dependencies", [])}}
    for extra, entries in data["project"]["optional-dependencies"].items():
        out[extra] = {_bare(one): one for one in entries}
    return out


def _manifest() -> dict:
    """`{bag: {distribution name}}`: `base` plus every extra of this manifest."""
    return {one: set(row) for one, row in _manifest_lines().items()}


def _toml() -> dict:
    """This `pyproject.toml` parsed; the suite skips when the reader cannot parse it."""
    if sys.version_info < (3, 11):
        pytest.skip("reading pyproject.toml needs tomllib (python 3.11+)")
    import tomllib                       # noqa: PLC0415 — stdlib from 3.11
    return tomllib.loads(MANIFEST.read_text(encoding="utf-8"))


def _bare(requirement: str) -> str:
    """The bare distribution name of a requirement line, spelled as the manifest spelled it."""
    for op in ("~=", "==", ">=", "<=", " @ ", ">", "<", ";"):
        requirement = requirement.split(op)[0]
    return requirement.strip()


def _print_map():
    """The map the laws are judged on: one line per folder, then one line per topic."""
    top, call = _by_folder()
    declared = _declared()
    print("=== folder -> third-party distributions ===")
    for folder in sorted(set(top) | set(call)):
        at_import = sorted({_distribution(one, declared) for one in top.get(folder, set())})
        at_call = sorted({_distribution(one, declared) for one in call.get(folder, set())}
                         - set(at_import))
        if at_import or at_call:
            print(f"{folder:<14} at-import={at_import} at-call={at_call}")
    print("=== topic -> libraries ===")
    for topic, names in _topics().items():
        print(f"{topic:<14} {names}")


if __name__ == "__main__":
    _print_map()
