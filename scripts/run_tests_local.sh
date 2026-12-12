#!/usr/bin/env bash
# Run the full local test suite (pure + ha_framework native) with the env the
# suite requires. Both variables are mandatory so a missing env can never be
# mistaken for a code regression:
#   NODE   - node executable; card-wire native tests shell out to it
#   PYTHON - python of the venv that has `homeassistant` installed
# TMPDIR defaults to a fresh temp dir (HA storage writes there).
set -euo pipefail
cd "$(dirname "$0")/.."
: "${NODE:?set NODE to a node executable (card-wire native tests shell out to it)}"
: "${PYTHON:?set PYTHON to the venv python with homeassistant installed}"
export TMPDIR="${TMPDIR:-$LOCALAPPDATA/Temp}"
export TEMP="$TMPDIR" TMP="$TMPDIR"
"$PYTHON" -m unittest discover -s tests 2>&1 | tail -2
"$PYTHON" -m unittest discover -s tests/ha_framework -t tests/ha_framework 2>&1 | tail -2