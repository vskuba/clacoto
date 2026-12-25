# Deploy gate — hold a deploy command until its commit is checked

> There is no `pre_deploy` event. The gate stands on every `Bash`, looks at the command in
> command position, and wakes only for a deploy sign. It runs no check: it reads the outcome that
> a landing or `deploy_precheck` ([`deploy_precheck.md`](deploy_precheck.md)) kept for the commit. How
> gates answer in general — the valve, the budget, the memory — is in
> [`claude_hook_gate.md`](claude_hook_gate.md), said once there.

Search: deploy gate, was the commit checked before the push, deploy command marks, deploy verdict record, deploy release valve

## 1. Purpose

`src/clacoto/hook_/claude_hook/gate/claude_hook_gate_deploy.py` stops a `Bash` command that is about to
deploy or push when nobody checked the commit, or when the check of it found `stop` findings. It runs no
check, no test, no program but git, and does not touch the database. A deploy is repeated until success,
so this gate has no nitpick budget or memory: only the release valve works. The held note is
built by `claude_hook_gate_deploy_widget` and drawn with `widget_plain`.

## 2. Commands

```bash
PYTHONPATH=src:hooks:. python3 -c "from clacoto.hook_.claude_hook.gate.claude_hook_gate_deploy import claude_hook_gate_deploy_marks as m; print(m('git push'))"
echo '{"tool_name":"Bash","tool_input":{"command":"git push"},"cwd":"."}' | PYTHONPATH=src:hooks:. python3 src/clacoto/hook_/claude_hook/gate/claude_hook_gate_deploy.py
PYTHONPATH=src:hooks:. python3 -m pytest src/clacoto/hook_/claude_hook/gate/claude_hook_gate_deploy_test.py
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

### 3.3 The record of the commit

The gate reads the record of [`deploy_precheck.md`](deploy_precheck.md) (`deploy_verdict_get`):

| The record of the commit | The gate |
|---|---|
| no `stop` findings | passes in silence |
| `stop` findings | holds and shows them |
| none | holds and names the command `cct deploy_.deploy_precheck <repository>` |

A push carries commits, so uncommitted changes do not matter to it. Every other deploy sign carries the
folder, and there uncommitted changes of tracked files count as "nobody checked it".

A repository outside the Clacoto ecosystem (`project_is_clacoto`) has nobody to write records: the gate
lets it through, and nothing looks for secrets in its push.

### 3.4 The answer and the valve

A held deploy returns a denial. The text starts with one of two lines:

`Deploy held by the gate: stop findings — N.`

`Deploy held by the gate: nobody checked this commit.`

Then come the reason, the kept findings, the command that checks the commit, and the valve sentence. The command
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
- The shared valve and memory policy are in [`claude_hook_gate.md`](claude_hook_gate.md).

<!-- docs_lint:synced — written by docs_lint, do not edit
page          bb3e4673
claude_hook_gate_deploy 9b78db53
-->
