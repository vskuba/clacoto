# Where to start — clacoto in your project

> The common layer attaches in a minute and unfolds over an evening. Here is the full path:
> submodule → search over your own modules → your own tools → recipes → journal and
> hooks. Every command in the file was run; substitute your own names where they
> are written in angle brackets.

## 1. Attaching: submodule and one command

```bash
cd <your-project>
git submodule add https://github.com/vskuba/clacoto .clacoto/core
.clacoto/core/src/clacoto/project/bin/cct_setup --claude-hooks
git add -A && git commit -m "Clacoto: agent tools"
```

That is all. `cct_setup` makes the project ready by itself, from a bare directory with no
`.clacoto/`, no venv, no Claude Code settings:

- it unfolds `.clacoto/` (the entry point `bin/cct`, the `core/` layer, `src/` with a search
  class and an example tool with a test, configs) — touches nothing of yours, lists what it created;
- it creates the project's `.venv` and installs `.clacoto/core/requirements-tools.txt` into
  it (`uv` if it is in PATH, else `python3 -m venv` + pip); `--no-venv` — diagnosis
  only, no install;
- it appends Claude Code hooks to `.claude/settings.local.json` (the commands — through the
  project's `.venv/bin/python`; other hooks and keys stay byte for byte) and grants the
  agent the right to call without asking read-only only — `find` and `list`; running the tools
  themselves is still confirmed by a person: a tool can touch the database;
- it writes a "search first" section into `CLAUDE.md`;
- it prints a readiness checklist: ✅ what is there, ❌ what to fix (with the fixing command),
  ➖ what is optional. An exit without ❌ is zero, idempotently: a repeated run
  adds only what is missing and refreshes what is stale.

Then — ordinary work: `cct find "<words>"`, the command list is in
`docs/guide/project_tools.md`.

A colleague cloning the project needs only a recursive clone and the same command —
the hooks live in the uncommitted `.claude/settings.local.json`, setup creates
them:

```bash
git clone --recursive <repository>
cd <repository> && .clacoto/core/src/clacoto/project/bin/cct_setup --claude-hooks
```

(a clone without `--recursive` is fixed by `git submodule update --init --recursive`).

If the layer is already in the project but lies the old way — as a `clacoto/` or `py_modules/`
submodule in the root — the move is one command: `cct migrate` shows the plan,
`--apply` executes: `git mv` into `.clacoto/core`, `.gitmodules`, paths in texts (including
container `/app/clacoto`), removal of the former compat symlink; running docker containers
with old `PYTHONPATH`/mounts the tool names separately — they are worth restarting.

To detach the layer back — delete its hooks from `.claude/settings.local.json` (setup
leaves `settings.local.json.bak-*` before editing — you can return to it) and:

```bash
git submodule deinit -f .clacoto/core
git rm -f .clacoto/core && git rm -f .gitmodules
rm -rf .git/modules/.clacoto/core
```

The unfolded `.clacoto/` stays — it is yours, delamination decides it itself;
search and most tools stay callable through the project's `.venv/bin/python`, which holds the
`clacoto-tools` dependency installed by `cct_setup` (the heavy halves — `ai_vision`, `pdf_` —
need their optional extras and load lazily, see `docs/readme.md`, §Dependencies).

## 2. Search over your own modules: `ToolFindProject` + `cct`

`tool_find` sees only the root it was launched from. So that search knows your
modules too, a search class is created in the project — a descendant of `ToolFindProject`
(`src/clacoto/tool_/tool_find_project.py`) and an entry point `cct` — with one common name
in all projects.

All of this at once is created by one command: `.clacoto/core/src/clacoto/project/bin/cct_setup` unfolds
`cct`, the search class, an example tool with a
test and the configs, then prints a checklist of what else is left (keys, hooks, reranker);
idempotent, touches what exists. The device of the entry point,
its commands and the `.clacoto/tools/` rules — `docs/guide/project_tools.md`; here — what is inside and how
to edit by hand.

### 2.1 The class

The file `.clacoto/tools/clacoto_/clacoto_find.py` (the path is fixed — the dispatcher looks for the class there):

```python
"""The project's tool search: the clacoto common layer + our own modules."""
from pathlib import Path

from clacoto.project.project import clacoto_tool_dirs
from clacoto.tool_.tool_find_project import ToolFindProject, tool_find_project_main

ROOT = Path(__file__).resolve().parents[2]


class ClacotoFind(ToolFindProject):
    def roots(self):
        return clacoto_tool_dirs(ROOT)   # directories whose subfolders are namespaces

    # def local(self, query, limit):  — optional: what tool_find does not index
    #     ...                          (your own registries, a docstring's first line)


if __name__ == '__main__':
    tool_find_project_main(ClacotoFind)
```

There is one mandatory method — `roots()`: the entry name is common (`cct`), the
class has nothing to name. Ranking, layer gluing, fallback without the common layer, `--map` and argument
parsing — in the base.

### 2.2 The entry point

The entry `cct` — the same in every project, the project name is irrelevant in it
(it is in `CLACOTO_NAME`, §7). Today the plugin places it on PATH (`bin/cct` at the plugin
root) and calls the dispatcher by its canonical name; the classic project-local body below
is the form `migrate` knows:

```bash
#!/usr/bin/env bash
# The project's tool entry point: cct <module> [args…]
# The file is identical in all projects — the project name is irrelevant here, it is in CLACOTO_NAME.
# A short name is looked up in .clacoto/tools/ (in un-migrated ones — in .clacoto/, project_ai/ or
# src/) as <name>.py, then <name>_.py; a dash is the same as an underscore.
# A full `ns_.module` — as is; Clacoto's modules are called by the same name.
# `list` — all tools, `find "<what you need>"` — word search (yours first),
# `usage` — run statistics. The mechanics — Clacoto: src/clacoto/project/project_tools.py.
# The interpreter: CLACOTO_PYTHON, else the project's .venv, else python3.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PY="${CLACOTO_PYTHON:-}"
if [ -z "$PY" ] && [ -x "$ROOT/.venv/bin/python" ]; then PY="$ROOT/.venv/bin/python"; fi
[ -n "$PY" ] || PY=python3
export PYTHONPATH="$ROOT/.clacoto:$ROOT/.clacoto/core${PYTHONPATH:+:$PYTHONPATH}"
exec "$PY" -m clacoto.project.project_tools --root "$ROOT" "$@"
```

`chmod +x cct`, and search lives in the project:

```bash
cct find "one-off query to a database"
cct find --map         # the map of namespaces and topics
```

The launch line in finds' print takes from here too: next to the root it first looks for the
common name `cct`, then — the single runnable script (or the search
class named its own entry point — for old projects); the find prints as
`cct <module>`, else — `python3 -m <module>`.

## 3. Your own tools: `.clacoto/tools/<ns>_/`

A project tool is an ordinary module-function in a namespace folder with CLI parsing:

```python
# .clacoto/tools/<yours>_/hello_.py
"""Say hello to a person; CLI: cct hello_ Vasya.

Search: say hello, greet a person, greeting by name
"""
import argparse
import sys


def hello_greet(name: str) -> str:
    """Say hello to a person by name.

    Search: greet a person by name, hello greeting
    """
    return f'Hello, {name}!'


def _main(argv) -> int:
    ap = argparse.ArgumentParser(prog='hello_', description='Say hello to a person')
    ap.add_argument('name', nargs='?', default='world')
    print(hello_greet(ap.parse_args(argv).name))
    return 0


if __name__ == '__main__':
    raise SystemExit(_main(sys.argv[1:]))
```

The naming and layout rules — `docs/rule/pattern_tool.md`, the one shape; `cct code_.code_lint`
checks it. A public function's docstring is the only thing search reads at the function level,
therefore "Say hello to a person by name" matters more than
`hello_greet(hello: str) -> str`. Search will find it from its own
root by itself, without registration; the output will carry the root's label and the launch line.

A `Search: …` line is **required**, at both levels — the module docstring and every public
function (`docs/rule/english_style.md` §3, `docs/tool/tool_find.md` §"Search") — and a runnable tool keeps
its test next door: `hello__test.py` beside `hello_.py`.

## 4. Recipes: saved chains of steps

A recipe is a saved answer to "what closes such a task", when the chain is
nontrivial (order, a hidden step, a context choice). They live in the personal folder
`.recipe/` of your project and do not enter git.

```bash
PYTHONPATH=".clacoto:.clacoto/core" python3 -m clacoto.tool_.recipe.tool_recipe_save \
    --task 'greet the client and write it to the journal' \
    --step 'say hello=<yours>_/hello_.py:hello_greet' \
    --why order --why-text 'the record must go after the greeting'
```

The rules worth knowing before the first save:

- **The `--step` format**: `step text=path/to/module.py:function_name`. The path is
  relative to the search root (a tool directory needs no prefix: an extra directory path
  is trimmed from links by itself, other broken paths — a refusal with a literate line, not a silent
  "dead" step).
- **`--why` is mandatory**: `hidden_step`, `context_choice`, `order` or `split` +
  `--why-text` in words. Storing does not improve a chain search finds anyway.
- **`--force`** — save even if the check against search said "it will be found anyway";
  otherwise such a case is exit code 1 without a record.

A recipe shows itself: `cct find` finds the task — the relevant live recipes (at most two)
print after the finds; a dead step is marked, and a recipe whose every step is outdated is not
shown (`src/clacoto/tool_/recipe/`).

## 5. The agent chooses: numbered choices instead of a reranker

Search does not ship a reranker model. When the top result is weak or ambiguous (the runner-up is
within `search.ambiguous_margin`, default `1.5` of the top weight), the `PostToolUse` hook lists
the top `search.choices_k` (default `3`) candidates as numbered choices — tool, one-line
description, ready `cct <module>` run line — and tells the agent: "pick one of these and run it,
or reply that none fits". The agent picks in its normal next step; the hook writes no separate
model call, no subprocess and no network request.

The choice is captured mechanically: the next Bash call that runs `cct <module>` or imports a
listed tool journals `find.choice` with `outcome: chosen:<tool>`, its rank and the search's id,
and the next similar query reads that tool from memory with `(from memory)`. A turn that ends
without using a listed tool closes the pending choice as `none_fit` — the miss signal used by the
tool loop and the dashboard's Search page — but the search stays open for a bounded link window
(`search.choice_link_minutes`, default `15`; `search.choice_link_calls`, default `5`; same
session, until the next find). A later run of an offered candidate writes `used_after_pick` with
its rank, overriding the earlier `none_fit`, and `cct usage` counts the search as followed. The
full protocol and the settings sit in `docs/tool/tool_find.md` §6.5; the universal optional
`ai_/ai_llm_rerank.py` client remains for other callers, but nothing in search imports or calls it.

## 6. Semantic search: the synonym extra pass

Lexical misses "send a pic" when the docstring says "upload an
image". The extra pass encodes the query and the inventory with the bge-m3 model (int8, ONNX, CPU) and
adds finds lexical would not let through. What is needed:

```bash
pip install onnxruntime tokenizers     # the model is not part of pip
```

The model — `gpahal/bge-m3-onnx-int8` (~560 MB), downloaded once and taken from
the huggingface cache (`~/.cache/huggingface/hub/models--gpahal--bge-m3-onnx-int8`):

```bash
hf download gpahal/bge-m3-onnx-int8   # or huggingface-cli download, whichever is convenient
```

The check is the search output itself: until the extra pass turns on, the first line in stderr
is `tool_find: semantic top-up skipped: <reason>`; when the model and the
packages are in place, the line is gone, and a `by meaning:` block appears under the finds.

```bash
PYTHONPATH=.clacoto/core python3 -m clacoto.tool_.tool_find "find similar pictures" 2>&1 | head -3
```

The valve `TOOL_FIND_SEMANTIC=0` — switch the extra pass off without deleting the model (useful when
investigating "why search got weird").

## 7. Configuration: `.env` and `.env.local`

The layer's keys are read via `config_.config_get` (on top — `.env`, over it the
optional `.env.local` of your machine; the overlay beats everything). The files live in the
**root of the project** clacoto is attached to as a submodule:

