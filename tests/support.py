import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples/synthetic"


def read_json(path):
    return json.loads(Path(path).read_text())


def cases():
    return read_json(ROOT / "harness/cases.json")["cases"]
