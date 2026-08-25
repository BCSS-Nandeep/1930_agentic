#!/usr/bin/env python3
"""TLS terminator on :3004 → plain HTTP uvicorn on 127.0.0.1:8000.

Browser mic needs a secure context; keep one public port (3004) as HTTPS.
"""
from __future__ import annotations

import argparse
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class _Proxy(BaseHTTPRequestHandler):
    upstream = "http://127.0.0.1:8000"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        print("[%s] %s" % (self.log_date_time_string(), fmt % args), flush=True)

    def _forward(self, method: str) -> None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length) if length else None
        url = self.upstream + self.path
        headers = {
            k: v
            for k, v in self.headers.items()
            if k.lower() not in {"host", "content-length", "transfer-encoding", "connection"}
        }
        headers["Host"] = "127.0.0.1:8000"
        req = Request(url, data=body, headers=headers, method=method)
        try:
            with urlopen(req, timeout=120) as resp:
                data = resp.read()
                self.send_response(resp.status)
                for k, v in resp.headers.items():
                    if k.lower() in {"transfer-encoding", "connection", "content-encoding"}:
                        continue
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        except HTTPError as exc:
            data = exc.read()
            self.send_response(exc.code)
            self.send_header("Content-Type", exc.headers.get("Content-Type", "text/plain"))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except URLError as exc:
            msg = ("upstream error: %s" % exc).encode()
            self.send_response(502)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)

    def do_GET(self) -> None:
        self._forward("GET")

    def do_POST(self) -> None:
        self._forward("POST")

    def do_OPTIONS(self) -> None:
        self._forward("OPTIONS")

    def do_HEAD(self) -> None:
        self._forward("HEAD")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--listen", default="0.0.0.0")
    p.add_argument("--port", type=int, default=3004)
    p.add_argument("--upstream", default="http://127.0.0.1:8000")
    p.add_argument("--cert", required=True)
    p.add_argument("--key", required=True)
    args = p.parse_args()

    _Proxy.upstream = args.upstream.rstrip("/")
    httpd = ThreadingHTTPServer((args.listen, args.port), _Proxy)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certfile=args.cert, keyfile=args.key)
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    print(
        "HTTPS proxy listening on https://%s:%s → %s"
        % (args.listen, args.port, _Proxy.upstream),
        flush=True,
    )
    httpd.daemon_threads = True
    httpd.serve_forever()


if __name__ == "__main__":
    main()
