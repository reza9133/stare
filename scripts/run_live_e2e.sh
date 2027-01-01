#!/usr/bin/env bash
# One command (for example in a GitHub Codespace): install, offline gate, live run on Studionet.
#
#   scripts/run_live_e2e.sh --deploy            # deploy contracts/stare.py, then run everything
#   scripts/run_live_e2e.sh --address 0x...     # run against a contract you deployed
#   scripts/run_live_e2e.sh --resume            # continue an interrupted run
#
# All arguments go to scripts/live_e2e.py.  SKIP_CHECK=1 skips the offline gate.
set -euo pipefail
cd "$(dirname "$0")/.."

[ "$#" -ge 1 ] || { echo "usage: $0 --deploy | --address 0x... | --resume" >&2; exit 2; }
PYTHON="${PYTHON:-python3}"

"$PYTHON" -m pip install --quiet -r requirements.txt
export GENVM_VERSION="v0.6.0-rc16"
if [ "${SKIP_CHECK:-0}" != "1" ]; then
  "$PYTHON" scripts/check.py
fi
exec "$PYTHON" scripts/live_e2e.py "$@"
