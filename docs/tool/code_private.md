# Code Private — what must not leave the machine

> A denylist of names the owner knows, plus shape detectors that always run: a routable
> IPv4 address and an e-mail at a real domain stop; a private range or a LAN example is a
> look. The precheck runs it over every tracked file and over the commits ahead.

Search: secret leak check, private names in a public repo, routable address in docs, email at a real domain

## 1. What it is for

This repo is public; the workstation behind it is private. Two families of traces live
here: **names the owner knows** — brands, machines, handles — which no tool could invent,
and **shapes anyone can recognize** — a routable IPv4, an address with a real domain. The
first kind comes from a file outside the repo (it would defeat its purpose); the second
runs always, with or without that file.

## 2. Commands

The `code_private` tool has no CLI. It runs as part of `deploy_precheck`:

```bash
PYTHONPATH=src:. python3 -m clacoto.deploy_.deploy_precheck .
```

The `private` check scans every tracked file with the word list and the departing selection
with the shapes; `commits` checks the commits ahead of the upstream for a non-noreply
author, a denylisted address, the message shape and a required trailer when
`CLACOTO_COMMIT_TRAILER` is set. The denylist lives at `~/.config/clacoto/private-words.txt` and is
overridden by `CLACOTO_PRIVATE_WORDS_FILE`; one entry per line, a bare word is a substring,
`/wrappers/` is a regular expression, `#` starts a comment. No file — the words part is
skipped with a note; the shape detectors do not wait for it.

The repo's own fixtures are listed in `code_private_allow.txt` as `path:line: reason`,
both parts globbed. A documented fixture is not a finding.

## 3. How it works

**IPv4.** An address in the RFC 5737 documentation ranges (192.0.2/24, 198.51.100/24,
203.0.113/24) is the sanctioned style and stays quiet. A browser-routable address stops:
real infrastructure does not belong in a public repo. Loopback is silence; private and
internal ranges get a `look` — a LAN example is a smell, not a leak. A PTR name
(`...in-addr.arpa`) is quiet. `CODE_PRIVATE_EXAMPLE_IPS` holds the canonical public
examples.

**E-mail.** Anything at a real domain stops. Sanctioned shapes: `example.com/.net/.org`,
the RFC 6761 reserved TLDs (`.test`, `.invalid`, ...), GitHub's `noreply` and the
WhatsApp JID notation. A filename (`a@2x.jpg`), a systemd unit (`app@home.service`) and
`git@github.com` are not mailboxes.

The shape detectors avoid known false positives: an SVG path (`1.7.75.75`), a user-agent
version (`Chrome/141.0.0.0`), octets over 255 (a date), package releases with four
segments (`==`, `>=`, `<=`, `~=`, `!=`, npm `@`, a `-`/`_`-led number, a `version =` line).
`uv.lock`, `poetry.lock`, `Cargo.lock`, `package-lock.json` and `*requirements*.txt` are
version registries: the IPv4 shape keeps off them by name; the e-mail and denylist shapes
still run there.

## 4. Known problems

- **The denylist file is deliberately outside the repo.** A missing file is a note, not a
  failure; the shape detectors still run.
- **A broken regex line does not cancel the check**: it lands in `bad`, not an exception.
- **A binary file has no text to scan** and is skipped.
- **The tracked-file sweep does not look only at the change**: a name that arrived earlier
  cannot hide in an untouched file.
- **The allow-list is a fixture list, not a loophole**: a new hit needs a reason, not just
  a glob.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          6a96e4fd
code_private  1871c8b1
-->