```bash
# <your-project>/.env.local
TOOL_FIND_ROOTS=<your-project>/.clacoto/tools  # separator os.pathsep
```

The values worth keeping in `.env` (empty — the function is off or takes
the default):

| Key | What it turns on |
|------|--------------|
| `TOOL_FIND_ROOTS` | extra search roots, `os.pathsep` |
| `TOOL_FIND_SEMANTIC` | `0` — kills the semantic extra pass (§6) |
| `TOOL_USAGE_OFF` | `1` — kills the statistics journal (§8) |
| `CLACOTO_NAME` | the project's name for the journal and captions; empty — the root folder's name (§2, docs/guide/project_tools.md §7) |

`CLACOTO_PYTHON` — not from here: `cct` itself reads it before starting Python,
from the shell environment, not from `.env` (§2.2).

## 8. Journals and statistics

Two journals lie in `~/.cache` and write silently, with no failure outward:

- `~/.cache/tool_usage/usage.jsonl` — tool launches with exit codes
  (`src/clacoto/tool_/tool_usage.py`; `TOOL_USAGE_OFF=1` switches it off, `TOOL_USAGE_FILE` changes the path).
- `~/.cache/claude_recipe_show/recipes.jsonl` — search shows; from it a hook
  shows the person new recipes (§9).

