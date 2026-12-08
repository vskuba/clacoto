#!/usr/bin/env python3
"""Учебный HTTP-эхо: 503 в первую половину попыток, дальше 200.

Нужен, чтобы отрабатывать повтор запроса: первый `curl` почти всегда ловит
503, а через пару попыток ответ уже 200 — ровно как живой провайдер на техработе.

    python3 api/mock.py 8091        # порт по умолчанию 8091
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

STATE = {'calls': 0}
FAIL_FIRST = 2


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        STATE['calls'] += 1
        ok = STATE['calls'] > FAIL_FIRST
        body = json.dumps({'ok': ok, 'call': STATE['calls'],
                           'echo': self.path}, ensure_ascii=False).encode()
        self.send_response(200 if ok else 503)
        self.send_header('content-type', 'application/json; charset=utf-8')
        self.send_header('content-length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == '__main__':
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8091
    HTTPServer(('127.0.0.1', port), Handler).serve_forever()
