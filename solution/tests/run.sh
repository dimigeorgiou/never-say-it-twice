#!/usr/bin/env bash
# Run plugin unit tests (no Claude required).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
python3 tests/test_nsit.py
echo "All nsit tests passed."