The summary is one command (by default under the project's name from git):

```bash
PYTHONPATH=.clacoto/core python3 -m clacoto.tool_.tool_usage --days 7
PYTHONPATH=.clacoto/core python3 -m clacoto.tool_.tool_usage --days 0 --project <name>
```

## 9. Claude Code hooks: gates and hints

The layer's hooks are plain stdin/stdout JSON, living in `hooks/claude_hook/`. Setup creates them:

```bash
.clacoto/core/src/clacoto/project/bin/cct_setup --claude-hooks        # into the project's .claude/settings.local.json
.clacoto/core/src/clacoto/project/bin/cct_setup --claude-hooks=user   # or globally, into ~/.claude/settings.json
```

The commands are written as absolute paths, the interpreter — **the project's
python (`.venv/bin/python`)**, not "whichever came along": a hook sees the same dependencies as
the project's tools. A repeated setup starts no duplicates and does not touch other hooks, while
the interpreter in its own records it refreshes if the venv moved. Edits — a JSON merge with
a backup `settings.local.json.bak-*`.

By hand is also possible — the template below (a global one attaches to `~/.claude/settings.json`
and works in all projects; `<home>` is your home directory, from which each project's clacoto
is visible — if there are several checkouts, take one, the canonical one). Here
the interpreter — a python with the layer's dependencies: the hooks' core is enough with `python3`, but where
a hook calls project modules, that project's venv is more reliable:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Write|Edit|MultiEdit|NotebookEdit",
        "hooks": [{"type": "command",
                   "command": "python3 .clacoto/core/src/clacoto/clacoto/clacoto_hook.py 'PreToolUse:Write|Edit|MultiEdit|NotebookEdit'"}]
      },
      {
        "matcher": "Bash",
        "hooks": [{"type": "command",
                   "command": "python3 .clacoto/core/src/clacoto/clacoto/clacoto_hook.py PreToolUse:Bash"}]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Bash",
        "hooks": [{"type": "command",
                   "command": "python3 .clacoto/core/src/clacoto/clacoto/clacoto_hook.py PostToolUse:Bash"}]
      },
      {
        "matcher": "Write|Edit|MultiEdit",
        "hooks": [{"type": "command",
                   "command": "python3 .clacoto/core/src/clacoto/clacoto/clacoto_hook.py 'PostToolUse:Write|Edit|MultiEdit'"}]
      }
    ],
    "UserPromptSubmit": [
      {
        "matcher": "",
        "hooks": [
          {"type": "command", "command": "python3 .clacoto/core/src/clacoto/clacoto/clacoto_hook.py UserPromptSubmit"}]
      }
    ],
    "Stop": [
      {
        "matcher": "",
        "hooks": [
          {"type": "command", "command": "python3 .clacoto/core/src/clacoto/clacoto/clacoto_hook.py Stop"}]
      }
    ]
  }
}
```

One command per event — the core dispatcher, `clacoto/clacoto/clacoto_hook.py`: it reads one
call's stdin once and runs the checks of that event in the order of its table (the first deny
stops the call; a check's stumble does not mute the rest; `PostToolUse:Bash` — the recipe hint
and the `tool_usage` journal, `PreToolUse:Bash` — search-first, the deploy gate and the stray
file). The separate check commands still work, just each call raises one more interpreter and
parses stdin afresh; `setup --claude-hooks` writes the dispatcher, replacing its own former
records — the separate files and the old `claude_hook_dispatch.py pre-write` groups — along
the way. `CLACOTO_HOOK_CHECKS` and `CLACOTO_HOOK_EVENTS` in that module are the registration:
`hooks/hooks.json`, these settings entries and the `hooks` check all read them, so an event is
wired by a row there, not by a hand-written JSON.

- `claude_hook_gate_find_first.py` (`PreToolUse`) — before a code edit and before
  a command the agent must search for a ready one (`tool_find`/`cct find`/a skill),
  otherwise the call is canceled with one hint show. A one-off pass valve:
  `CLAUDE_GATE_FIND_FIRST_PASS=1` — in the session environment, or prefixed on the Bash
  command itself.
- `claude_hook_gate_tool_exists_check.py` (`PreToolUse` on the write matcher) — searches the code being written for craft
  signs (`tool_instead`: ssh, dumps, a browser…) and finds a ready one — a cancel with
  candidates; a second call on the same file passes.
  The valve: `CLAUDE_GATE_TOOL_EXISTS_CHECK_PASS=1`.
- `claude_hook_gate_deploy.py` (`PreToolUse` on `Bash`) — the deploy: recognizes the deploy command by its text
  (git global options included: `git -c a=b push` is a push) and does not let through with "stop"
  finds. The valve: `CLAUDE_GATE_DEPLOY_PASS=1` — in the session environment, or prefixed on the
  deploy segment of the command itself; a release by the command valve is named in the hook's
  `allow` output, so the transcript shows the bypass.
- `claude_hook_gate_stray_file.py` (`PreToolUse` on `Bash`, `UserPromptSubmit`, `Stop`) — temp output belongs
  in /tmp: a redirect/`tee`/tool output into the work tree (untracked, not ignored, not an artifact
  dir) is canceled once with a `/tmp/<name>` suggestion; `import` as the first word of a bash command
  is explained as ImageMagick's screen grabber. At the first prompt it takes a baseline of untracked
  files; at turn end new ones get a one-time reminder (delete, move to /tmp, or .gitignore).
  The valve: `CLAUDE_GATE_STRAY_FILE_PASS=1` — in the session environment, or prefixed on the
  command itself.
- `claude_hook_gate_code_review.py` — a batch of 3+ code files: check what was touched against
  `rule/code.md` (does not cancel the edit). The valve: `CLAUDE_GATE_CODE_REVIEW_PASS=1`.
- `claude_hook_recipe_show.py` (`post-bash`) — shows the person recipes found by
  search (from the journal §8, a cursor over sessions).
- `claude_hook_tool_usage.py` (`post-bash`) — tool launches from agent commands —
  into the journal §8.
- The session hooks (the `t `/`g `/`l ` prefixes in a message: a session name and session
  goals) graduated with the session machinery — the session extension plugin registers
  its own (`docs/guide/ecosystem.md`); setup writes none of them.

The gates are only those apt without knowing your project; the rest (recon by
background subagents, layout acceptance by a frame) — optional plugin groups,
turned on to taste: any plugin depending on clacoto gets a floor in its own
`hooks/` and `scripts/` (the extension points — `docs/tool/claude_plugin_ext.md`).

**Checking a hook without Claude Code** — feed the hook its stdin JSON by hand
(the expected result is in the comment):

```bash
# tool_usage: a module run — a line in ~/.cache/tool_usage/usage.jsonl:
echo '{"session_id":"s1","cwd":"<your-project>","tool_name":"Bash","tool_input":{"command":"PYTHONPATH=.clacoto/core python3 -m <yours>_.hello_ Vasya"}}' \
  | python3 .clacoto/core/hooks/claude_hook/claude_hook_tool_usage.py

