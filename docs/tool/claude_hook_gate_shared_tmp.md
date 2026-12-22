# The shared-temp gate — a delete that sweeps another session's live roots out of `/tmp` is refused

> A card that "cleans before the run" sees `/tmp` as its own; on a machine with concurrent sessions
> it is the one directory everyone shares. The gate stands at every `Bash`, reads the command as
> argv, and wakes only when a **delete** targets the shared temp family. The incident of 19.12:
> `rm -rf /tmp/clacoto-tests-sandbox-*` killed the live test roots of three concurrent cards.

## 1. The order, not a list of functions

The gate answers in milliseconds; it deletes nothing itself and never looks inside the targets.

     a command without a delete            → instant exit, silently
     a delete inside the session's scratch → code 0, the agent noticed nothing
     a delete, released by the valve       → code 0, the transcript shows the bypass
     a delete of the shared temp family    → code 2, the command does not run, the scratch is shown

## 2. A delete is an argv fact, not a substring

The command is read exactly as the test-sandbox gate reads it — the shared machinery of
`claude_hook/claude_hook_argv.py`: heredoc bodies cut, segments on the shell separators honoring
quotes, words with quotes honored, the program word the first word that is neither an option, an
assignment, a redirection, nor a launcher.

A delete happens when the program word is `rm`, `rmdir` or `unlink` (`sudo rm` — translucent
launcher — included), when `find` carries `-delete` over roots or `-exec rm`, or when a shell's
or an interpreter's `-c` text does (`bash -c "rm -rf /tmp/*"` is read like the command itself;
python code is scanned for `shutil.rmtree`/`os.remove`/`os.unlink`/`os.rmdir` calls). `echo rm -rf
/tmp/*`, a comment, a grep pattern and a heredoc body are mentions, not deletes.

## 3. When a target is "shared"

Each target is expanded (`$TMPDIR`, `${TMPDIR}`, `~`), normalized, and judged against:

    the session's own scratch — TMPDIR/TEMP/TMP of the environment plus the `temp_scratch`
                                extension point (below): under it, any name at any depth is free
    the shared roots          — `/tmp`, `/var/tmp`, the machine's temp root of `gettempdir()`

| Target under a shared root | Verdict |
|----------------------------|---------|
| the root itself — `/tmp`, `/var/tmp` | refused: a sweep of everything |
| a family name at any depth — `clacoto-tests-sandbox-*`, `pytest-of-*` | refused: live run roots of other sessions |
| a glob one level down — `/tmp/*`, `/var/tmp/build*` | refused: a top-level pattern reaches other sessions by design |
| the scratchpad root — `/tmp/claude-1000` | refused: it holds every session's scratchpads |
| a file under the scratchpad — `/tmp/claude-1000/x` | allowed: it belongs to the sessions of that uid |
| a literal path, not family — `/tmp/my-build` | allowed: the gate does not climb into ordinary work |

## 4. Whose scratch is "own"

`TMPDIR`, `TEMP`, `TMP` of the hook environment, plus the `temp_scratch` extension point: the
`claude_hook_ext_*` modules are asked, with the `session_id` of the hook payload, what scratch
directories belong to this session. A harness that gives every card a private temp directory names
it through that seam (`clacoto-dsh` does: `~/.dsh/tmp/<card>/tmp`); the gate itself stays
universal and knows no harness paths. No extension, no seam answer — the environment roots alone,
the check keeps working.

## 5. The valve

`CLAUDE_GATE_SHARED_TMP_PASS` lifts the check for one command, in either form the plumbing gives:
set in the environment, or carried by the command itself as a leading
`CLAUDE_GATE_SHARED_TMP_PASS=1 rm -rf /tmp/*`. The bypass is visible in the journal, like every
other gate's.

## 6. What the gate does not do

It does not see targets arriving by stdin (`xargs rm < list`), does not read script files (`bash
cleanup.sh` is opaque), and cannot know where a session-exported variable points beyond the hook's
own environment. The misses are cheap next to the incident; the valve covers the legitimate sweep.
