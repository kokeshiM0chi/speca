#!/usr/bin/env bash
# Run the full SPECA pipeline (01a -> 04) driven by .env.
#
#   bash scripts/run_kokeshi.sh [--output-dir DIR] [extra run_phase.py flags, e.g. --max-concurrent 4 --force]
#
# Output directory: --output-dir DIR > SPECA_OUTPUT_DIR (shell / .env) > outputs.
# TARGET_INFO.json and BUG_BOUNTY_SCOPE.json are read from that directory; if
# they are missing there but present in outputs/, they are copied over.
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

# --output-dir DIR / --output-dir=DIR (also forwarded to run_phase.py as-is).
OUT_FLAG=""
prev=""
for a in "$@"; do
  case "$a" in
    --output-dir=*) OUT_FLAG="${a#--output-dir=}" ;;
  esac
  [ "$prev" = "--output-dir" ] && OUT_FLAG="$a"
  prev="$a"
done
[ "$prev" = "--output-dir" ] && die "--output-dir needs a directory"

# Resolve settings the same way run_phase.py will (shell env > .env file).
{ read -r RUNNER; read -r LOCAL_DIR; read -r OUT_ENV; } < <(uv run python3 - "$ENV_FILE" <<'PY'
import os, sys
from pathlib import Path
sys.path.insert(0, "scripts")
from orchestrator.envfile import load_env_file
load_env_file(Path(sys.argv[1]))
print(os.environ.get("ORCHESTRATOR_RUNNER", "").strip() or "codex")
print(os.environ.get("SPECA_LOCAL_SPEC_DIR", "").strip())
print(os.environ.get("SPECA_OUTPUT_DIR", "").strip())
PY
)
export ORCHESTRATOR_RUNNER="$RUNNER"
OUT="${OUT_FLAG:-${OUT_ENV:-outputs}}"
OUT="${OUT%/}"
export SPECA_OUTPUT_DIR="$OUT"
mkdir -p "$OUT"
echo "==> Output directory: $OUT"

for f in TARGET_INFO.json BUG_BOUNTY_SCOPE.json; do
  if [ ! -f "$OUT/$f" ]; then
    if [ "$OUT" != "outputs" ] && [ -f "outputs/$f" ]; then
      cp "outputs/$f" "$OUT/$f"
      echo "    copied outputs/$f -> $OUT/$f"
    else
      found=""
      for d in outputs*/; do
        d="${d%/}"
        [ "$d" != "$OUT" ] && [ -f "$d/$f" ] && found="$found $d"
      done
      if [ -n "$found" ]; then
        first="${found# }"; first="${first%% *}"
        die "$OUT/$f not found, but it exists in:$found
       Run with the same output directory the audit-target-setup skill used, e.g.:
         bash scripts/run_kokeshi.sh --output-dir $first $*"
      fi
      die "$OUT/$f not found.
       Create it with the audit-target-setup skill (in Codex:
         \$audit-target-setup <repository-url> output-dir=$OUT )
       and answer OK when it shows the proposed scope — files are written only after that.
       See README_FOR_KOKESHI.md (Quick start Q6)."
    fi
  fi
done

# Internal-doc-derived results must never be committed.
if git check-ignore -q --no-index "$OUT/x" 2>/dev/null; then :; else
  case "$(cd "$OUT" && pwd -P)/" in
    "$(pwd -P)"/*)
      echo "WARNING: $OUT is inside this repository and not git-ignored." >&2
      echo "         Results contain content derived from internal documents —" >&2
      echo "         add '$OUT/' to .gitignore or use a directory outside the repo." >&2 ;;
  esac
fi

if [ "$RUNNER" != "claude" ] && ! command -v rg >/dev/null 2>&1; then
  echo "WARNING: ripgrep (rg) not found. The $RUNNER runtime's Grep tool falls back to" >&2
  echo "         plain grep, which ignores glob filters and uses a different regex syntax." >&2
  echo "         Install it (macOS: brew install ripgrep) for reliable audits." >&2
fi

# --- Target checkout ---------------------------------------------------------
if [ ! -d target_workspace/.git ]; then
  read -r REPO COMMIT < <(uv run python3 -c '
import json, os
t = json.load(open(os.path.join(os.environ["SPECA_OUTPUT_DIR"], "TARGET_INFO.json")))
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

echo "==> Done. Results: $OUT/04_PARTIAL_*.json"
