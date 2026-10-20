#!/usr/bin/env bash
set -euo pipefail
repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ -x "$repo_dir/.venv/bin/python" ]]; then
    exec "$repo_dir/.venv/bin/python" -m streamdock_linux "$@"
fi
export PYTHONPATH="$repo_dir/src${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m streamdock_linux "$@"
