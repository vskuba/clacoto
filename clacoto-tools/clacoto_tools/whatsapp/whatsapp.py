"""
Write to a client on WhatsApp as the number owner: text, reports, files — via a draft.

Search: WhatsApp message as the number owner, draft approve send, Baileys QR pairing, send a report or file to a client.
Documentation: whatsapp_send

Pairing with the personal number by QR (like WhatsApp Web); the Node bridge on
Baileys lives in `whatsapp_/bridge/`. There is deliberately **no direct** "text
→ recipient" send: a message to a client cannot be recalled, so the only path
is `whatsapp_draft` (prepare and show it to the human) → `whatsapp_approve`
(only after their "ok") → `whatsapp_send`. A draft is immutable: an edit is a
new draft, and approval binds to content. A sent draft never goes a second
time — a duplicate hurts the client more than a delay.

First-run order: `npm install` in `whatsapp_/bridge/`, then `login` (the QR
shows in the terminal, scan it in WhatsApp → Linked devices) —
interactive, from a Claude Code session with `! python -m whatsapp_.whatsapp_ login`.

CLI:

    python -m whatsapp_.whatsapp_ login
    python -m whatsapp_.whatsapp_ status
    python -m whatsapp_.whatsapp_ draft 380501234567 --text "Good day…" --file report.pdf
    python -m whatsapp_.whatsapp_ show ID
    python -m whatsapp_.whatsapp_ approve ID      # ⚠ only after the human says "ok"
    python -m whatsapp_.whatsapp_ send ID
    python -m whatsapp_.whatsapp_ listen start|stop   # without the listener, inbound mail is unread
    python -m whatsapp_.whatsapp_ inbox [NUMBER] [--limit N]

⚠⚠ Unofficial channel: WhatsApp bans it by terms, the number may get blocked,
and the library (Baileys) breaks on protocol updates. Do not send broadcasts or
cold messages to strangers — that is exactly what gets accounts blocked. Session
keys (`WHATSAPP_SESSION_DIR`, default `~/.local/share/clacoto/whatsapp_session`)
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from clacoto_tools.cli_.cli_argparse import ToolArgumentParser

WHATSAPP_BRIDGE = Path(__file__).parent / 'bridge' / 'bridge.mjs'
WHATSAPP_DATA = Path(os.environ.get('WHATSAPP_DATA_DIR',
                                    os.path.expanduser('~/.local/share/clacoto/whatsapp_drafts')))
WHATSAPP_TIMEOUT = 240
WHATSAPP_MAX_FILE = 64 * 1024 * 1024   # WhatsApp caps documents at ~100 MB; roomy, and the bridge needs memory


def whatsapp_status() -> dict:
    """Whether the WhatsApp link is alive: {'ok', 'me'} or {'ok': False, 'error'}; sends no messages.

    Search: is the whatsapp link alive, bridge connected to the number, whatsapp session check without dispatch
    """
    return _bridge(['status'])


def whatsapp_login() -> int:
    """Pair the number by QR (interactive): the QR goes to the terminal, the exit code — the bridge's.

    Search: pair the whatsapp number by qr, qr in the terminal to connect the phone, whatsapp bridge login
    """
    return subprocess.run(['node', str(WHATSAPP_BRIDGE), 'login'], cwd=WHATSAPP_BRIDGE.parent).returncode


def whatsapp_draft(to: str, text: str = '', files=(), caption: str = '') -> dict:
    """Prepare a message to the client without sending anything; return a draft with an `id` to show the human.

    Search: prepare a whatsapp message without sending, draft for the client message with files, stage a message for review

    `to` — the number in digits, international format (`380501234567`, plus and spaces allowed).
    Files are checked at once: missing, empty, or heavier than `WHATSAPP_MAX_FILE` — ValueError.
    Images go as photos, everything else (pdf, html, xlsx…) as a document; `caption` labels the files.
    The bytes of the files are part of the content: a file rewritten under the same name is another
    draft. Drafting the same content again starts over: it needs a new "ok".
    ⚠ Show the human the number, text and file names in full and wait for "ok": a draft is not a send.
    """
    digits = re.sub(r'\D', '', to or '')
    if len(digits) < 8:
        raise ValueError('the number is international format in digits, e.g. 380501234567')
    paths = [str(Path(one).expanduser().resolve()) for one in files]
    if not text.strip() and not paths:
        raise ValueError('empty message: text or a file is needed')
    for path in paths:
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            raise ValueError(f'file not found or empty: {path}')
        if os.path.getsize(path) > WHATSAPP_MAX_FILE:
            raise ValueError(f'file heavier than {WHATSAPP_MAX_FILE // 2**20} MB: {path}')
    body = {'to': digits, 'text': text, 'files': paths, 'caption': caption,
            'digests': [_digest(path) for path in paths]}
    ident = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:10]
    draft = {**body, 'id': ident, 'created': int(time.time()), 'approved': False, 'sent': None}
    _save(draft)
    return draft


def whatsapp_show(draft_id: str) -> dict:
    """Read a draft by `id` (recipient, text, files, whether approved, whether sent).

    Search: read a whatsapp draft by id, recipient text and files of the draft, show the staged message
    """
    return _load(draft_id)


def whatsapp_approve(draft_id: str) -> dict:
    """Approve a draft for sending.

    Search: approve a whatsapp draft after the human review, mark the draft ok, release the staged message for dispatch

    ⚠ Call only after the human's explicit "ok" for exactly this text, recipient and files.
    The call itself sends nothing; `whatsapp_send` sends.
    """
    draft = _load(draft_id)
    draft['approved'] = True
    _save(draft)
    return draft


def whatsapp_send(draft_id: str) -> dict:
    """Send an approved draft; return {'ok', 'to', 'ids'} or {'ok': False, 'error'}.

    Search: send the approved whatsapp draft, dispatch after approval only, deliver the staged message now

    An unapproved or already-sent draft is refused without touching WhatsApp.
    Success marks the draft sent, so repeating the same `id` cannot duplicate.
    """
    draft = _load(draft_id)
    if draft['sent']:
        return {'ok': False, 'error': 'the draft is already sent — no repeats'}
    if [_digest(path) for path in draft['files']] != draft.get('digests', []):
        return {'ok': False, 'error': 'a file changed after the draft was made — draft it again and ask for a new "ok"'}
    if not draft['approved']:
        return {'ok': False, 'error': 'the draft is not approved: show it to the human and wait for "ok"'}
    argv = ['send', '--to', draft['to']]
    if draft['text']:
        argv += ['--text', draft['text']]
    if draft['caption']:
        argv += ['--caption', draft['caption']]
    for path in draft['files']:
        argv += ['--file', path]
    got = _bridge(argv)
    if got.get('ok'):
        draft['sent'] = {'at': int(time.time()), 'ids': got.get('ids', [])}
        _save(draft)
    return got


# ── private ──


def _bridge(argv: list) -> dict:
    try:
        proc = subprocess.run(['node', str(WHATSAPP_BRIDGE), *argv], cwd=WHATSAPP_BRIDGE.parent,
                              capture_output=True, text=True, timeout=WHATSAPP_TIMEOUT)
    except FileNotFoundError:
        return {'ok': False, 'error': 'no node — install Node 20+'}
    except subprocess.TimeoutExpired:
        return {'ok': False, 'error': f'the bridge is silent for over {WHATSAPP_TIMEOUT} s'}
    lines = [one for one in proc.stdout.splitlines() if one.startswith('{')]
    if not lines:
        tail = (proc.stderr or '').strip()[-300:]
        hint = ' (run `npm install` in whatsapp_/bridge)' if 'Cannot find' in tail else ''
        return {'ok': False, 'error': f'the bridge did not answer: {tail}{hint}'}
    return json.loads(lines[-1])


def _digest(path: str) -> str:
    """The hash of a file's bytes, '' for a file that is gone: approval binds to the content, not to the name."""
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return ''


