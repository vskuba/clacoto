# Deploy gate — hold a deploy command until its precheck is clean

> There is no `pre_deploy` event. The gate stands on every `Bash`, looks at the command in
> command position, and wakes only for a deploy sign. It runs the repository's own
> `deploy_precheck` (see [`deploy_precheck.md`](deploy_precheck.md), the table in
> [`deploy_checks.md`](../reference/deploy_checks.md)), or the installed one when the
> repository has none. How gates answer in general — the valve, the budget, the memory — is
> in [`claude_hook_gate.md`](claude_hook_gate.md), said once there.

Search: deploy gate, precheck before push, deploy command marks, deploy verdict cache, deploy release valve

## 1. Purpose

`hooks/claude_hook/gate/claude_hook_gate_deploy.py` stops a `Bash` command that is about to
deploy or push when the precheck still reports `stop` findings. It does not run the test
suite, does not inspect production and does not touch the database. It answers in seconds
for a non-deploy and only then pays for the precheck. A deploy is repeated until success,
so this gate has no nitpick budget or memory: only the release valve works.

## 2. Commands

```bash
PYTHONPATH=src:hooks:. python3 -c "from claude_hook.gate.claude_hook_gate_deploy import claude_hook_gate_deploy_marks as m; print(m('git push'))"
echo '{"tool_name":"Bash","tool_input":{"command":"git push"},"cwd":"."}' | PYTHONPATH=src:hooks:. python3 hooks/claude_hook/gate/claude_hook_gate_deploy.py
PYTHONPATH=src:hooks:. python3 -m pytest hooks/claude_hook/gate/claude_hook_gate_deploy_test.py
```

The first command prints the matching mark pattern, or nothing. Declared as
`PreToolUse` on `Bash`, 100 ms, released by `CLAUDE_GATE_DEPLOY_PASS`.

## 3. How it works

### 3.1 Recognising the deploy

A sign must stand in command position: at the start of a line or after `;`, `&&`, `||` or
`|`, possibly after leading uppercase assignments. The marks are `./deploy.sh`, `make … deploy`,
`git … push`, `docker … compose … up … -d`, and `ssh … prod … docker compose`. Git, make,
docker and ssh options may stand between the program and the act; only documented option
sets are accepted. The position regex is `CLAUDE_HOOK_GATE_DEPLOY_HEAD`. The accepted
examples include `git -c push.default=current push`, `git --no-pager push`, `make -C sub
deploy`, `docker --context prod compose up -d` and `ssh -p 2222 prod docker compose …`.
`echo "git push"` is an `echo`, not a deploy. A push is included because the layer is a
submodule and push order matters.

### 3.2 The repository that is checked

The checked repository is where the command actually runs. The gate walks the command
segments left to right, follows `cd`/`pushd`, and reads `git -C`, `--git-dir` and
`--work-tree` on the push. The last directory change before the push wins; a change after
the push does not affect it. The root is resolved with `git rev-parse --show-toplevel`, so
a submodule's `.git` file is handled. A `--git-dir` without a work tree points at the
repository itself: a `.git` directory means its parent is the tree, a bare `repo.git` is
taken as it stands. A relative directory resolves against the session `cwd`. When the command is not a deploy, the gate returns immediately and silently.

### 3.3 Who judges

The order is: the machine-local profile `<root>/.clacoto/dsh.json`, key `precheck`, run
with the repository root as cwd; then, when the checked repository is the clacoto layer
itself (the structural markers of `deploy_smoke`), its own `src/` via
`python -m clacoto.deploy_.deploy_precheck`; finally the installed clacoto precheck in
process. The profile reader is `deploy_integrate_profile`, reused from `deploy_integrate`.
The profile is gitignored and trusted like the user's shell; a precheck command is never
read from a tracked file. The installed fallback lives in the plugin cache
`~/.claude/plugins/cache/clacoto/clacoto/<ver>`; the repository's own code runs first so a
push cannot be judged by an older cached precheck. A profile command runs under a 120-second
hang guard
(`CLAUDE_HOOK_GATE_DEPLOY_TIMEOUT`); a timeout holds with the partial output. Its report
tail is 60 lines (`CLAUDE_HOOK_GATE_DEPLOY_REPORT_LINES`).

The stop count is the last `N stop findings` in the output; a non-zero exit holds even
without a count, and a count holds even beside a zero exit. On a non-Clacoto repository
`deploy_precheck` drops the layer's house rules and says
`not a Clacoto project — conventions skipped`; the repository's profile may set
`clacoto_conventions`.

### 3.4 The verdict cache

A clean verdict on a committed tree is cached under `~/.cache/clacoto/deploy-gate` (or
`CLACOTO_DEPLOY_GATE_CACHE_DIR`) by repository, HEAD tree, judge and judge version. A dirty
tracked tree is never cached; untracked files do not make it dirty. A held verdict lives
only 600 seconds (`CLAUDE_HOOK_GATE_DEPLOY_CACHE_HELD_S`). A verdict held by a hook-timing
stop is never cached, so a retry re-measures. Without a git tree there is no cache.

### 3.5 The answer and the valve

A held deploy returns a denial. The text starts:

`Deploy held by the gate: stop findings — N.`

`(<why>)`

`Judged by: <judge>. The check took <s> s.`

A cached verdict replaces the third line with `The check took no time: the verdict of this
committed tree is cached, the findings are from its last run.` It then prints the precheck
body, the fix instruction, and the valve sentence. The command
valve is read on the deploy segment only: `CLAUDE_GATE_DEPLOY_PASS=1 git push` releases
the push, while `CLAUDE_GATE_DEPLOY_PASS=1 ls && git push` does not. A command-valve
release returns an `allow` answer with
`Deploy gate released by the command valve CLAUDE_GATE_DEPLOY_PASS=1 on the deploy segment — the checks were skipped. Tell the human.`
The environment form is silent. A clean deploy returns `{}`.

## 4. Known problems

- There is no `--marks` command-line option. `claude_hook_gate_deploy_marks(command)` is a
  Python function that returns the matched mark for one command.
- The marks are regexes in command position, not a shell parser; an unusual command
  construction can hide a deploy or look like one. The list is part of the device: a
  mistake in it either mutes the gate or hinders every second command.
- Under a foreign harness the gate still catches lowercase `bash`: `claude_hook_is_tool`
  filters the name, and the bridge passes the command's text as is; the sign list needs no
  change.
- The profile command is trusted machine-local configuration. A command that needs
  `PYTHONPATH` must set it itself because the gate sanitizes the inherited value.
- The shared valve and memory policy are in [`claude_hook_gate.md`](claude_hook_gate.md).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          3f4f9072
claude_hook_gate_deploy 50dd116e  unverified
-->
