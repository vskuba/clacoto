# The deploy gate — do not let a deploy command through with unpassed checks

> There is no `pre_deploy` event in Claude Code: for hooks a deploy is an ordinary `Bash`
> launch, indistinguishable from `ls`. The gate stands at every `Bash`, looks at **the command's text**
> and wakes up only on deploy signs; the checks are the `deploy_precheck` set (see
> `docs/tool/deploy_integrate.md` § 14), run by the repo's own code when it has any (§ 4).

## 1. The order, not a list of functions

The gate answers in seconds — otherwise it will be removed together with the benefit: it does not run the suite,
does not look at prod, does not go to the database.

     a command without a deploy sign → instant exit, silently
     a deploy, checks clean           → code 0, the agent noticed nothing
     a deploy, the command valve on   → code 0, an `allow` answer naming the valve — the bypass is visible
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

⚠⚠ Every sign lets the command's own options stand between the name and the act:
`git -c push.default=current push` slipped past the former `git push` sign. The git mark
recognizes any number of the global options git(1) documents (`-c`, `-C`, `--git-dir`,
`--work-tree`, `--namespace`, `--no-pager`/`-P`, `--bare`, …) — and only those: a permissive
"any dash token" would take `git checkout -b push` for a deploy. The make, docker and ssh
signs read their commands' options the same way (`make -C sub deploy`,
`docker --context prod compose up -d`, `ssh -p 2222 prod docker compose …`).

## 3. The checked repository is the one where the command will truly execute

The hook receives the session's `cwd`; a `cd`/`pushd`/`-C` move into a submodule before the push is read from
the command itself (the **last** directory change **before the push** is taken; changes after the push,
as in `git push && cd other`, no longer influence the choice), and the git root is searched with `rev-parse`,
not by looking for `.git` up the tree: a submodule's `.git` is a file with a reference, and a naive
search would have given the parent. Otherwise the very first push of the common layer would have stalled because of
a foreign repository's debt. A relative directory is resolved against the hook's `cwd`.

The push's own global options name the repository too, among any other options: several `-C`
compose left to right as git chdirs through them; `--work-tree` names the tree the checks read;
`--git-dir` without a work tree points at the repository itself — a `.git` directory means its
parent is the tree, a bare `repo.git` is taken as it stands. A relative option value resolves
against the directory the preceding `-C` established.

## 4. Who judges: the repo's own code first, the plugin cache last

The precheck used to be imported from the **installed** clacoto — the plugin cache
`~/.claude/plugins/cache/clacoto/clacoto/<ver>`. When a push changes the checks themselves
(the lint rules, the env registry drift check, the precheck checks), the old cached code
judged the new code: a valid push was held by findings the new code no longer reports, the
plugin only updates **after** the push, and the only way out was a bypass — a stale-gate
loop. The order now:

1. **The profile command.** The checked repo's machine-local profile `<root>/.clacoto/dsh.json`,
   key `precheck` — the same profile `deploy_integrate` and the board's task kinds read
   (the reader `deploy_integrate_profile` is reused, not rewritten). The command runs with
   cwd = the repo root, under a timeout (`CLAUDE_HOOK_GATE_DEPLOY_TIMEOUT`, 120 s — a hang
   guard, not the budget), output captured. The exit code and the stop count in the output
   (`N stop findings`) decide; a failed exit holds even without a count, a timeout holds
   with its partial output.
2. **The repo's own code.** No profile, but the checked repo IS the clacoto layer itself
   (the structural markers of `deploy_smoke`): the gate runs
   `python -m clacoto.deploy_.deploy_precheck` with `PYTHONPATH=<root>/src:<root>` — the
   new code judges itself, the cache stays out.
3. **The fallback.** Neither — the former in-process path: the precheck of the installed
   clacoto, as before.

The held note names **which code judged** (profile command / repo's own code / plugin cache
`<ver>`) and the seconds the check took: the gate already spends seconds on a deploy, and
the price is visible in the report, not guessed. A held deploy whose judge is the stale
cache is a different problem than a real finding — the note tells them apart.

