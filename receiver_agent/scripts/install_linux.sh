#!/usr/bin/env bash
set -euo pipefail
AGENT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$AGENT_ROOT"

python3 -m venv .venv
./.venv/bin/python -m pip install --upgrade pip
./.venv/bin/python -m pip install -r "$AGENT_ROOT/requirements.txt"

echo "Receiver Agent installation complete."
echo "Copy agent_config.example.json to agent_config.json and configure your provisioned credentials."
