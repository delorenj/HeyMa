#!/usr/bin/env bash
# Guided walkthrough of the LangGraph shadow experiment: one step per Enter.
#   mise run lg:demo            (from anywhere in ~/HeyMa)
# Read-only. The only state is the demo checkpoint DB ($WAX_PR_DB, reset at the start).
set -euo pipefail
cd "$(dirname "$0")"
export UV_FROZEN=1 WAX_PR_DB="${WAX_PR_DB:-/tmp/pr-demo.sqlite}"
TID=wax-pr-v1-t05-weak-alias-287c6498f130-stub
pretty() { if command -v jq >/dev/null; then jq -C .; else cat; fi; }
step() {
  printf '\n\033[1;36m== %s ==\033[0m\n\033[2m%s\033[0m\n' "$1" "$2"
  [[ -t 0 && -z "${NO_PAUSE:-}" ]] && read -rp $'\033[2m[Enter to run]\033[0m ' _ || true
}

rm -f "$WAX_PR_DB"
[[ -t 1 && -z "${NO_PAUSE:-}" ]] && clear  # wipe mise's env-hook warnings off the shared screen
step "1/6 Tests" "14 guards: live thresholds can't drift, pause/resume on a fresh connection and across two processes."
uv run pytest -q

step "2/6 Old rule vs new rule on 9 test notes with known answers" "Stub scorer, illustrative. Precision gain belongs to the reviewer; LangGraph is the plumbing."
uv run python eval.py

step "3/6 Start a case that lands in the review band" "'a smooth pebble' vs the Pebble Ledger project. The graph pauses, saves to SQLite, and this process exits."
uv run python cli.py start t05-weak-alias | pretty

step "4/6 A new process reads the paused case" "Nothing was running in between. State lives in the checkpointer, not in a process."
uv run python cli.py show "$TID" | pretty

step "5/6 Answer it from yet another process" "Human verdict: reject pebble-ledger. The scorer is not called again."
uv run python cli.py resume "$TID" --reject pebble-ledger | pretty

step "6/6 Real transcript, live Jev (one call, a few seconds)" "15 Dec pjangler note: pjangler auto-tags, soundjangler (~0.55-0.59) goes to review. The old rule drops it at 0.6."
uv run python cli.py start --rescore \
  --file "$HOME/code/DeLoDocs/Transcripts/20261215-141617-pjangler-daily-updates-funk-piano-and-career-follow-up.md" | pretty

printf '\n\033[1;32mDone.\033[0m Answer the real case with: mise run lg:resume -- <thread_id above> --accept soundjangler\n'