⚠ Security: the profile is gitignored and machine-local, so it is trusted like the user's
own shell. A precheck command is **never** read from a tracked file — a `dsh.json` lying in
the tracked tree is not a profile.

The verdict on a committed clean tree is remembered (`CLACOTO_DEPLOY_GATE_CACHE_DIR`, keyed
by repo, HEAD tree and the judge's version): a push that moved no code should not pay for
the check again — 792 s of hook time over 36 h, journal recon 2026-12-18. Two exceptions,
both from the same recon: a **held** verdict lives only `CLAUDE_HOOK_GATE_DEPLOY_CACHE_HELD_S`
(a momentary failure must not hold the tree for a day), and a verdict held by a **hook-timing**
finding is never cached at all — timing is a fact of the machine of the moment, not of the
tree, so the retry of a false hold re-measures instead of re-reading the line that held it
(`docs/rule/pattern_hook.md`, "How to pick `budget_ms`"). Where git cannot name the tree, there is
no cache and every push is checked.

### 4.1 ⚠ A repository that is not of the ecosystem is judged on its own merits

Whichever of the three judges answers, the set itself is scoped by
`project_.project.project_is_clacoto(root)`: on a standalone repository — its own dependencies,
the layer named nowhere — the layer's house rules drop out, and the note says so in one line,
`conventions: not a Clacoto project — conventions skipped`. What stays is what the repository
owes itself: `private`, `commits`, `conflict`, `js`, `migrations`, `collate`, `lock`, `plugin`,
`pages`, `smoke`, and the advisory `dead`/`keys`.

This is the fix for a real hold: a standalone repository was once blocked on a push because its
conftest did not adopt the base isolation plugin — a rule of a system the project never joined.
The gate's job is to stop a broken deploy, not to enrol a repository into the ecosystem. The
repository's own `.clacoto/dsh.json` may state the scope either way
(`"clacoto_conventions": true|false`), and a profile `precheck` command of its own remains the
first judge, as in § 4.

## 5. There is no nitpick memory — deliberately

A deploy is repeated until success, and "the second time we let through" would mean "deploy
unchecked from the second attempt". Only the valve works here, in either of its two forms
(see `tool/claude_hook_gate.md`):

    CLAUDE_GATE_DEPLOY_PASS=1 in the session environment        # the human's own setting
    CLAUDE_GATE_DEPLOY_PASS=1 git push                          # the agent's one-pass prefix

⚠⚠ The prefix form is the one an agent can actually reach: the hook process inherits the
Claude Code process environment, not the command's, so the prefix never arrives through
`os.environ` — the gate reads it from the command text, on the **same segment as the matched
deploy** (`CLAUDE_GATE_DEPLOY_PASS=1 ls && git push` does not release the push). A release by
the command valve is reported in the hook's `allow` output (`hookSpecificOutput` with
`permissionDecision: allow` and the valve named in the reason), so the transcript shows the
bypass; the environment form keeps its former silent pass.

## Rakes

1. **Code `2`, not `1`**: for a hook one means "the hook itself broke", and the call
   passes with it — the remark will not reach the agent
2. **`--marks` is not decoration but part of the device**: the list is checked by hand in the same
   way it is built, because both mistakes in it are invisible
3. **Under a foreign harness the same gate catches lowercase `bash`**: the name is filtered through
   `claude_hook_is_tool`, and the bridge passes the command's text as is — the sign list
   needs no changing (`docs/reference/claude_hooks.md`)

## How to check

```bash
python3 .clacoto/core/hooks/claude_hook/gate/claude_hook_gate_deploy.py --marks   # the sign list
echo '{"tool_name":"Bash","tool_input":{"command":"git push"}}' \
  | python3 .clacoto/core/hooks/claude_hook/gate/claude_hook_gate_deploy.py       # exit 0 or 2
python3 -m pytest hooks/claude_hook/gate/claude_hook_gate_deploy_test.py
```