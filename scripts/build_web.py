#!/usr/bin/env python3
"""Build the static hosted app (R15): web/ pages + the browser-side Python modules + examples.

    python3 scripts/build_web.py            # -> web-dist/
    python3 scripts/build_web.py --out DIR

Deterministic: the same sources give byte-identical output. Never ships network
code (sources/), tests or local data. Only replaces a directory it built itself.
"""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_pages  # noqa: E402

PACKAGE = ROOT / "src" / "ai_trading_report_card"
MARKER = ".trading-research-lab-build"
PYTHON_FILES = ("__init__.py", "contracts.py", "numeric.py", "engine.py", "metrics.py", "report.py", "webapp.py",
                "browser.py", "trades.py", "trust.py", "plan.py", "ipo.py", "ipo_pdf.py",
                "vendor/pypdf-7.4.2-py3-none-any.whl", "development-stage.json")
WEB_FILES = ("index.html", "404.html", "app.js", "theme.js", "try.js", "keep.json", "icon.svg", "og.png", "fonts/ibm-plex-sans-latin.woff2", "fonts/ibm-plex-sans-latin-ext.woff2",
             "fonts/OFL.txt")
EXAMPLE_FILES = ("decisions.jsonl", "candles.csv", "config.json")


def build(out):
    out = Path(out).resolve()
    protected = {ROOT, ROOT / "web", ROOT / "src", PACKAGE, ROOT / "examples", ROOT / "examples" / "synthetic"}
    if out in protected or out in ROOT.parents:
        raise SystemExit(f"refusing to build into {out}: it is a source directory")
    if out.exists():
        # Only ever delete a directory this script created (it carries the marker file).
        if any(out.iterdir()) and not (out / MARKER).exists():
            raise SystemExit(f"refusing to replace {out}: it is not empty and was not created by this script")
        shutil.rmtree(out)
    (out / "py" / "ai_trading_report_card" / "vendor").mkdir(parents=True)
    (out / "examples").mkdir()
    (out / "fonts").mkdir()

    for name in WEB_FILES:
        shutil.copyfile(ROOT / "web" / name, out / name)
    for name in EXAMPLE_FILES:
        shutil.copyfile(ROOT / "examples" / "synthetic" / name, out / "examples" / name)
    shutil.copyfile(ROOT / "examples" / "groww" / "order-history.csv", out / "examples" / "order-history.csv")
    shutil.copyfile(ROOT / "examples" / "strategy" / "strategy-trades.csv", out / "examples" / "strategy-trades.csv")
    for name, text in build_pages.static_pages().items():
        (out / name).parent.mkdir(exist_ok=True)
        (out / name).write_text(text, encoding="utf-8")
    entries = []
    for name in PYTHON_FILES:
        data = (PACKAGE / name).read_bytes()
        (out / "py" / "ai_trading_report_card" / name).write_bytes(data)
        entries.append({"path": f"ai_trading_report_card/{name}", "sha256": hashlib.sha256(data).hexdigest(),
                        "bytes": len(data)})
    manifest = {"package": "ai_trading_report_card", "files": entries}
    (out / "py" / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    (out / MARKER).write_text("Built by scripts/build_web.py; safe to delete.\n")
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", default=str(ROOT / "web-dist"), help="output directory (default web-dist/)")
    args = parser.parse_args(argv)
    out = build(args.out)
    count = sum(1 for p in out.rglob("*") if p.is_file())
    print(f"Built {count} files into {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
