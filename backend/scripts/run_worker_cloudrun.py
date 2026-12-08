#!/usr/bin/env python3
"""Google Cloud Run entrypoint for Celery worker (+ optional Beat) with HTTP health probe.

Cloud Run Services require listening on $PORT for startup/liveness checks. This wrapper:
1. Serves GET /healthz on 0.0.0.0:$PORT (200 while Celery is alive, 503 otherwise).
2. Runs Celery worker (with embedded Beat when CELERY_RUN_BEAT=true) in a child process.
3. Forwards SIGTERM/SIGINT cleanly so in-flight resume tasks finish gracefully.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_worker_proc: subprocess.Popen | None = None


class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        alive = _worker_proc is not None and _worker_proc.poll() is None
        status = 200 if alive else 503
        body = b"ok\n" if alive else b"worker_down\n"
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


def main() -> int:
    global _worker_proc

    port = int(os.environ.get("PORT", "8080"))
    concurrency = os.environ.get("CELERY_CONCURRENCY", "2")
    run_beat = os.environ.get("CELERY_RUN_BEAT", "true").strip().casefold() in {"1", "true", "yes"}

    cmd = [
        "celery",
        "-A",
        "app.ai_features.resumes.celery_app:celery_app",
        "worker",
        "-Q",
        "resumes,celery",
        "-l",
        os.environ.get("LOG_LEVEL", "info").lower(),
        "--concurrency",
        str(concurrency),
        "--without-gossip",
        "--without-mingle",
    ]
    if run_beat:
        cmd.extend(["-B", "--schedule", "/tmp/celerybeat-schedule"])

    _worker_proc = subprocess.Popen(cmd)

    server = ThreadingHTTPServer(("0.0.0.0", port), _HealthHandler)
    http_thread = threading.Thread(target=server.serve_forever, daemon=True)
    http_thread.start()

    def _handle_shutdown(signum, _frame) -> None:
        if _worker_proc is not None and _worker_proc.poll() is None:
            _worker_proc.send_signal(signum)

    signal.signal(signal.SIGTERM, _handle_shutdown)
    signal.signal(signal.SIGINT, _handle_shutdown)

    exit_code = _worker_proc.wait()
    server.shutdown()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
