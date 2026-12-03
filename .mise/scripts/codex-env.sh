#!/usr/bin/env bash

# mise runs this on every environment load. A bare `python3` is the mise shim, which
# loads this environment again and re-runs this file: unbounded fork recursion that hit
# the 151k task limit and froze the host on 2026-09-30. Use the system interpreter.
[[ -n "${HEYMA_CODEX_ENV_ACTIVE:-}" ]] && exit 0

HERE="$(dirname "${BASH_SOURCE[0]}")"
HEYMA_CODEX_ENV_ACTIVE=1 /usr/bin/python3 -B "$HERE/codex-gateway.py" --quiet && exit 0

# The projection failed. A home that is not on the AutomaticAI provider yet (fresh, or
# reverted to native) must stop mise: otherwise Codex launches on the native OpenAI
# provider. A home that already IS (model_provider = "automaticai", daemon off) cannot
# fall back, so a later drift (2026-12-03: its pinned route went unavailable) only
# warns. Failing every mise load for that is how "mise is broken in HeyMa" led an
# agent to delete this hook and CODEX_HOME outright.
config="$(cd "$HERE/../.." && pwd)/.codex/config.toml"
if grep -Eq '^[[:space:]]*model_provider[[:space:]]*=[[:space:]]*"automaticai"' "$config" 2>/dev/null \
    && ! grep -Eq '^[[:space:]]*daemon_auto_start[[:space:]]*=[[:space:]]*true' "$config" 2>/dev/null; then
  echo "HeyMa AutomaticAI: Codex projection not verified; the home stays on AutomaticAI, mise continues (run .mise/scripts/codex-gateway.py)" >&2
  exit 0
fi
exit 1
