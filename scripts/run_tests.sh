#!/usr/bin/env bash
# Lint and test HoardStuff. Makes .venv on first run; arguments go to pytest.
#
#   bash scripts/run_tests.sh                 # everything, on SQLite
#   bash scripts/run_tests.sh -k lookup -x    # some of it
#
# HOARDSTUFF_DATABASE_URL runs the tests on another database.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

if [ ! -x .venv/bin/python ]; then
    python3 -m venv .venv
    .venv/bin/pip install -q -r requirements.txt -r requirements-dev.txt
fi
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python scripts/release_notes.py check
.venv/bin/python -m pytest -q "$@"
