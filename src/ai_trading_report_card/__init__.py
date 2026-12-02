"""Offline evaluator for saved trading decisions: validate, replay, summarize, report."""

import json
from importlib.resources import files

__version__ = "0.1.0"


def development_stage():
    """Packaged stage metadata; kept in sync with harness/manifest.json."""
    return json.loads(files(__package__).joinpath("development-stage.json").read_text())