def _path(draft_id: str) -> Path:
    if not re.fullmatch(r'[0-9a-f]{10}', draft_id or ''):
        raise ValueError(f'invalid draft id: {draft_id!r}')
    return WHATSAPP_DATA / f'{draft_id}.json'


def _save(draft: dict) -> None:
    WHATSAPP_DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = _path(draft['id'])
    path.write_text(json.dumps(draft, ensure_ascii=False, indent=1), encoding='utf-8')
    path.chmod(0o600)


def _load(draft_id: str) -> dict:
    path = _path(draft_id)
    if not path.exists():
        raise ValueError(f'no draft {draft_id}')
    return json.loads(path.read_text(encoding='utf-8'))


def _cli(argv=None):
    ap = ToolArgumentParser(prog='python -m whatsapp_.whatsapp_',
                                 description='WhatsApp to clients on your behalf: draft → "ok" → send')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('login')
    sub.add_parser('status')
    dr = sub.add_parser('draft')
    dr.add_argument('to')
    dr.add_argument('--text', default='')
    dr.add_argument('--file', action='append', default=[])
    dr.add_argument('--caption', default='')
    sub.add_parser('listen').add_argument('action', choices=['start', 'stop'])
    ib = sub.add_parser('inbox')
    ib.add_argument('chat', nargs='?', default='')
    ib.add_argument('--limit', type=int, default=20)
    for name in ('show', 'approve', 'send'):
        sub.add_parser(name).add_argument('id')
    ns = ap.parse_args(argv)
    try:
        if ns.cmd == 'login':
            return whatsapp_login()
        if ns.cmd == 'listen':
            from clacoto_tools.whatsapp.whatsapp_listen import whatsapp_listen_start, whatsapp_listen_stop
            got = (whatsapp_listen_start if ns.action == 'start' else whatsapp_listen_stop)()
            print(json.dumps(got, ensure_ascii=False))
            return 0 if got['ok'] else 1
        if ns.cmd == 'inbox':
            from clacoto_tools.whatsapp.whatsapp_inbox import whatsapp_inbox_read
            for one in whatsapp_inbox_read(ns.chat, ns.limit):
                print(f"{one['when']} {one['dir']} {one['chat']} {one['name']}: {one['text']}"
                      + (f" [{one['media']['type']}]" if one['media'] else ''))
            return 0
        got = {'status': lambda: whatsapp_status(),
               'draft': lambda: whatsapp_draft(ns.to, ns.text, ns.file, ns.caption),
               'show': lambda: whatsapp_show(ns.id), 'approve': lambda: whatsapp_approve(ns.id),
               'send': lambda: whatsapp_send(ns.id)}[ns.cmd]()
    except ValueError as exc:
        print(f'refused: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(got, ensure_ascii=False, indent=1))
    return 0 if got.get('ok', True) else 1


if __name__ == '__main__':
    sys.exit(_cli())
