"""Serve the existing guided interface from a local source checkout."""
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
EXAMPLES = ROOT / "examples" / "synthetic"
ASSETS = {
    "/app.js": (WEB / "app.js", "text/javascript"),
    "/theme.js": (WEB / "theme.js", "text/javascript"),
    "/local.js": (WEB / "local.js", "text/javascript"),
    "/try.js": (WEB / "try.js", "text/javascript"),
    "/keep.json": (WEB / "keep.json", "application/json"),
    "/icon.svg": (WEB / "icon.svg", "image/svg+xml"),
    "/fonts/ibm-plex-sans-latin.woff2": (WEB / "fonts" / "ibm-plex-sans-latin.woff2", "font/woff2"),
    "/fonts/ibm-plex-sans-latin-ext.woff2": (WEB / "fonts" / "ibm-plex-sans-latin-ext.woff2", "font/woff2"),
    "/examples/candles.csv": (EXAMPLES / "candles.csv", "text/csv"),
    "/examples/decisions.jsonl": (EXAMPLES / "decisions.jsonl", "application/x-ndjson"),
    "/examples/order-history.csv": (ROOT / "examples" / "groww" / "order-history.csv", "text/csv"),
    "/examples/strategy-trades.csv": (ROOT / "examples" / "strategy" / "strategy-trades.csv", "text/csv"),
    "/examples/config.json": (EXAMPLES / "config.json", "application/json"),
}
CSP = ("default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'unsafe-inline'; "
       "img-src 'self'; font-src 'self'; frame-src 'self' blob:; frame-ancestors 'none'; form-action 'none'; base-uri 'none'")


def available():
    return (ROOT / "src" / "ai_trading_report_card" / "local_ui.py").resolve() == Path(__file__).resolve() and (
        (WEB / "index.html").is_file() and all(path.is_file() for path, _ in ASSETS.values()))


def home(token):
    # Keep a single layout. Local scripts and privacy copy replace the hosted runtime.
    page = (WEB / "index.html").read_text(encoding="utf-8")
    page = "\n".join(line for line in page.splitlines()
                     if not line.startswith(('<meta http-equiv=', '<script src="https://', '<nav aria-label="Popular pages">', '<link rel="canonical"')))
    return (page.replace('<meta name="referrer" content="no-referrer">',
                         f'<meta name="form-token" content="{escape(token)}">')
            .replace('<!-- local navigation -->',
                     '<a class="explore-link" href="/explore">Explore a stock</a>')
            .replace('<!-- local tools -->',
                     '<a href="/classic">Groww import &amp; classic form</a>')
            .replace('<!-- local privacy -->',
                     '<p><strong>You are using the local app. Your files are processed on this computer. '
                     'The rest of this page describes the public website.</strong></p>')
            .replace('Files stay in your browser. The calculator downloads once, when you first open a tool (about 10 MB).',
                     'Your files are processed on this computer.')
            .replace('<script src="app.js">', '<script src="local.js"></script>\n<script src="app.js">'))
