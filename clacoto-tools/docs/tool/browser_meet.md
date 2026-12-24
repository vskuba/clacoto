# browser_meet — join a Meet tab silently and read its captions

> A Meet call in the person's own Chrome can be joined with microphone and camera off, its captions collected into a transcript, and a chat line written without taking over the call.

Search: join google meet silently from chrome, read meet captions into a file, write a google meet chat message, dump meet captions html

## 1. Purpose

`browser_meet` drives a Google Meet tab over the live Chrome CDP endpoint. `join` turns the microphone and camera off and enables captions; `listen` merges caption snapshots into a transcript file; `say` writes into the meeting chat; `dump` saves the captions region HTML for selector reconnaissance.

Use it with a Chrome already signed in to Google and started with `--remote-debugging-port`. It does not record audio.

## 2. Commands

```bash
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_meet join 'https://meet.google.com/abc-defg-hij'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_meet listen 'https://meet.google.com/abc-defg-hij' --out /tmp/meet.txt --minutes 30
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_meet say 'https://meet.google.com/abc-defg-hij' 'text for the chat'
PYTHONPATH=clacoto-tools python3 -m clacoto_tools.browser.browser_meet dump 'https://meet.google.com/abc-defg-hij'
```

`--out` names the transcript, `meet.txt` by default; `--minutes` bounds listening; `--name` sets the display name when joining, if the field is there; `--cdp` points at the Chrome endpoint, `http://127.0.0.1:9223` by default. `listen` joins first and prints what it pressed to stderr, then reads captions.

## 3. How it works

`browser_meet_join` opens the meeting with microphone and camera off and turns captions on. A device is switched off only when its button label says "turn off" — the keyboard toggles `Ctrl+D` and `Ctrl+E` are never pressed, because on an already off device they would switch it on. `browser_meet_listen` polls the captions region and calls `browser_meet_merge` on each snapshot: a growing block of the same speaker replaces the earlier one (a rephrased ending counts as the same block when 80% of the shorter text matches), a new speaker is appended. `browser_meet_format` writes one `Name: phrase` line per entry, and the file is rewritten whole on every change, so it can be read while the meeting runs. `browser_meet_say` finds the chat field, opening the chat with `Ctrl+Alt+C` if it is hidden. The listening loop ends early when the tab leaves `meet.google.com` or shows "You left the meeting".

The captions selectors are page-specific constants; `dump` exists so a changed Meet layout can be inspected and the constants fixed.

## 4. Known problems

- **Presence must be disclosed.** Joining a client meeting with an assistant requires the client's knowledge; covert recording can violate platform rules and law.
- **Captions are approximate.** Meet mishears terms and accents; the transcript is not a verbatim record.
- **Selectors are undocumented and change.** Run `dump` after a Meet update and compare the captions region.
- **The join button is searched by text, in three languages.** "Join now", "Ask to join" and their Ukrainian and Russian forms; a page waiting for anything else — a consent dialog, another interface — gets no click, `join: button not found` is printed, and `listen` keeps polling an empty captions region until `--minutes` runs out.
- **No audio is saved.** The tool reads captions, not the call audio; a more accurate transcript needs an audio path.
- **The tab must be in the person's Chrome.** A fresh headless browser has no Google login and cannot join the meeting.

<!-- docs_lint:synced — written by docs_lint, do not edit
page          33cdd2fe
browser_meet  e2bdf8fc
-->
