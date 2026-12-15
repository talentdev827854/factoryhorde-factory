#!/bin/sh
# Refresh the lock exports the Dockerfile installs from, then run the tests.
set -eu
cd "$(dirname "$0")/.."
uv lock
uv export --frozen --no-dev --no-emit-project --format requirements-txt -o requirements.lock >/dev/null
uv export --frozen --no-dev --no-emit-project --extra browser --format requirements-txt -o requirements-browser.lock >/dev/null
uv sync --frozen --no-install-project
PYTHONPATH=src uv run --no-sync pytest "$@"
