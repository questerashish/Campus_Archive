"""
Concurrent Offline WSGI Server Runner (`campusvault_django/wsgi_server.py`).

Uses **Waitress** automatically if available in `.python_packages` / host Python,
and otherwise falls back to a multi-threaded standard-library `ThreadingWSGIServer`
(`wsgiref` + `socketserver.ThreadingMixIn`) so kiosk visitors and uploads run
concurrently without Django's single-threaded dev server.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

BASE_DIR = Path(__file__).resolve().parent.parent
LOCAL_PKGS = BASE_DIR / ".python_packages"
if LOCAL_PKGS.is_dir() and str(LOCAL_PKGS) not in sys.path:
    sys.path.insert(0, str(LOCAL_PKGS))
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "campusvault_django.settings")

from django.contrib.staticfiles.handlers import StaticFilesHandler  # noqa: E402
from django.core.wsgi import get_wsgi_application  # noqa: E402


class _ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    allow_reuse_address = True


class _QuietHandler(WSGIRequestHandler):
    def log_message(self, format: str, *args) -> None:
        sys.stderr.write(f"[WSGI] {self.address_string()} - {format % args}\n")


def serve() -> None:
    host = os.environ.get("DJANGO_HOST", "127.0.0.1")
    port = int(os.environ.get("DJANGO_PORT", "8001"))
    threads = int(os.environ.get("WSGI_THREADS", "8"))

    app = StaticFilesHandler(get_wsgi_application())

    try:
        import waitress  # type: ignore

        print(f"Starting MCTE Waitress WSGI server at http://{host}:{port}/ (threads={threads})")
        waitress.serve(
            app,
            host=host,
            port=port,
            threads=threads,
            max_request_body_size=2_300_000_000,  # ~2.1 GB: streaming uploads incl. event videos (2 GB max)
        )
        return
    except ImportError:
        pass

    print(f"Starting MCTE Multi-Threaded WSGI server at http://{host}:{port}/")
    with make_server(
        host,
        port,
        app,
        server_class=_ThreadingWSGIServer,
        handler_class=_QuietHandler,
    ) as httpd:
        httpd.serve_forever()


if __name__ == "__main__":
    serve()
