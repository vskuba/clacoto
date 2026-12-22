# The stray-file gate — temp output belongs in /tmp

> It works as a Claude Code hook, shared across all projects, on three events of one
> session: `PreToolUse` Bash (cancel a stray write once), `UserPromptSubmit` (take the
> baseline of untracked files at the first prompt), `Stop` (a one-time reminder about new
> untracked files). The valve for the whole gate: `CLAUDE_GATE_STRAY_FILE_PASS=1` — in the
> environment, or prefixed on the Bash command itself (`tool/claude_hook_gate.md`).

## 1. Why a gate when the rule is written down

The owner's rule "temp files always go to /tmp" stood in the instructions, and still a
session root collected `it.txt` (`python -X importtime … 2> it.txt`), `err`, `err2`,
`err.txt`, a PNG probe screenshot — and `tool_`: an agent ran `import tool_` in **bash**,
and ImageMagick's `import` grabbed the screen into a file of that name. A reminder that
depends on the memory of the one it is addressed to does not work by design. Hence the
gate: it does not ask to remember, it stands in the path.

## 2. It cancels once, does not hold

     first attempt  → cancel + where the output belongs instead
     second attempt → let through

The memory key is the resolved target path; the memory lives a day outside the projects
(`~/.cache/claude_hook_gate_stray_file_seen.json`, the place is chosen by `claude_hook_gate_spot`).
A target that turned exempt (tracked, ignored, moved to /tmp) closes its episode: a later
stray write of the same name is cancelled again.

## 3. What it parses

The command is tokenized (`shlex` with punctuation characters — quotes honoured), cut into
simple commands by the shell separators, and `cd`/`pushd` segments move the effective
directory: `cd sub && cmd > f` writes `sub/f`. A `cd` argument expands `~` and environment
variables (with the hook's own environment); when the target stays dynamic — `cd $(…)`,
an unset `$VAR`, a variable set inside the same command — the effective directory cannot
be known, and relative targets after it are not judged. Output targets:

- redirects `>`, `>>`, `2>`, `&>`, `&>>`, `>|`, `>& file`;
- `tee [-a] FILE`;
- the output flags of a small evidence-based list: `curl -o/--output`, `wget -O/--output-document`,
  `pandoc -o/--output`, `gs -o/-sOutputFile=`, `script FILE`;
- for `convert`/`magick`/`ffmpeg` — the last argument (their output convention).

Heredoc bodies are skipped whole; a here-string word is data; an input redirect word is not
an argument. An unclosed quote — the gate stays silent (a silent gate is better than broken work).

Exempt: `/dev/*`, `/tmp/**`, `$TMPDIR/**`, process substitution, fd duplicates (`2>&1`),
dynamic targets, doc placeholders (`<file>`, `{file}` — before tokenization, so their angle
brackets never split into redirect operators), anything outside a git work tree, tracked
files (`git ls-files`), ignored files (`git check-ignore`), and the layer's artifact dirs
(`CLACOTO_ARTIFACT_DIRS` — `.clacoto/report/` and the legacy twin).

## 4. The `import` rule

A bash command whose first word (after env assignments and `cd … &&`) is `import`, while
ImageMagick's `import` is on PATH — cancelled once: in bash `import` is the screen grabber,
for Python use `python -c 'import …'`. The check is evidence-based: `import -version` must
name ImageMagick; a foreign `import` is not ours to explain.

## 5. The Stop backstop

Only inside git repos, silent when nothing new. The baseline is the untracked set
(`git status --porcelain -z --untracked-files=normal`) at the first prompt, kept in the gate
spot dir under the session id. New untracked + not ignored files — a reminder naming them:
delete, move to /tmp, or add to .gitignore if they are legit. A new untracked *directory* is
expanded into its files, so the artifact filter sees the real paths. One reminder per
episode (`stop_hook_active` and the nit budget both release the turn). No baseline (the hook
arrived mid-session) — take one and stay silent: holding what was not seen is a false stop.

## How to check

```bash
python3 -m pytest hooks/claude_hook/gate/claude_hook_gate_stray_file_test.py
```
