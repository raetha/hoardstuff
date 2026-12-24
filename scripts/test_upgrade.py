#!/usr/bin/env python3
"""Checks that a database with sample collections from an earlier commit can be brought up to date with this one:
scripts/test_upgrade.py <commit>

Uses HOARDSTUFF_DATABASE_URL, which has to be empty, or else a SQLite database that is thrown away."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def upgrade() -> None:
    sys.path.insert(0, str(ROOT))
    os.environ["DJANGO_SETTINGS_MODULE"] = "hoardstuff.settings"
    import django

    django.setup()
    from django.apps import apps
    from django.db import connection

    from hoardstuff.inventory.models import Item
    from hoardstuff.siteconfig import structure

    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM inventory_item")
        before = cursor.fetchone()[0]
    left = structure.bring_up_to_date()
    if left:
        sys.exit("The database isn't as it should be:\n" + "\n".join(f"- {one.what}" for one in left))
    if not before or Item.everything.count() != before:
        sys.exit(f"There were {before} things, and now {Item.everything.count()}.")
    for model in apps.get_models():  # every column can be read
        list(model._base_manager.all()[:50])
    print(f"Brought up to date, with all {before} things.")


def main(commit: str) -> None:
    with tempfile.TemporaryDirectory(prefix="hoardstuff-upgrade-") as work:
        old, data = Path(work) / "old", Path(work) / "data"
        data.mkdir()
        environment = {**os.environ, "HOARDSTUFF_DATA_DIR": str(data), "HOARDSTUFF_DEBUG": "1"}
        environment.pop("DJANGO_SETTINGS_MODULE", None)

        def run(*args: str, where: Path) -> None:
            subprocess.run([sys.executable, *args], cwd=where, env=environment, check=True)

        subprocess.run(["git", "-C", str(ROOT), "worktree", "add", "-q", "--detach", str(old), commit], check=True)
        try:
            if not (old / "manage.py").exists():
                print(f"{commit} has no database yet.")
                return
            run("manage.py", "migrate", "-v0", where=old)
            run("manage.py", "demo", where=old)
            run(str(Path(__file__).resolve()), "--upgrade", where=ROOT)
        finally:
            subprocess.run(["git", "-C", str(ROOT), "worktree", "remove", "--force", str(old)], check=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: test_upgrade.py <commit>")
    upgrade() if sys.argv[1] == "--upgrade" else main(sys.argv[1])
