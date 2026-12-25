# Claude Hook Plumbing — command argv, the retired dispatcher and widget states

> Three small modules that the hook layer shares: one reads a shell command as argv,
> one keeps the retired group entry harmless, and one names every state a hook widget can show.

Search: hook argv parser, retired hook group notice, hook widget states, shell command segments

## 1. Purpose

`claude_hook_argv.py` answers two questions for every `Bash` gate: which words form each
command segment, and which word is the program. `claude_hook_dispatch.py` is the old
group entry point; it only prints where the checks went. `claude_hook_widget_states.py`
declares the explicit state names of the core hook widgets so contract tests can require a
sample for each state.

## 2. Commands

```bash
PYTHONPATH=src:hooks:. python3 src/clacoto/hook_/claude_hook/claude_hook_dispatch.py pre-bash
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/claude_hook_argv_test.py
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/claude_hook_dispatch_test.py
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/tests/claude_hook_widgets_test.py
```

The retired dispatcher reads stdin and writes one notice to stderr; it always exits `0`.

## 3. How it works

### 3.1 `claude_hook_argv.py`

`claude_hook_argv_split(text)` cuts heredoc bodies first, then splits the rest on `;`, `&&`,
`||`, `|`, `&` and newlines while honouring quotes. `claude_hook_argv_words(segment)` turns
one segment into words: quoted text stays one word and quote escapes are removed.
`claude_hook_argv_program(words)` returns the first word that is not an option, a
redirection, an assignment or a translucent launcher. Launchers include `command`, `doas`,
`env`, `exec`, `nice`, `nohup`, `pkexec`, `sudo`, `stdbuf`, `systemd-run`, `time`, `timeout`,
`watch` and `xargs`; the program after them is the one judged.

`claude_hook_argv_is_shell` recognises `bash`, `csh`, `dash`, `fish`, `ksh`, `sh`, `tcsh`
and `zsh`; `claude_hook_argv_is_interpreter` recognises `python` and `pypy` names with
version suffixes. `claude_hook_argv_c_texts` extracts the text after a shell or interpreter
`-c` option. The module does not expand variables or globs; a gate that judges paths does
its own expansion.

### 3.2 `claude_hook_dispatch.py`

The retired group names are `pre-write`, `pre-bash` and `post-bash`
(`CLAUDE_HOOK_DISPATCH_RETIRED`). A stale settings entry calls this file with one of them;
`claude_hook_dispatch_main` reads the pipe, prints
`the clacoto group dispatcher is retired — the core dispatcher answers these events now`
(plus `(and "<group>" was never a group)` for an unknown name and the setup hint), and
returns `0`. It imports no check and decides nothing. The launcher does not count it as a
registration, so the plugin route still runs the checks in its place.

### 3.3 `claude_hook_widget_states.py`

`CORE_WIDGET_STATES` maps each hook to its declared states: `find_first`, `tool_exists`,
`tool_shadow`, `code_review`, `shared_tmp`, `test_sandbox`, `deploy`, `stray_file`,
`recipe_show`, `loop`, `outcome` and `tool_stats`. `claude_hook_widget_states_core(hook)`
returns one tuple. For each hook the module also exports
`claude_hook_widget_<hook>_states()` and `claude_hook_widget_<hook>_state(value)`.
The resolvers read the decision fields (`block`, `why`, payload keys); `tool_stats` also
looks for the saved-report marker in its suffix, and `recipe_show` renders its message to
detect the `…` cut line. The remaining states do not depend on rendered prose.

## 4. Known problems

- `claude_hook_argv` sees names, not values: a program assembled through a variable or a
  glob is invisible to it.
- A heredoc terminator inside an unusual quoting form can leave body text in the segments.
- The retired dispatcher always passes. It is a compatibility notice, not a checkpoint.
- A widget state that no sample reaches is a contract-test failure, not a runtime error.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          031bf633
claude_hook_argv 62dddad1
claude_hook_dispatch f1e41dd8
claude_hook_widget_states d48f9a3a
-->
