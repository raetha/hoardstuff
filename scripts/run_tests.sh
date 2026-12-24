#!/usr/bin/env bash
# Lint and test HoardStuff. Makes .venv on first run; arguments go to pytest,
# which runs a test on each core at once (-n 0 for one at a time, such as to use a debugger).
#
#   bash scripts/run_tests.sh                 # everything, on SQLite
#   bash scripts/run_tests.sh -k lookup -x    # some of it
#
# HOARDSTUFF_DATABASE_URL runs the tests on another database.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# The Python the image has. Where it isn't installed, uv fetches it.
if ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info < (3, 15))' 2> /dev/null; then
    if command -v python3.15 > /dev/null; then
        python3.15 -m venv --clear .venv
    elif command -v uvx > /dev/null; then
        uvx uv@latest venv -q --clear --seed --python 3.15 .venv
    else
        echo "Python 3.15 is needed: install it, or uv (https://docs.astral.sh/uv/)." >&2
        exit 1
    fi
    .venv/bin/pip install -q -r requirements.txt -r requirements-dev.txt
fi
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python scripts/release_notes.py check
.venv/bin/python scripts/check_migrations.py
.venv/bin/python -m pytest -q -n auto "$@"
