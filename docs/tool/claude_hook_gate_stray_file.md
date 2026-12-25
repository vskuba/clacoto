# Stray-file gate — temp output belongs in /tmp, not the project root

> The gate parses a `Bash` command for output targets and cancels the first write that
> would leave an untracked file in a git work tree. At the first prompt it takes an
> untracked-file baseline, and at `Stop` it gives one reminder about new files.

Search: stray file gate, temp output in project, output target parser, untracked file reminder

## 1. Purpose

`src/clacoto/hook_/claude_hook/gate/claude_hook_gate_stray_file.py` makes the "temp files always go
to /tmp" rule stand in the path. The command is parsed for redirects, `tee`, tool output
flags and the ImageMagick `import` screen grabber. A target that would appear untracked and
not ignored in a git work tree is cancelled once. A session root can collect `it.txt` from
`python -X importtime … 2> it.txt`, `err`, `err2`, `err.txt` or a PNG screenshot; a shell
`import tool_` can let ImageMagick's `import` grab the screen into a file of that name. The gate's remark and
its Stop reminder are widgets (`claude_hook_gate_stray_file_widget`,
`claude_hook_gate_stray_file_stop_widget`) drawn with `widget_plain`. The
`Stop` half reminds the agent about new untracked files that appeared during the session.

## 2. Commands

```bash
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/gate/claude_hook_gate_stray_file_test.py
echo '{"tool_name":"Bash","tool_input":{"command":"echo hi > out.txt"},"cwd":"."}' | PYTHONPATH=src:hooks:. python3 src/clacoto/hook_/claude_hook/gate/claude_hook_gate_stray_file.py
```

The hook card is `PreToolUse`, matcher `Bash`, budget 100 ms, valve
`CLAUDE_GATE_STRAY_FILE_PASS`. The dispatcher also runs this function on
`UserPromptSubmit` and `Stop`.

## 3. How it works

### 3.1 Output targets

The command is cut into simple commands with `shlex` punctuation characters; heredoc
bodies and here-strings are skipped, and an unclosed quote makes the gate silent. A
`cd`/`pushd` segment moves the effective directory; an unresolvable `cd` makes relative
targets after it exempt. `~` and environment variables expand from the hook environment.
Recognised targets: redirects `>`, `>>`, `2>`, `&>`, `&>>`, `>|`, `>& file`; `tee [-a]
FILE`; `curl -o/--output`, `wget -O/--output-document`, `pandoc -o/--output`,
`gs -o/-sOutputFile=`, `script FILE`; and the last argument of `convert`, `magick` and
`ffmpeg`. A quoted redirect is text, not an operator.

Exempt: `/dev/*`, `/tmp/**`, `$TMPDIR/**`, process substitution, fd duplicates (`2>&1`),
dynamic targets, placeholders such as `<file>` and `{file}`, anything outside a git work
tree, tracked files, ignored files (`git check-ignore`), and the artifact dirs
(`.clacoto/report/` and its legacy twin). `cd sub && cmd > f` writes `sub/f`, because the
effective directory moves with the `cd`. `import` as the first word of a bash command, when `import -version` names
ImageMagick, is cancelled with the Python hint; a foreign `import` is not.

### 3.2 Cancel once

The memory key is the resolved target path, stored through `claude_hook_gate_spot` at
`~/.cache/claude_hook_gate_stray_file_seen.json` for a day. The first attempt records the key and refuses; the second identical attempt passes.
A target that became exempt (tracked, ignored, moved to `/tmp`) closes its episode, so a
later stray write of that name is cancelled again. The scratch suggestion uses
`CLAUDE_SESSION_SCRATCH_DIR` when set, otherwise `/tmp`.

The refusal starts:

`Cancelled by the stray-file gate — one time only: the command writes temp output`

`into a git work tree, where it litters the project root. Temp files belong in /tmp.`

It lists each target as `<target>  →  use <scratch>/<name> instead`, or explains the
`import` screen grabber. It ends with the retry note and the valve sentence
`The valve for an extreme case: CLAUDE_GATE_STRAY_FILE_PASS=1 — in the session environment, or prefixed on the command itself.`

### 3.3 The Stop backstop

Only inside a git repo. `UserPromptSubmit` stores the untracked set
(`git status --porcelain -z --untracked-files=normal`) under the session id. At `Stop`,
new untracked and not ignored files are compared with that baseline; a new untracked
directory is expanded into its files, and artifact paths are filtered. The reminder lists
up to 20 files (`CLAUDE_HOOK_GATE_STRAY_FILE_LIST`), then `… and N more`, and says the
files belong in `/tmp` or should be committed or ignored. One reminder per episode;
`stop_hook_active` and the nit budget release the turn. No baseline takes one and stays
silent.

The shared valve and memory rules are in [`claude_hook_gate.md`](claude_hook_gate.md).

## 4. Known problems

- The parser sees command text; a target written by a script, a program or a dynamic
  variable is invisible.
- A `cd` the gate cannot resolve exempts relative targets after it by design.
- The `import` check depends on the PATH's `import` answering `-version` with ImageMagick.
- The reminder is a `Stop` block, not a hard hold; the next stop is released.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          4fe43601
claude_hook_gate_stray_file e7995943
-->
