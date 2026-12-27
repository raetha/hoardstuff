"""Copies the packages of the marketplace into HoardStuff, which comes with all of them.

    git clone https://github.com/raetha/hoardstuff-marketplace ../hoardstuff-marketplace
    .venv/bin/python scripts/get_packages.py ../hoardstuff-marketplace

It checks each first. from.json then says which commit they are from, and has the fingerprint of every file, so that a
test sees when someone changed the copy."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hoardstuff.packages.__main__ import main as check  # noqa: E402
from hoardstuff.packages.checking import SECTIONS  # noqa: E402

INCLUDED = ROOT / "hoardstuff" / "packages" / "included"


def fingerprints(folder: Path) -> dict[str, str]:
    return {
        path.relative_to(folder).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for section in SECTIONS
        for path in sorted((folder / section).rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def main(source: Path) -> None:
    def git(*words: str) -> str:
        return subprocess.run(["git", "-C", source, *words], check=True, capture_output=True, text=True).stdout.strip()

    if git("status", "--porcelain"):
        sys.exit("The marketplace has changes that aren't committed.")
    if check([str(source)]):
        sys.exit("Nothing was copied.")
    for section in SECTIONS:
        shutil.rmtree(INCLUDED / section, ignore_errors=True)
        shutil.copytree(source / section, INCLUDED / section, ignore=shutil.ignore_patterns("__pycache__"))
    about = {"commit": git("rev-parse", "HEAD"), "files": fingerprints(INCLUDED)}
    (INCLUDED / "from.json").write_text(json.dumps(about, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
