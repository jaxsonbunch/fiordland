"""The small JSON state file the original bot used for the release marker and download counter."""

from __future__ import annotations

import json
import os
from pathlib import Path

STATE_DIR = Path(os.environ.get("STATE_DIRECTORY", "/var/lib/fiordland-bot"))
STATE_FILE = STATE_DIR / "state.json"
DB_FILE = STATE_DIR / "bot.db"
CRED_FILE = Path(os.environ.get("CREDENTIALS_DIRECTORY", "/run/credentials/fiordland-bot.service")) / "token"


def load_state(path: Path | None = None) -> dict:
    try:
        return json.loads((path or STATE_FILE).read_text())
    except (OSError, ValueError):
        return {}


def save_state(state: dict, path: Path | None = None) -> None:
    target = path or STATE_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(target)
