// WhatsApp listener: keeps the number connected, writes inbound messages to the journal, serves status/send over the socket.
//   node listen.mjs          (started and stopped by whatsapp_/whatsapp_listen.py)
// The journal is jsonl: {id, ts, chat, alt, name, fromMe, text, media}. Messages that arrived while the listener was down are lost:
// WhatsApp gives no history on request.
import fs from 'node:fs';
import net from 'node:net';
import {DisconnectReason, die, hasCreds, INBOX, makeSock, out, PIDFILE, sendTo, SOCK} from './core.mjs';

const RECONNECT_MS = 3000;
let current = null;

function record(m) {
    if (!m.message || m.key.remoteJid === 'status@broadcast') return;
    const msg = m.message;
    const kind = Object.keys(msg).find((k) => k.endsWith('Message') && k !== 'extendedTextMessage') || '';
    const text = msg.conversation || msg.extendedTextMessage?.text || msg[kind]?.caption || '';
    if (!text && !kind) return;
    const row = {id: m.key.id, ts: Number(m.messageTimestamp) || Math.floor(Date.now() / 1000),
                 chat: m.key.remoteJid, alt: m.key.remoteJidAlt || m.key.participantAlt || '',
                 name: m.pushName || '', fromMe: Boolean(m.key.fromMe), text,
                 media: kind && kind !== 'conversation' ? {type: kind, file: msg[kind]?.fileName || ''} : null};
    fs.appendFileSync(INBOX, JSON.stringify(row) + '\n', {mode: 0o600});
}

async function connectLoop() {
    const sock = await makeSock();
    sock.ev.on('messages.upsert', ({messages, type}) => { if (type === 'notify') messages.forEach(record); });
    sock.ev.on('connection.update', ({connection, lastDisconnect}) => {
        if (connection === 'open') current = sock;
        if (connection !== 'close') return;
        current = null;
        const status = lastDisconnect?.error?.output?.statusCode;
        if (status === DisconnectReason.loggedOut || status === DisconnectReason.connectionReplaced) {
            process.stderr.write(`listener stopped: code ${status}\n`);
            cleanup(3);
        } else setTimeout(connectLoop, RECONNECT_MS);
    });
}

function serve() {
    const server = net.createServer((conn) => {
        let buf = '';
        conn.on('data', async (d) => {
            buf += d;
            if (!buf.includes('\n')) return;
            let reply;
            try {
                const req = JSON.parse(buf);
                if (!current) throw new Error('the listener is reconnecting — retry in a few seconds');
                reply = req.cmd === 'status' ? {ok: true, me: current.user?.id, listener: true}
                    : req.cmd === 'send' ? await sendTo(current, {...req, file: req.file || []})
                    : (() => { throw new Error('unknown command'); })();
            } catch (e) { reply = {ok: false, error: String(e.message || e)}; }
            conn.end(JSON.stringify(reply) + '\n');
        });
        conn.on('error', () => {});
    });
    server.listen(SOCK, () => fs.chmodSync(SOCK, 0o600));
}

function cleanup(code = 0) {
    for (const f of [SOCK, PIDFILE]) fs.rmSync(f, {force: true});
    process.exit(code);
}

if (!hasCreds()) die('no session — `login` first', 2);
fs.rmSync(SOCK, {force: true});   // the stale socket of a dead listener; a live Python wrapper rules this out
fs.writeFileSync(PIDFILE, String(process.pid), {mode: 0o600});
process.on('SIGTERM', () => cleanup(0));
process.on('SIGINT', () => cleanup(0));
serve();
await connectLoop();
out({ok: true, listening: true, pid: process.pid});
