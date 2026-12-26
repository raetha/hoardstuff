#!/usr/bin/env python3
"""Checks that migrations are only ever added: scripts/check_migrations.py [<commit>]

Databases of test builds are brought up to date, so a migration that is in an earlier commit has to stay as it is
there, or have one of a release in its place (`release_migrations.py`). Without a commit, that is where this branch
left origin/dev.

Each app's migrations/latest.txt names its newest one. Two branches that both add a migration then conflict in git,
instead of leaving dev with two that don't know of each other."""

import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MIGRATION = re.compile(r"hoardstuff/\w+/migrations/\d{4}_\w+\.py")


def _git(*args: str) -> str | None:
    done = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=False)
    return done.stdout if done.returncode == 0 else None


def replaced(root: Path = ROOT) -> set[str]:
    """The migrations that one of a release stands for."""
    found = set()
    for path in root.glob("hoardstuff/*/migrations/*_release_*.py"):
        for one in ast.walk(ast.parse(path.read_text())):
            if isinstance(one, ast.Assign) and [getattr(name, "id", "") for name in one.targets] == ["replaces"]:
                found |= {f"hoardstuff/{app}/migrations/{name}.py" for app, name in ast.literal_eval(one.value)}
    return found


def changed(commit: str) -> list[str]:
    """The migrations of a commit that aren't here any more as they were, and that nothing stands for."""
    names, folded = (_git("ls-tree", "-r", "--name-only", commit) or "").splitlines(), replaced()

    def fine(name: str) -> bool:
        path = ROOT / name
        return path.read_text() == _git("show", f"{commit}:{name}") if path.exists() else name in folded

    return [name for name in names if MIGRATION.fullmatch(name) and not fine(name)]


def not_named(root: Path = ROOT) -> list[str]:
    """What is wrong in the files that name the newest migrations."""
    wrong = []
    for folder in sorted(root.glob("hoardstuff/*/migrations")):
        newest = max(path.stem for path in folder.glob("[0-9]*.py"))
        latest = folder / "latest.txt"
        if not latest.exists() or latest.read_text().strip() != newest:
            wrong.append(f"{latest.relative_to(root)} has to say {newest}")
        numbers = [path.name[:4] for path in folder.glob("[0-9]*.py")]
        wrong += [f"{folder.relative_to(root)} has {n} twice" for n in sorted(set(numbers)) if numbers.count(n) > 1]
    return wrong


def main() -> None:
    commit = sys.argv[1] if len(sys.argv) > 1 else (_git("merge-base", "HEAD", "origin/dev") or "").strip()
    wrong = not_named()
    if commit and _git("rev-parse", "--verify", f"{commit}^{{commit}}"):
        wrong += [f"{name} was changed or removed. Put it back, and add a new migration" for name in changed(commit)]
    else:
        print("There is no earlier commit to compare the migrations with.")
    if wrong:
        sys.exit(
            "Migrations:\n" + "\n".join(f"- {one}" for one in wrong) + '\nSee "Migrations" in docs/development.md.'
        )


if __name__ == "__main__":
    main()
