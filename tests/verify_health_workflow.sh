#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

export PYTHONPATH="$repo_root${PYTHONPATH:+:$PYTHONPATH}"

printf '==> Ruff\n'
ruff check tests/test_health_cli.py

printf '\n==> Unit tests\n'
python3 -m unittest tests/test_health_cli.py
