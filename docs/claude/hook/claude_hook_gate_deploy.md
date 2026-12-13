# The deploy gate — do not let a deploy command through with unpassed checks

> There is no `pre_deploy` event in Claude Code: for hooks a deploy is an ordinary `Bash`
> launch, indistinguishable from `ls`. The gate stands at every `Bash`, looks at **the command's text**
> and wakes up only on deploy signs; the checks are run by `deploy_precheck` (see
> `docs/deploy_precheck.md`).

## 1. The order, not a list of functions

The gate answers in seconds — otherwise it will be removed together with the benefit: it does not run the suite,
does not look at prod, does not go to the database.

     a command without a deploy sign → instant exit, silently
     a deploy, checks clean           → code 0, the agent noticed nothing
     a deploy, there is a "stop" find → code 2, the command does not launch, a report in stderr

## 2. Signs are searched only in the command's position

The list of signs is short (`--marks` prints them), but a mistake in it either mutes the gate
or hinders every second command. A sign wider than needed — the gate climbs into every
second command; narrower than needed — a deploy leaves unchecked.

⚠ Without binding to position (`CLAUDE_HOOK_GATE_DEPLOY_HEAD`: the line's start or after
a command separator) the gate caught itself: `echo "…git push…"` is an `echo`, not
a deploy, and the gate's very first check turned out blocked by its own sign.

⚠ Only that gets in here, after which code ends up **on prod**. There is no commit here:
it deploys nothing, and a gate at every commit is a gate that will be removed
by lunchtime. A push to a remote repository — yes: in these projects `clacoto`
is a submodule, and the push order matters (first the common layer, then the project).

## 3. The checked repository is the one where the command will truly execute

The hook receives the session's `cwd`; a `cd`/`pushd`/`-C` move into a submodule before the push is read from
the command itself (the **last** directory change **before the push** is taken; changes after the push,
as in `git push && cd other`, no longer influence the choice), and the git root is searched with `rev-parse`,
not by looking for `.git` up the tree: a submodule's `.git` is a file with a reference, and a naive
search would have given the parent. Otherwise the very first push of the common layer would have stalled because of
a foreign repository's debt. A relative directory is resolved against the hook's `cwd`.

## 4. There is no nitpick memory — deliberately

A deploy is repeated until success, and "the second time we let through" would mean "deploy
unchecked from the second attempt". Only the valve works here:
`CLAUDE_GATE_DEPLOY_PASS=1` (see `claude_hook_gate.md`).

## Rakes

1. **Code `2`, not `1`**: for a hook one means "the hook itself broke", and the call
   passes with it — the remark will not reach the agent
2. **`--marks` is not decoration but part of the device**: the list is checked by hand in the same
   way it is built, because both mistakes in it are invisible
3. **Under a foreign harness the same gate catches lowercase `bash`**: the name is filtered through
   `claude_hook_is_tool`, and the bridge passes the command's text as is — the sign list
   needs no changing (`docs/claude/hook/readme.md`)

## How to check

```bash
python3 .clacoto/core/hooks/claude_hook/gate/claude_hook_gate_deploy.py --marks   # the sign list
echo '{"tool_name":"Bash","tool_input":{"command":"git push"}}' \
  | python3 .clacoto/core/hooks/claude_hook/gate/claude_hook_gate_deploy.py       # exit 0 or 2
python3 -m pytest hooks/claude_hook/gate/claude_hook_gate_deploy_test.py
```