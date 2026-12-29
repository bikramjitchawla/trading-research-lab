"""Vercel function for /mcp (R31). A thin wrapper: every rule is in ai_trading_report_card.mcp_server."""

from http.server import BaseHTTPRequestHandler
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ai_trading_report_card import mcp_server  # noqa: E402


class handler(BaseHTTPRequestHandler):
    # The base class speaks HTTP/1.0, so the connection closes after each reply and an unread body is dropped.

    def __getattr__(self, name):
        if name.startswith("do_"):  # every HTTP method, so unusual ones get 405 too
            return self._answer
        raise AttributeError(name)

    def _answer(self):
        reply = mcp_server.refuse(self.command, self.headers)
        if not reply:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            reply = mcp_server.handle(self.command, self.headers, body)
        status, headers, body = reply
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def handle(self):
        try:
            super().handle()
        except OSError:  # the caller hung up; there is nobody to answer and nothing to log
            pass

    def log_message(self, *args):
        """Log nothing."""
