#!/usr/bin/env bash
# Shared launcher for nsit hook commands. Reads Claude Code JSON on stdin.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CMD="${1:?missing nsit subcommand}"
export PYTHONPATH="${ROOT}/lib${PYTHONPATH:+:$PYTHONPATH}"
if command -v python3 >/dev/null 2>&1; then
  PY=python3
elif command -v python >/dev/null 2>&1; then
  PY=python
else
  echo "[nsit] python3 required" >&2
  exit 0
fi
exec "$PY" "${ROOT}/lib/nsit.py" "$CMD"
