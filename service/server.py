"""HouseGen web service: the model, outside Grasshopper.

    python3 service/server.py [port]          (default 8765, standard library only)

    POST /api/generate     body: HouseGen request JSON (see housegen/api.py) -> house JSON
    GET  /api/meta         room colours, request keys, schema version
    GET  /api/health       "ok"
    GET  /                 the web client (web/index.html)
    GET  /data/...         dataset outlines, batch results and previews (data/cvcfp/)

Clients: the web page, the dataset batch runner (calls housegen.api directly) and, through
Hops or a GhPython HTTP call, Grasshopper - which then only draws what comes back.
"""
import json
import mimetypes
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from housegen import standards  # noqa: E402
from housegen.api import GENERATE_KEYS, SCHEMA, run  # noqa: E402

STATIC = {"/": os.path.join(ROOT, "web"), "/data/": os.path.join(ROOT, "data", "cvcfp")}
MAX_BODY = 2 * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    server_version = "HouseGen/1"

    def _send(self, code, body, ctype="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self._send(204, b"")

    def do_POST(self):
        if self.path.split("?")[0] != "/api/generate":
            return self._send(404, {"error": "not found"})
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BODY:
            return self._send(400, {"error": "missing or oversized body"})
        try:
            req = json.loads(self.rfile.read(n).decode("utf-8"))
        except ValueError as e:
            return self._send(400, {"error": "invalid JSON: %s" % e})
        if not isinstance(req, dict) or not isinstance(req.get("boundary"), list):
            return self._send(400, {"error": "expected an object with a 'boundary' list"})
        self._send(200, run(req))

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/health":
            return self._send(200, {"ok": True, "schema": SCHEMA})
        if path == "/api/meta":
            return self._send(200, {"schema": SCHEMA, "keys": list(GENERATE_KEYS),
                                    "colours": standards.COLOURS})
        for prefix in ("/data/", "/"):
            if path.startswith(prefix):
                base = STATIC[prefix]
                rel = path[len(prefix):] or "index.html"
                full = os.path.realpath(os.path.join(base, rel))
                if not full.startswith(os.path.realpath(base) + os.sep) or not os.path.isfile(full):
                    return self._send(404, {"error": "not found"})
                with open(full, "rb") as fh:
                    data = fh.read()
                ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
                return self._send(200, data, ctype)
        self._send(404, {"error": "not found"})

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.command, self.path))


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("HouseGen service on http://127.0.0.1:%d" % port)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
