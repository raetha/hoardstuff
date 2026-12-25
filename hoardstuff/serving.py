"""Gunicorn's settings that are code (docker/entrypoint.py names this file).

Its main process runs this, so nothing here may load HoardStuff's settings (see worker.py)."""

import json
import os
from pathlib import Path


def _asked_to_put_back() -> bool:
    try:
        return json.loads(Path(os.environ["HOARDSTUFF_DATA_DIR"], "restore.json").read_text())["step"] == "go"
    except OSError, ValueError, LookupError, TypeError:
        return False


def on_exit(server) -> None:
    """Starts over instead of stopping when someone asked for a backup to be put back, so that the container goes on.
    All of HoardStuff has stopped by then, and entrypoint.py does the rest."""
    entrypoint = os.environ.get("HOARDSTUFF_ENTRYPOINT")
    if not entrypoint or not _asked_to_put_back():
        return
    server.log.info("Putting a backup back")
    os.closerange(3, min(1 << 16, os.sysconf("SC_OPEN_MAX")))
    os.execvp("python3", ["python3", entrypoint])
