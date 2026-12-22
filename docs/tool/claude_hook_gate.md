# Claude Gate — the interruption policy: valve, budget, memory

> "What to check" is each gate's own, but "whether to nitpick at all right now" is shared,
> and it adds up from three things: whether it is removed by the valve, whether the nitpick budget is
> exhausted, whether the episode is closed. It is written once here, not in every gate.

## 1. How one uses it

    if claude_hook_gate_off(CLAUDE_GATE_TOOL_EXISTS_CHECK_PASS):
        return ''                                          # removed by the valve → be silent

    if claude_hook_gate_asked(key, memory) >= budget:
        return ''                                          # budget exhausted → be silent

    said = <one's own check>

    if not said:
        claude_hook_gate_forget(key, memory)               # nothing to nitpick

    else:
        claude_hook_gate_remember(key, memory)             # we nitpicked

**The key** is what a gate counts as one episode: one has a file path, another has a session
id. **The budget** the gate chooses itself: once per file, twice per episode.

### The valve has two forms

    claude_hook_gate_off(name)                    # the environment of the hook process
    claude_hook_gate_off(name, command=segment)   # …or a leading `NAME=value` on the command itself

⚠⚠ The command form is not a convenience but the only one an agent can reach: the hook process
inherits the environment of the Claude Code process, not of the command about to run, so a
`CLAUDE_GATE_DEPLOY_PASS=1 git push` prefix never arrives through `os.environ`. A gate on `Bash`
hands the command text — or the one segment it woke on — to `claude_hook_gate_off`, and
`claude_hook_gate_command_valve` reads the assignment from the text: at the head of a segment,
before the command word, possibly after other leading assignments. An assignment in an argument
position (`echo NAME=1`) is data, not a valve; any non-empty value releases, exactly as the
environment form does. A gate on `Write`/`Edit` has no command — for it only the environment
form exists. The deploy gate reads the valve on the **deploy segment only** and reports a
command-valve release in its `allow` output, so the transcript shows the bypass.

## 2. Memory: a record, not a number

The format is `{episode: {gate fields, 'at': epoch}}`, it lives a day (`CLAUDE_HOOK_GATE_SEEN_FOR`).
The timestamp is put by the memory, not by the gate: if it forgot by itself — the record would never
rot, and the episode would stay forgiven forever.

This was already written twice, and the copies diverged: one gate remembered `{path: epoch}` —
a bare number — because of which the nitpick counter did not fit at all, and one cleaned
rotted ones on writing, the other on reading. A record is taken; the clock is a parameter (`now=`), without
this "tomorrow the nitpick returned" is checkable by nothing except waiting a day.

The address in the gate's constant is an intention, not a fact: the memory is taken through
`claude_hook_gate_spot`, and it chooses the first writable place — a directory from
`CLAUDE_GATE_SPOT_DIR`, then `~/.cache`, then the `claude_gate` directory inside the current
repository's `.git` (not visible in `git status`, survives a reboot). The check is by a trial
write, not `os.access`: under a foreign harness's sandbox the home directory may be
mounted read-only, and `os.access` decides nothing here.

## 3. One can remember not only the counter

Under the counter lies the shared pair `claude_hook_gate_note` / `claude_hook_gate_noted`, and a gate
may call it directly: that is how the design gate remembers the verdict "is this a
web project" — a tree walk at every turn end costs more than the check itself, and the project's
composition does not change within a day. Rotting, cleaning and a swallowed writing error are shared
between both memory kinds — that is the meaning.

## Rakes

1. **`claude_hook_gate_forget` is called when the check found nothing**, not when the gate
   was silent by budget: otherwise an exhausted budget would reset itself, and the gate
   would nitpick endlessly
2. **Growing the counter must not erase the record's other fields** — the nitpick counter and
   the walk verdict live under one key (in `remember` this is `noted` + merge)
3. **The valve's name is own and long**: a short one will one day turn out set in the shared
   environment for someone else's business, and the gate will fall silent forever, and a silent gate looks
   like an absent one
4. **No file, broken file, foreign form — empty memory, not an exception**: a writing error
   is swallowed too — failing to remember means nitpicking one extra time, and that is
   an inconvenience; falling means cancelling someone else's work without explanation, and that is a breakage
5. **Unwritten silent memory is not "an extra nitpick" but an eternal one**: the budget is counted by
   what the memory gives, and if there was nowhere to write, the counter does not grow — the gate
   holds at every edit. Therefore the address is looked for by `claude_hook_gate_spot`, and `Path.home()`
   in the gate's constant stays only as an intention

## How to check

```bash
python3 -m pytest hooks/claude_hook/gate/claude_hook_gate_test.py    # the clock is substituted via now= — "tomorrow" without days
```