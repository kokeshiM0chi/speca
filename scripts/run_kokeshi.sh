#!/usr/bin/env bash
# Run the full SPECA pipeline (01a -> 04) driven by .env.
#
#   bash scripts/run_kokeshi.sh [extra run_phase.py flags, e.g. --workers 4 --force]
#
# - 01a / 01b always run on the claude runtime (they need MCP + skills).
# - 01e / 02c / 03 / 04 run on ORCHESTRATOR_RUNNER from .env (e.g. codex).
# - Clones the target repo into ./target_workspace from outputs/TARGET_INFO.json
#   if it is not there yet.
# See README_FOR_KOKESHI.md.
set -euo pipefail

cd "$(dirname "$0")/.."
ENV_FILE="${SPECA_ENV_FILE:-.env}"

die() { echo "ERROR: $*" >&2; exit 1; }

[ -f "$ENV_FILE" ] || die "$ENV_FILE not found. Run: cp .env.example .env  (then edit it)"
[ -f outputs/TARGET_INFO.json ] || die "outputs/TARGET_INFO.json not found (see README_FOR_KOKESHI.md step 3)"
[ -f outputs/BUG_BOUNTY_SCOPE.json ] || die "outputs/BUG_BOUNTY_SCOPE.json not found (see README_FOR_KOKESHI.md step 3)"
command -v claude >/dev/null 2>&1 || die "claude CLI not found (needed for 01a/01b): npm install -g @anthropic-ai/claude-code"

# --- Target checkout ---------------------------------------------------------
if [ ! -d target_workspace/.git ]; then
  read -r REPO COMMIT < <(uv run python3 -c '
import json
t = json.load(open("outputs/TARGET_INFO.json"))
print(t["target_repo"], t["target_commit"])
')
  echo "==> Cloning $REPO @ $COMMIT into target_workspace/"
  git clone "$REPO" target_workspace
  git -C target_workspace checkout --quiet "$COMMIT"
else
  echo "==> target_workspace/ already exists ($(git -C target_workspace rev-parse --short HEAD)); not re-cloning"
fi

# --- Phases ------------------------------------------------------------------
echo "==> [1/2] Spec phases 01a 01b (runtime: claude)"
uv run python3 scripts/run_phase.py --env-file "$ENV_FILE" --phase 01a 01b --runtime claude "$@"

echo "==> [2/2] Audit phases 01e 02c 03 04 (runtime: ORCHESTRATOR_RUNNER from $ENV_FILE)"
uv run python3 scripts/run_phase.py --env-file "$ENV_FILE" --phase 01e 02c 03 04 "$@"

echo "==> Done. Results: outputs/04_PARTIAL_*.json"