# recipe_show: find something with the same session, then call the hook — it shows "Search: …":
CLAUDE_CODE_SESSION_ID=demo cct find "<anything>" >/dev/null
echo '{"session_id":"demo","cwd":"<your-project>","tool_name":"Bash","tool_input":{"command":"cct find"}}' \
  | python3 .clacoto/core/hooks/claude_hook/claude_hook_recipe_show.py   # a systemMessage with the find

# find_first: a transcript with no search trace (as a fresh line!) and a path not from drafts —
# a call cancel, code 2; ⚠ the gates count /tmp/... and scratchpad/ paths as drafts:
NOW=$(date -u +%Y-%m-%dT%H:%M:%S.000Z)
echo '{"type":"assistant","timestamp":"'$NOW'","message":{"content":[{"type":"tool_use","name":"Bash","input":{"command":"grep -rn db_ .clacoto"}}]}}' > /tmp/tr.jsonl
echo '{"session_id":"s2","cwd":"<your-project>","tool_name":"Write","tool_input":{"file_path":"<your-project>/new_mod.py","content":"x"},"transcript_path":"/tmp/tr.jsonl"}' \
  | python3 .clacoto/core/hooks/claude_hook/gate/claude_hook_gate_find_first.py; echo "exit=$?  # 2"

# tool_exists_check: code with a craft sign (here — an ssh script) — candidates, code 2:
printf '%s' '{"session_id":"s3","cwd":"<your-project>","tool_name":"Write","tool_input":{"file_path":"<your-project>/remote_.py","content":"subprocess.run(\"ssh host bash -s\", shell=True)"}}' \
  | python3 .clacoto/core/hooks/claude_hook/gate/claude_hook_gate_tool_exists_check.py; echo "exit=$?  # 2"

