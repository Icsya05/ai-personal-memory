"""Stable vocabulary for the calling assistant. No model or user data required."""
import json
import re
from pathlib import Path

_CONFIG = json.loads(Path(__file__).with_name("web").joinpath("transfer.json").read_text(encoding="utf8"))
GUIDE = _CONFIG["guide"]
INSTRUCTION = _CONFIG["intro"] + "\n" + "\n".join(
    f"{label} — {purpose}" for label, purpose in GUIDE.items())
CONFLICT = _CONFIG["conflict"]
QUESTIONS = [(label, re.compile(a), re.compile(b)) for label, a, b in _CONFIG["questions"]]
