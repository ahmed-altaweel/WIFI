#!/usr/bin/env bash
set -euo pipefail
AGENT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONFIG_PATH="${1:-$AGENT_ROOT/agent_config.json}"
cd "$AGENT_ROOT"

PYTHON_BIN="python3"
if [ -x "$AGENT_ROOT/.venv/bin/python" ]; then
  PYTHON_BIN="$AGENT_ROOT/.venv/bin/python"
fi

exec "$PYTHON_BIN" "$AGENT_ROOT/main.py" --config "$CONFIG_PATH"
