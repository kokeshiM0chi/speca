#!/usr/bin/env bash
# Run the full SPECA pipeline (01a -> 04) driven by .env.
#
#   bash scripts/run_kokeshi.sh [extra run_phase.py flags, e.g. --workers 4 --force]
#
# Runtime selection (ORCHESTRATOR_RUNNER in .env, default here: codex):
# - codex / other API runtimes + SPECA_LOCAL_SPEC_DIR (internal design docs):
#     every phase runs on that runtime — no Claude needed.
#     (01a local mode uses no LLM; 01b uses the API-runtime prompt.)
# - codex / other API runtimes without SPECA_LOCAL_SPEC_DIR (web specs):
#     01a/01b need web fetch + MCP, so they run on claude (must be installed).
# - claude: every phase runs on claude.
# Clones the target repo into ./target_workspace from outputs/TARGET_INFO.json
# if it is not there yet. See README_FOR_KOKESHI.md.
set -euo pipefail

cd "$(dirname "$0")/.."
ENV_FILE="${SPECA_ENV_FILE:-.env}"

die() { echo "ERROR: $*" >&2; exit 1; }

[ -f "$ENV_FILE" ] || die "$ENV_FILE not found. Run: cp .env.example .env  (then edit it)"
[ -f outputs/TARGET_INFO.json ] || die "outputs/TARGET_INFO.json not found (see README_FOR_KOKESHI.md)"
[ -f outputs/BUG_BOUNTY_SCOPE.json ] || die "outputs/BUG_BOUNTY_SCOPE.json not found (see README_FOR_KOKESHI.md)"

# Resolve settings the same way run_phase.py will (shell env > .env file).
read -r RUNNER LOCAL_DIR < <(uv run python3 - "$ENV_FILE" <<'PY'
import os, sys
from pathlib import Path
sys.path.insert(0, "scripts")
from orchestrator.envfile import load_env_file
load_env_file(Path(sys.argv[1]))
print(os.environ.get("ORCHESTRATOR_RUNNER", "").strip() or "codex",
      os.environ.get("SPECA_LOCAL_SPEC_DIR", "").strip() or "-")
PY
)
[ "$LOCAL_DIR" = "-" ] && LOCAL_DIR=""
export ORCHESTRATOR_RUNNER="$RUNNER"

if [ "$RUNNER" != "claude" ] && ! command -v rg >/dev/null 2>&1; then
  echo "WARNING: ripgrep (rg) not found. The $RUNNER runtime's Grep tool falls back to" >&2
  echo "         plain grep, which ignores glob filters and uses a different regex syntax." >&2
  echo "         Install it (macOS: brew install ripgrep) for reliable audits." >&2
fi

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

run() { uv run python3 scripts/run_phase.py --env-file "$ENV_FILE" "$@"; }

# --- Phases ------------------------------------------------------------------
if [ "$RUNNER" = "claude" ]; then
  command -v claude >/dev/null 2>&1 || die "ORCHESTRATOR_RUNNER=claude but the claude CLI is not installed"
  echo "==> All phases 01a -> 04 (runtime: claude)"
  run --phase 01a 01b 01e 02c 03 04 --runtime claude "$@"
elif [ -n "$LOCAL_DIR" ]; then
  echo "==> All phases 01a -> 04 (runtime: $RUNNER, specs from $LOCAL_DIR)"
  run --phase 01a 01b 01e 02c 03 04 --runtime "$RUNNER" "$@"
else
  command -v claude >/dev/null 2>&1 || die "Web spec discovery (01a/01b) needs the claude CLI.
       With $RUNNER only, set SPECA_LOCAL_SPEC_DIR in $ENV_FILE to a folder of Markdown
       design docs (fetch them with the internal-spec-fetch skill), then re-run."
  echo "==> [1/2] Spec phases 01a 01b (runtime: claude — web fetch needs MCP)"
  run --phase 01a 01b --runtime claude "$@"
  echo "==> [2/2] Audit phases 01e 02c 03 04 (runtime: $RUNNER)"
  run --phase 01e 02c 03 04 --runtime "$RUNNER" "$@"
fi

echo "==> Done. Results: outputs/04_PARTIAL_*.json"
