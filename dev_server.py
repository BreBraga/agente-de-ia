"""Roda o painel no seu computador, igual à Vercel.

Uso (PowerShell):
  $env:SUPABASE_URL="https://xxxx.supabase.co"
  $env:SUPABASE_ANON_KEY="..."
  $env:SUPABASE_SERVICE_ROLE_KEY="..."
  python dev_server.py            # abre em http://127.0.0.1:8780
"""
import mimetypes
import os
import sys
from http.server import ThreadingHTTPServer
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "api"))
import index  # noqa: E402

PUBLIC = os.path.join(ROOT, "public")
PAGES = {"/": "admin.html", "/admin": "admin.html", "/login": "login.html"}


class Dev(index.handler):
    def _static(self):
        path = urlparse(self.path).path
        if path in PAGES:
            rel = PAGES[path]
        elif path.startswith("/r/"):
            rel = "gravar.html"
        else:
            rel = path.lstrip("/")
        full = os.path.normpath(os.path.join(PUBLIC, rel))
        if not full.startswith(PUBLIC) or not os.path.isfile(full):
            self.cookies_out = []
            return self._send(404, b"404", "text/plain")
        with open(full, "rb") as f:
            body = f.read()
        self.cookies_out = []
        self._send(200, body, mimetypes.guess_type(full)[0] or "application/octet-stream")

    def do_GET(self):
        if urlparse(self.path).path.startswith("/api/"):
            return super().do_GET()
        self._static()


if __name__ == "__main__":
    port = int(os.environ.get("PORT") or 8780)
    print(f"Fábrica de Agentes em http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Dev).serve_forever()
