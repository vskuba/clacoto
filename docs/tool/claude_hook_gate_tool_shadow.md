# Tool-shadow gate — show the hidden twin of a same-named Python file

> Same-named packages from the project and the common layer merge into one namespace, but
> the earlier floor wins and the later copy is never imported. This gate shows that hidden
> twin and cancels the write once.

Search: tool shadow gate, hidden twin package, same-named python file, layer merge checkpoint

## 1. Purpose

`src/clacoto/hook_/claude_hook/gate/claude_hook_gate_tool_shadow.py` checks a `.py` write against the
package directories the import machinery will see. It asks
`clacoto_tools.path.clacoto_path_shadowing` for rows where the written file is the hidden
copy or the winner of a same-named module, or where a new `__init__.py` would hide a living
`__init__.py` with code. On the first finding it cancels the write once with the twins
listed. It reports the file tree, not the file's text. The twin remark is a widget
(`claude_hook_gate_tool_shadow_widget`) drawn plain by `widget_plain`.

## 2. Commands

```bash
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/gate/claude_hook_gate_tool_shadow_test.py
echo '{"tool_name":"Write","tool_input":{"file_path":"/project/pkg/mod.py"}}' | PYTHONPATH=src:hooks:. python3 src/clacoto/hook_/claude_hook/gate/claude_hook_gate_tool_shadow.py
```

Card values: event `PreToolUse`, matcher `Write|Edit|MultiEdit|NotebookEdit`, budget
100 ms, valve `CLAUDE_GATE_TOOL_SHADOW_PASS`.

## 3. How it works

### 3.1 Roots and blindness

The roots are the project's tool directories from `clacoto_tool_dirs(Path.cwd())`, then the
layer root from `clacoto_path_layer_root()`, then the topic directories and the extension
floor directories when available. Only `.py` files are checked. Blind paths are those
containing `scratchpad/`, `/.venv/` or `node_modules/`, the `CLACOTO_SUBMODULE_HOME` prefix,
the layer's `src/clacoto/hook_/claude_hook/gate/` directory, and path components equal to the layer
submodule directories (`CLACOTO_SUBMODULE_DIR`, `PROJECT_LEGACY_SUBMODULE_DIR`). The
project floors and the project's own tools are not blind.

### 3.2 What is reported and how it cancels

The two row kinds are `module` (a same-named module in a same-named package on another
floor) and `init` (a `__init__.py` with code that a new `__init__.py` would hide). A per-path record in
`~/.cache/claude_hook_gate_tool_shadow_seen.json` (found via `claude_hook_gate_spot`) keeps
the shown state for a day. One ask per file (`CLAUDE_HOOK_GATE_TOOL_SHADOW_ASKS`). No rows forgets the episode,
so a twin that moves away and returns is shown again. A non-`.py` path, a blind path, an
already shown file and a valve pass silently.

The refusal starts:

`The write is cancelled by the checkpoint of the common layer — one time only.`

`A same-named package lives on several floors; the same-named file inside it is`

`imported from the earlier floor only. The twin here:`

It lists each row as
`* <kind> \`<package>\`: \`<hidden>\` — never imported, \`<winner>\` wins`, then says to
open the hidden copy, rename the new one, or move the package into its own namespace, and
that a repeat write passes. The answer is
`{'permissionDecision': 'deny', 'permissionDecisionReason': ...}`. See
[`claude_hook_gate.md`](claude_hook_gate.md) for the shared valve and memory policy.

## 4. Known problems

- Edits are checked too, not only creation: editing an existing hidden twin also triggers
  the row while it remains hidden.
- The suffix check is case-sensitive; `.PY` is not looked at.
- The blind list uses substring checks for five paths and path components for the layer
  directories.
- A memory write that fails can leave every attempt looking like the first.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          d0596d2f
claude_hook_gate_tool_shadow dd75adbb
-->
