#!/usr/bin/env python3
"""Run cumulative offline gates, independently of the caller's working directory."""

import argparse
import json
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]


def deny_network(*args, **kwargs):
    raise AssertionError("Network access is forbidden in the offline harness")


def main():
    manifest = json.loads((ROOT / "harness/manifest.json").read_text())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=list(manifest["stages"]))
    args = parser.parse_args()
    stage = args.stage or manifest["active_stage"]
    print(f"Gate: {stage} (cumulative, offline). Scaffold success is not MVP success.", flush=True)
    with patch.object(socket, "create_connection", deny_network), \
         patch.object(socket.socket, "connect", deny_network), \
         patch.object(socket.socket, "connect_ex", deny_network), \
         patch.object(socket, "getaddrinfo", deny_network):
        suite = unittest.TestSuite()
        for name, entry in manifest["stages"].items():
            for filename in entry["tests"]:
                suite.addTests(unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern=filename))
            if name == stage:
                break
        outcome = unittest.TextTestRunner(verbosity=2).run(suite)
    # Skips and expected failures cannot certify a milestone.
    return 0 if outcome.wasSuccessful() and not outcome.skipped and not outcome.expectedFailures else 1


if __name__ == "__main__":
    raise SystemExit(main())
