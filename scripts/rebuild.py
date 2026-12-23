#!/usr/bin/env python3
"""Helpers for the monthly rebuild of the released image (.github/workflows/rebuild.yml).

  python3 scripts/rebuild.py plan                 # the version, and the next rebuild's number
  python3 scripts/rebuild.py compare <old> <new>  # which packages differ between two images

Both write their answers to $GITHUB_OUTPUT, and `compare` its table to $GITHUB_STEP_SUMMARY, if set.
"""

import argparse
import json
import os
import re
import subprocess

from dev_build import Registry
from release_notes import version

# Runs inside an image: every Alpine and Python package with its version, and Python itself. The
# image has no apk to ask, only its list.
INVENTORY = """
import importlib.metadata, json, platform
found = {"python": platform.python_version()}
for entry in open("/lib/apk/db/installed").read().split("\\n\\n"):
    fields = dict(line.split(":", 1) for line in entry.splitlines() if line[:2] in ("P:", "V:"))
    if fields and not fields["P"].startswith("."):  # a group of packages (.python-rundeps), numbered by date
        found[f"{fields['P']} (Alpine)"] = fields["V"]
for package in importlib.metadata.distributions():
    found[f"{package.name} (Python)"] = package.version
print(json.dumps(found))
"""


def next_rebuild(current: str, tags: list[str]) -> str:
    """One past the highest <current>.<n> among *tags*, or 1."""
    numbers = [int(m[1]) for tag in tags if (m := re.fullmatch(rf"{re.escape(current)}\.(\d+)", tag))]
    return f"{current}.{max(numbers, default=0) + 1}"


def differences(old: dict[str, str], new: dict[str, str]) -> list[tuple[str, str, str]]:
    return [
        (name, old.get(name, "not included"), new.get(name, "removed"))
        for name in sorted(old.keys() | new.keys())
        if old.get(name) != new.get(name)
    ]


def _inventory(image: str) -> dict[str, str]:
    command = ["docker", "run", "--rm", "--entrypoint", "python3", image, "-c", INVENTORY]
    return json.loads(subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True).stdout)


def _append(variable: str, text: str) -> None:
    print(text, end="")
    if path := os.environ.get(variable):
        with open(path, "a") as out:
            out.write(text)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = ap.add_subparsers(dest="command", required=True)
    commands.add_parser("plan")
    compare = commands.add_parser("compare")
    compare.add_argument("old")
    compare.add_argument("new")
    args = ap.parse_args()

    if args.command == "plan":
        current = version()
        _append("GITHUB_OUTPUT", f"version={current}\nbuild={next_rebuild(current, Registry().tags())}\n")
        return

    rows = differences(_inventory(args.old), _inventory(args.new))
    table = "| Package | Was | Now |\n| --- | --- | --- |\n" + "".join(f"| {a} | {b} | {c} |\n" for a, b, c in rows)
    _append("GITHUB_STEP_SUMMARY", f"### {args.old}\n\n{table if rows else 'Nothing newer.'}\n\n")
    _append("GITHUB_OUTPUT", f"changed={'true' if rows else 'false'}\n")


if __name__ == "__main__":
    main()
