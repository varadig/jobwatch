#!/usr/bin/env bash
# One step for the usual end of a change: commit the tracked changes, push, update the Pi.
# Usage: tools/ship.sh "commit message"   (the message is used as is: add any trailer lines to it)
set -euo pipefail
[ $# -ge 1 ] || { echo "Usage: tools/ship.sh \"commit message\"" >&2; exit 1; }
cd "$(dirname "$0")/.."
git add -u
git commit -q -m "$1"
git push -q origin "$(git branch --show-current)"
bash tools/deploy-pi.sh
