# Claude Gate — the shared valve, budget and memory policy

> Each checkpoint decides what to say; this module decides whether a checkpoint may speak
> at all. A release valve, a per-episode budget and a day-long memory are shared by every
> gate, so they live here once.

Search: hook gate interruption policy, gate release valve, gate nitpick budget, gate memory file, gate spot directory

## 1. Purpose

`src/clacoto/hook_/claude_hook/claude_hook_policy.py` is the common policy of the gate family.
It answers whether a checkpoint is released by its valve, how many times the checkpoint
already spoke about one episode today, and where the memory can actually be written.
Every gate calls these helpers instead of keeping its own counter or its own file.

## 2. Commands

```bash
PYTHONPATH=src:hooks:. python3 -c "from clacoto.hook_.claude_hook.claude_hook_policy import claude_hook_policy_off; print(claude_hook_policy_off('CLAUDE_HOOK_DEPLOY_PASS', command='CLAUDE_HOOK_DEPLOY_PASS=1 ./deploy.sh'))"
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/claude_hook_policy_test.py
```

The first command prints `True`: the valve is read from the command segment. The policy
tests pin the old `gate.claude_hook_gate` address that released add-ons still import.

## 3. How it works

### 3.1 The valve has two forms

`claude_hook_policy_off(name)` reads the hook process environment. On `Bash` a gate also
passes the command text (or the segment it woke on):
`claude_hook_policy_off(name, command=segment)`. The command form is read by
`claude_hook_policy_command_valve`: the assignment must lead a segment, before the command
word, possibly after other leading assignments. An assignment in an argument position is
data. Any non-empty value releases, including `NAME=0`; an empty value does not. The
command form exists because the hook inherits the Claude Code environment, not the
environment of the command about to run. A switch has two spellings, `CLAUDE_HOOK_<X>_PASS`
and the old `CLAUDE_GATE_<X>_PASS`; `claude_hook_policy_valve_names` gives both, and every
reader of a valve checks both, in either form.

### 3.2 Memory is a record, not a number

The memory file maps an episode key to a record with an `at` timestamp. It lives for a day
(`CLAUDE_HOOK_POLICY_SEEN_FOR`, 86400 seconds). `claude_hook_policy_asked(key, seen_path)` reads
the `asks` counter; `claude_hook_policy_remember` raises it while keeping the record's other
fields; `claude_hook_policy_forget` removes the episode when the check finds nothing. The
timestamp is written by the memory, not by the gate, so a record cannot stay forgiven
forever. The clock is a parameter (`now=`), which makes "tomorrow" testable without waiting.

### 3.3 Where the memory lives

`claude_hook_policy_spot(spot)` returns the first writable of three places: a directory named
by `CLAUDE_HOOK_SPOT_DIR` (the old `CLAUDE_GATE_SPOT_DIR` spelling answers too), the author's
intended path (usually under `~/.cache`), and
`.git/claude_hook` in the current repository. Writability is checked by a trial open, not
`os.access`, because under a sandbox the home directory may be read-only while `os.access`
still says yes. A write failure is swallowed: remembering one extra time is an
inconvenience, while failing the hook cancels someone's work.

### 3.4 Remembering more than a counter

`claude_hook_policy_note(key, seen_path, value)` and `claude_hook_policy_noted` store and read
an arbitrary dict. A gate can cache a verdict, such as whether a project is a web project,
for the same day. `claude_hook_policy_remember` merges its counter with those fields, so
raising the counter never erases the cached verdict. A missing, broken or foreign memory
file reads as an empty record.

## 4. Known problems

- A gate that stays quiet by budget must not call `claude_hook_policy_forget`; that would reset
  the budget and let it speak forever.
- A valve name that is short or generic may already be set in the shared environment; a
  silent gate then looks like a missing one.
- A failed memory write means the counter cannot grow, so the gate may speak on every call.
  `claude_hook_policy_spot` chooses a writable place to avoid this.
- The command valve reads text, not a shell parser: unusual quoting can hide an assignment.
- The memory files live one day, so a renamed file costs one repeated question and no old
  name is read back.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          a2337696
claude_hook_policy 79ace9ae
-->