# deploy: an ordinary command — silent, code 0 (the gate wakes only on a deploy command):
echo '{"session_id":"s4","cwd":"<your-project>","tool_name":"Bash","tool_input":{"command":"ls -la"}}' \
  | python3 .clacoto/core/hooks/claude_hook/gate/claude_hook_gate_deploy.py; echo "exit=$?  # 0"
```

Substitute your own paths and names. The gates remember what was shown (the memory is in
`~/.cache/claude_hook_gate_*`): a second call on the same file passes.
More on the hook's agreement (stdin, exit codes, the transcript) —
`docs/reference/claude_hooks.md` and `tool/claude_hook.md`.

## 10. The project's CLAUDE.md: "search first"

A short block in the project's `CLAUDE.md` reminds the agent of the layer before the first line of code:

```markdown
## clacoto

Before writing a function — look for a ready one: `PYTHONPATH=.clacoto/core python3 -m
tool_.tool_find "<what you need>"` (or `cct find`). Not found — write your own in
`.clacoto/tools/<ns>_/` with a docstring search will read. The layer's rules — `.clacoto/core/docs/`.
```

## 11. Frequent rakes

- **`ImportError: No module named 'tool_'`** — no `PYTHONPATH` (in the project —
  `.clacoto/core`, with your own modules — `.clacoto/tools`; un-migrated ones also work with the
  former directories and the former `clacoto`, `py_modules`); from a checkout — run from its root.
- **Search does not see my modules** — the wrong root: `roots()` must point at the
  directory whose subdirectories are namespaces (`.clacoto/tools`, in un-migrated ones — the former too),
  not at the repository's root;
  the "Search roots:" header shows what really went through search.
- **There are finds, but no `cct` in the launch line** — `bin/` has no file with the
  common name: a single script calls itself, and if there are several scripts and none
  is marked as the dispatcher (the content does not reference `tool_`/`-m`) — an honest
  `python -m`; in old projects the entry point was named by `entry()`.
- **Recipes do not show** — they are personal (`.recipe/` does not enter git and from
  another machine they are absent); they are sought by roots — empty `--root` comparisons
  pass silently.
- **A hook is silent** — check the path in `settings.json` (it fixes the checkout the gate
  runs from) and the python in the command: project hooks use the project's
  `.venv/bin/python` (rerunning `setup --claude-hooks` refreshes it if the
  venv moved), user hooks — a python with the layer's dependencies.
- **No numbered choices appear** — the result may be confident and unambiguous; check
  `search.ambiguous_margin` and `search.choices_k` on Settings → "Search & memory", and that the
  `PostToolUse` Bash hook is installed (`docs/tool/tool_find.md`, §6.5). The link window knobs are
  `search.choice_link_minutes` and `search.choice_link_calls` in the same group.

How the installed plugin itself is built, updated and released — [`tool/deploy_integrate.md`](../tool/deploy_integrate.md).
