// Bridge to WhatsApp (Baileys): login | status | send. Called from whatsapp_/whatsapp_.py.
// Output — JSON lines to stdout; QR and the log — to stderr. The listener (listen.mjs) keeps the number single:
// while it lives, status and send go through its socket, not a second connection (that would kick the first out).
//
//   node bridge.mjs login | status
//   node bridge.mjs send --to 380501234567 [--text "…"] [--file path]… [--caption "…"]
import net from 'node:net';
import {connect, die, flush, hasCreds, out, sendTo, SOCK} from './core.mjs';

const LOGIN_TIMEOUT_MS = 180_000;

function parse(argv) {
    const got = {file: []};
    for (let i = 0; i < argv.length; i++) {
        if (!argv[i].startsWith('--')) continue;
        const name = argv[i].slice(2), value = argv[++i];
        if (name === 'file') got.file.push(value); else got[name] = value;
    }
    return got;
}

// Ask a live listener; null — no listener (no socket or a dead one).
function viaListener(req) {
    return new Promise((resolve) => {
        const conn = net.connect(SOCK);
        let buf = '';
        conn.on('error', () => resolve(null));
        conn.on('data', (d) => { buf += d; if (buf.includes('\n')) { conn.end(); resolve(JSON.parse(buf)); } });
        conn.on('connect', () => conn.write(JSON.stringify(req) + '\n'));
    });
}

const [cmd, ...rest] = process.argv.slice(2);
try {
    if (cmd === 'login') {
        const sock = await connect({qr: true, timeout: LOGIN_TIMEOUT_MS});
        await flush();
        if (!hasCreds()) die('login was not saved (creds.json empty) — repeat `login`');
        out({ok: true, me: sock.user?.id});
        sock.end();
    } else if (cmd === 'status' || cmd === 'send') {
        if (!hasCreds()) die('no session — `login` first', 2);
        const opt = parse(rest);
        const live = await viaListener({cmd, ...opt});
        if (live) out(live);
        else {
            const sock = await connect();
            try {
                out(cmd === 'status' ? {ok: true, me: sock.user?.id} : await sendTo(sock, opt));
                await flush();
            } finally { sock.end(); }
        }
    } else die('command: login | status | send');
    process.exit(0);
} catch (e) { die(String(e.message || e)); }
