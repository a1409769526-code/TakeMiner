#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec .venv/bin/python -m uvicorn takeminer.web:app --host 127.0.0.1 --port "${1:-${PORT:-8765}}" --no-proxy-headers --no-access-log
