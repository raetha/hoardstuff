"""Makes a service for a test, as someone could add one."""

import json
from pathlib import Path

from hoardstuff import packages
from hoardstuff.packages import checking


def a_service(folder: Path, key: str, code: str, *, checked=True, **spec) -> packages.Package:
    """A package with this code. What is wrong with it is only found when it starts, unless it is *checked*."""
    spec = {
        "format": 1, "package": key, "version": "1.0.0", "name": key.title(), "about": "For a test.",
        "kinds": ["books"], "does": ["details"], "websites": [f"{key}.example"],
    } | spec  # fmt: skip
    folder = folder / key
    folder.mkdir()
    (folder / "service.json").write_text(json.dumps(spec))
    (folder / "__init__.py").write_text(code)
    return packages.Package(*(checking.look(folder, "services") if checked else (spec, {})), folder, "services", "own")
